"""Expose the policy import workflow through the AVK command line."""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from avk.inputs.validation import Issue
from avk.onboarding.basis import basis_checklist
from avk.onboarding.book import BookPreview, load_book, preview_book, write_book
from avk.onboarding.importing import (
    ImportPreview,
    preview_import,
    use_import,
    verify_import,
    write_import,
)
from avk.onboarding.mapping import Mapping, answer, confirm, load_mapping, save_mapping
from avk.onboarding.proposal import Question, is_number, open_questions, propose
from avk.onboarding.reading import read_source
from avk.onboarding.source import Finding, SourceOptions
from avk.onboarding.tables import book_products, book_tables, contract_for
from avk.onboarding.totals import Control
from avk.runtime.errors import InputError


def add_import_arguments(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the import commands to the main AVK parser."""
    actions = commands.add_parser(
        "import", help="Map and reconcile a policy extract"
    ).add_subparsers(dest="action", required=True)
    fields = actions.add_parser("fields", help="List the fields a product's policies need")
    fields.add_argument("--product", required=True)
    fields.add_argument("--table", help="One table of a book that has several")
    proposal = actions.add_parser("propose", help="Draft a mapping from an extract")
    proposal.add_argument("file", type=Path)
    proposal.add_argument("--product", required=True)
    proposal.add_argument("--out", type=Path, required=True)
    proposal.add_argument("--table", help="The table this file supplies, for a book of several")
    proposal.add_argument("--name", default="")
    proposal.add_argument("--sheet")
    proposal.add_argument("--header-row", type=int, default=1)
    proposal.add_argument("--delimiter")
    proposal.add_argument("--encoding")
    proposal.add_argument("--json", action="store_true")
    edit = actions.add_parser("set", help="Change one field of a draft mapping")
    edit.add_argument("mapping", type=Path)
    edit.add_argument(
        "field",
        help='A field, or "all" to give one open unit, scale, date or absence answer everywhere',
    )
    choice = edit.add_mutually_exclusive_group()
    choice.add_argument("--source")
    choice.add_argument("--constant")
    choice.add_argument("--absent", action="store_true")
    for option in ("unit", "scale", "numbers", "blank"):
        edit.add_argument("--" + option)
    edit.add_argument("--dates", nargs="+")
    edit.add_argument("--century-pivot", type=int)
    for option in ("code", "exclude", "modal-factor"):
        edit.add_argument("--" + option, nargs="+", action="extend", default=[])
    for action, about in (
        ("questions", "List what the mapping still leaves open"),
        ("confirm", "Record who confirms the mapping"),
        ("preview", "Show what an import would accept, reject and total"),
        ("write", "Write the imported policies and their record"),
    ):
        parser = actions.add_parser(action, help=about)
        book = action in ("preview", "write")
        parser.add_argument(
            "file", type=Path, help="The extract" + (", or a book file" if book else "")
        )
        parser.add_argument("--mapping", type=Path, required=not book)
        if action in ("questions", "preview"):
            parser.add_argument("--json", action="store_true")
        if action == "confirm":
            parser.add_argument("--by", required=True)
            parser.add_argument("--save", type=Path, required=True)
        if action in ("preview", "write"):
            parser.add_argument("--date", required=True)
            parser.add_argument("--control", nargs="+", action="extend", default=[])
        if action == "write":
            parser.add_argument("--out", type=Path, required=True)
            parser.add_argument("--accept-rejected", default="")
    verify = actions.add_parser("verify", help="Check that an import and its source are unchanged")
    verify.add_argument("folder", type=Path)
    verify.add_argument("--source", type=Path)
    verify.add_argument("--json", action="store_true")
    basis = actions.add_parser("basis", help="List the assumptions a run file still needs")
    basis.add_argument("runfile", type=Path)
    basis.add_argument("--product", required=True)
    basis.add_argument("--json", action="store_true")
    use = actions.add_parser("use", help="Write a run file that reads an import")
    use.add_argument("folder", type=Path)
    use.add_argument("--run-file", type=Path, required=True)
    use.add_argument("--out", type=Path, required=True)
    use.add_argument("--allow-demo-basis", action="store_true")


def _json(data: Any) -> None:
    print(json.dumps(data, indent=2, default=str))


def _figure(value: float) -> str:
    """Every digit of a control total, with thousands separators; never rounded to six digits."""
    text = f"{value:,.6f}".rstrip("0").rstrip(".")
    return text if float(text.replace(",", "")) == value else f"{value:,}"


def _questions(questions: tuple[Question, ...]) -> None:
    if not questions:
        print("No open questions.")
    for index, question in enumerate(questions, 1):
        print(f"{index}. {question.field}: {question.prompt}")
        if question.reason:
            print(f"   {question.reason}")
        for option in question.options:
            suggestion = (
                f" Suggested value: {option.suggested}." if option.suggested is not None else ""
            )
            print(f"   {option.label}. {option.evidence}{suggestion}")


def _write_draft(path: Path, mapping: Mapping, *, replace: bool = False) -> None:
    content = json.dumps(mapping.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"
    temporary = None
    try:
        if not replace:
            with path.open("x", encoding="utf-8") as stream:
                stream.write(content)
            return
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content.encode())
        os.replace(temporary, path)
    except OSError:
        raise InputError(f"Cannot save draft {path}. Check the path and folder access.") from None
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def _pairs(values: list[str], option: str) -> dict[str, str]:
    result = {}
    for value in values:
        key, separator, target = value.partition("=")
        if not separator or not key or not target or key in result:
            raise InputError(f"Use distinct NAME=VALUE entries for {option}.")
        result[key] = target
    return result


def _controls(values: list[str]) -> tuple[Control, ...]:
    try:
        return tuple(Control(k, float(v)) for k, v in _pairs(values, "--control").items())
    except ValueError:
        raise InputError("Enter a number for each control value.") from None


def _edit_all(args: argparse.Namespace, mapping: Mapping) -> Mapping:
    """Give one answer to every field that can take it and still lacks it."""
    given = {
        "unit": args.unit,
        "scale": args.scale,
        "date_formats": tuple(args.dates or ()),
        "number_format": args.numbers,
        "absent": args.absent,
    }
    chosen = {name: value for name, value in given.items() if value}
    if len(chosen) != 1 or args.source or args.constant or args.code or args.exclude:
        raise InputError(
            'With "all", give exactly one of --unit, --scale, --dates, --numbers or --absent.'
        )
    [(name, value)] = chosen.items()
    for f in contract_for(mapping.product, mapping.table).fields:
        old = mapping.fields[f.name]
        mapped = old.source is not None or old.constant is not None
        takes = {
            "unit": mapped and value in {u.value for u in f.units},
            "scale": mapped and f.kind == "amount",
            "date_formats": mapped and f.kind == "date",
            "number_format": mapped and is_number(f),
            "absent": f.ask and not mapped,
        }[name]
        if takes and (name == "date_formats" or not getattr(old, name)):
            mapping = answer(mapping, f.name, confirmed=True, **chosen)
    return mapping


def _edit(args: argparse.Namespace) -> None:
    mapping = load_mapping(args.mapping)
    if mapping.confirmed_by:
        raise InputError("Copy the confirmed decisions to a draft before editing.")
    if args.field == "all":
        _write_draft(args.mapping, _edit_all(args, mapping), replace=True)
        return
    if args.field not in mapping.fields:
        raise InputError("Choose a field from the import contract.")
    old = mapping.fields[args.field]
    changes = {
        name: value
        for name, value in (
            ("unit", args.unit),
            ("scale", args.scale),
            ("date_formats", args.dates),
            ("century_pivot", args.century_pivot),
            ("number_format", args.numbers),
            ("blank", args.blank),
        )
        if value is not None
    }
    selection = args.source is not None or args.constant is not None or args.absent
    if selection:
        changes.update(source=args.source, constant=args.constant, absent=args.absent)
    codes, excludes = _pairs(args.code, "--code"), _pairs(args.exclude, "--exclude")
    if codes or excludes:
        changes["codes"] = (
            {} if selection else {k: v for k, v in old.codes.items() if k not in excludes}
        ) | codes
        changes["exclude"] = (
            {} if selection else {k: v for k, v in old.exclude.items() if k not in codes}
        ) | excludes
    if args.modal_factor:
        changes["modal_factors"] = ({} if selection else old.modal_factors) | _pairs(
            args.modal_factor, "--modal-factor"
        )
    _write_draft(args.mapping, answer(mapping, args.field, confirmed=True, **changes), replace=True)


def _book_command(args: argparse.Namespace) -> int:
    """Preview or write every table that a book file lists."""
    if args.file.suffix.lower() != ".json":
        raise InputError("Give --mapping for one extract, or a .json book file for several.")
    if args.control:
        raise InputError("State the control totals of each table in the book file.")
    tables = load_book(args.file)
    if args.action == "write":
        done = write_book(tables, args.out, _date(args.date), args.accept_rejected)
        print("\n".join(map(str, done.files.values())))
        return 0
    preview = preview_book(tables, _date(args.date))
    if args.json:
        _json(asdict(preview))
        return 0
    _print_book(preview)
    return 0


def _print_book(preview: BookPreview) -> None:
    for name, table in preview.tables.items():
        print(f"== {name}")
        _print_preview(table)
    print("== Across the tables")
    if any(table.questions for table in preview.tables.values()):
        print("Not checked yet. Answer the open questions of each table first.")
        return
    for issue in preview.validation:
        print(f"{issue.severity}: {issue.message}")
    if not preview.validation:
        print("Every policy and its rows in the other tables agree.")
    for text in preview.to_check:
        print(text)


def _print_preview(preview: ImportPreview) -> None:
    print(
        f"{preview.rows.source} source rows, {preview.rows.blank} blank, "
        f"{preview.rows.excluded} excluded, {preview.rows.rejected} rejected, "
        f"{preview.rows.written} ready to write."
    )
    for t in preview.totals:
        print(
            f"{t.field} ({t.unit}): {_figure(t.source)} = {_figure(t.excluded)} excluded + "
            f"{_figure(t.rejected)} rejected + {_figure(t.accepted)} accepted; "
            f"{t.unreadable_rows} unreadable; {_figure(t.written)} {t.written_unit} to write."
        )
        for g in t.groups:
            frequency = f"frequency {g.frequency}, " if g.frequency is not None else ""
            print(
                f"  {frequency}{g.rows} row(s), source {_figure(g.source)}, "
                f"fill {_figure(g.filled)}, factor {_figure(g.factor)}, "
                f"written {_figure(g.written)}"
            )
    for c in preview.controls:
        print(
            f"{c.name}: expected {_figure(c.expected)}, found {_figure(c.found)}, "
            f"difference {_figure(c.difference)}, {'ties' if c.ties else 'does not tie'}"
        )
    for r in preview.rejections:
        print(f"{r.field}: {r.rule}, {r.rows} row(s), first at data row {r.first_row}.")
    for exclusion in preview.exclusions:
        print(f"{exclusion.field}: {exclusion.rows} excluded. {exclusion.reason}")
    messages: tuple[Finding | Issue, ...] = (*preview.findings, *preview.validation)
    for f in messages:
        print(f"{f.severity}: {f.message}")
    for label, counts in (
        ("Premium frequency", preview.frequencies),
        ("Start year", preview.start_years),
    ):
        if counts:
            print(f"{label}: " + ", ".join(f"{key} ({count})" for key, count in counts.items()))
    for example in preview.examples:
        print(f"{example.reason}, data row {example.row}")
        for field, value in example.avk.items():
            print(f"  {field}: {example.source[field]} -> {value}")
    _questions(preview.questions)


def _file_command(args: argparse.Namespace) -> int:
    if args.mapping is None:
        return _book_command(args)
    mapping = load_mapping(args.mapping)
    if args.action == "write":
        done = write_import(
            args.file,
            mapping,
            args.out,
            _date(args.date),
            _controls(args.control),
            args.accept_rejected,
        )
        print(done.policy_file)
        return 0
    source = read_source(args.file, mapping.reader)
    if args.action == "preview":
        preview = preview_import(source, mapping, _date(args.date), _controls(args.control))
        if args.json:
            _json(asdict(preview))
            return 0
        _print_preview(preview)
        return 0
    questions = open_questions(source, mapping)
    if args.action == "confirm":
        print(save_mapping(confirm(mapping, args.by, questions), args.save))
    elif args.json:
        _json([asdict(q) for q in questions])
    else:
        _questions(questions)
    return 0


def _date(raw: str) -> date:
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise InputError("Enter the valuation date as YYYY-MM-DD.") from None


def import_command(args: argparse.Namespace) -> int:
    """Run the chosen import step and print its review evidence or location."""
    if args.action == "fields":
        if args.table is None and args.product in book_products():
            print("Choose a table with --table:")
            for name, required in book_tables(args.product).items():
                print(f"{name} | {'Required' if required else 'Optional'}")
            return 0
        print("Field | Required | Meaning | Units | Accepted values")
        for f in contract_for(args.product, args.table).fields:
            stated = f.required or f.name in ("Policy Status", "Currency")
            print(
                f"{f.name} | {'Yes' if stated else 'No'} | {f.meaning} | "
                + ", ".join(u.value for u in f.units)
                + " | "
                + ", ".join(map(str, f.values))
            )
    elif args.action == "propose":
        options = SourceOptions(args.sheet, args.header_row, args.delimiter, args.encoding)
        source = read_source(args.file, options)
        mapping, questions = propose(source, args.product, args.name, args.table)
        _write_draft(args.out, mapping)
        if args.json:
            _json(
                {
                    "mapping": mapping.model_dump(mode="json"),
                    "questions": [asdict(q) for q in questions],
                }
            )
        else:
            for name, field in mapping.fields.items():
                print(f"{name}: {field.source or 'No column'}. {field.reason}")
            _questions(questions)
            print(args.out)
    elif args.action == "set":
        _edit(args)
    elif args.action == "verify":
        verification = verify_import(args.folder, args.source)
        if args.json:
            _json(asdict(verification))
        else:
            print("Import verified." if verification.ok else "\n".join(verification.problems))
        return 0 if verification.ok else 1
    elif args.action == "basis":
        items = basis_checklist(args.runfile, args.product)
        if args.json:
            _json([asdict(i) for i in items])
        else:
            for i in items:
                details = (
                    ""
                    if i.present is None
                    else (
                        f" [{i.file or 'No file'}, {i.format or 'default format'}, "
                        f"{i.origin}, {'present' if i.present else 'missing'}]"
                    )
                )
                print(f"{i.name}{details}. {i.meaning}")
    elif args.action == "use":
        print(use_import(args.folder, args.run_file, args.out, args.allow_demo_basis))
    else:
        return _file_command(args)
    return 0
