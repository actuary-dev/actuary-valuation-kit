"""Preview, publish and verify a reconciled policy import."""

import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import polars as pl
import yaml  # type: ignore[import-untyped]

from avk.inputs.validation import Issue, SingleValueRule
from avk.onboarding.contracts import PolicyContract, _registry, policy_contract
from avk.onboarding.converting import Conversion, Exclusion, Rejection, convert
from avk.onboarding.mapping import Mapping, _publish, load_mapping, mapping_digest
from avk.onboarding.proposal import Question, open_questions
from avk.onboarding.reading import read_source
from avk.onboarding.source import BLOCKER, Finding, SourceOptions, SourceTable
from avk.onboarding.totals import (
    Control,
    ControlResult,
    Total,
    control_results,
    reconcile,
    sum_values,
    ties,
)
from avk.runs.config import load_run_config
from avk.runs.migrate import _relocate
from avk.runtime.errors import AvkError, InputError
from avk.runtime.progress import replace_file

SCHEMA = "avk.import/1"


@dataclass(frozen=True)
class ImportRows:
    """Count physical source rows, including blanks, and the disposition of each data row."""

    source: int
    blank: int
    excluded: int
    rejected: int
    written: int


@dataclass(frozen=True)
class ImportExample:
    """Show a representative source row beside its converted values, masking identifiers."""

    reason: str
    row: int
    source: dict[str, Any]
    avk: dict[str, Any]


@dataclass(frozen=True)
class ImportPreview:
    """Show the evidence needed to review a book before writing any files."""

    rows: ImportRows
    totals: tuple[Total, ...]
    controls: tuple[ControlResult, ...]
    rejections: tuple[Rejection, ...]
    exclusions: tuple[Exclusion, ...]
    findings: tuple[Finding, ...]
    questions: tuple[Question, ...]
    validation: tuple[Issue, ...]
    frequencies: dict[int, int]
    start_years: dict[int, int]
    examples: tuple[ImportExample, ...]


@dataclass(frozen=True)
class ImportResult:
    """Locate the published bundle and retain its read-back preview."""

    folder: Path
    policy_file: Path
    preview: ImportPreview


@dataclass(frozen=True)
class ImportVerification:
    """Report whether the saved evidence agrees with the bundle and optional source."""

    ok: bool
    problems: tuple[str, ...]


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )


def _rows(source: SourceTable, conversion: Conversion, written: pl.DataFrame) -> ImportRows:
    return ImportRows(
        source.physical_rows,
        source.blank_rows,
        conversion.excluded.height,
        conversion.rejected.height,
        written.height,
    )


def _validate(
    contract: PolicyContract, frame: pl.DataFrame, valuation_date: date
) -> tuple[Issue, ...]:
    if frame.is_empty():
        return (
            Issue("error", "No policies remain to value. Review the mapping and row decisions."),
        )
    issues = _registry().for_code(contract.product).validator().validate_at(frame, valuation_date)
    if "Currency" in frame:
        rule = SingleValueRule(contract.policy_table, "Currency", "Split the extract by currency.")
        rule.observe(frame, 1)
        issues.extend(rule.issues())
    return tuple(issues)


def _counts(values: pl.Series) -> dict[int, int]:
    counts = values.rename("value").value_counts().sort("value")
    return dict(zip(counts["value"].to_list(), counts["count"].to_list(), strict=True))


def _masked(value: Any) -> str:
    text = str(value).strip()
    return "•••" + (text[-3:] if len(text) >= 6 else "")


def _examples(
    source: SourceTable,
    mapping: Mapping,
    contract: PolicyContract,
    conversion: Conversion,
    valuation_date: date,
) -> tuple[ImportExample, ...]:
    frame = conversion.frame
    if frame.is_empty():
        return ()
    locations = pl.arg_where(conversion.accepted_mask, eager=True)
    picks: list[tuple[str, int | None]] = []
    start = next((f.name for f in contract.fields if f.kind == "date" and f.name in frame), None)
    if start:
        picks.extend((("Newest", frame[start].arg_max()), ("Oldest", frame[start].arg_min())))
    assured = next(
        (name for name in ("Sum Assured", "Face Amount", "Death Sum Assured") if name in frame),
        None,
    )
    if assured:
        picks.append(("Largest sum assured", frame[assured].arg_max()))
    if "Premium Frequency" in frame:
        for label, frequency in (("Monthly", 12), ("Annual", 1)):
            match = frame["Premium Frequency"] == frequency
            if match.any():
                picks.append((label, match.arg_max()))
    try:
        rule = _registry().for_code(contract.product).validator().maturity_rule
    except NotImplementedError:
        rule = None
    if rule and rule.start_column in frame and rule.term_column in frame:
        dates = frame[rule.start_column]
        months = (
            (dates.dt.year() - valuation_date.year) * 12
            + dates.dt.month()
            - valuation_date.month
            + frame[rule.term_column] * 12
        )
        if rule.adjust_day:
            months = months + (dates.dt.day() > valuation_date.day).cast(pl.Int64)
        picks.append(("Closest to maturity", months.arg_min()))
    for amount in conversion.amounts.values():
        if amount.modal is not None:
            changed = amount.modal.filter(conversion.accepted_mask) != 1
            picks.append(
                ("Converted instalment premium", changed.arg_max() if changed.any() else 0)
            )
            break
    selected: dict[int, list[str]] = {}
    for reason, index in picks or [("First retained row", 0)]:
        if index is not None:
            selected.setdefault(index, []).append(reason)
    examples = []
    for index, reasons in selected.items():
        physical = locations[index]
        before, after = {}, {}
        for f in contract.fields:
            if f.name not in frame:
                continue
            m = mapping.fields[f.name]
            old = source.frame[m.source][physical] if m.source is not None else m.constant
            new = frame[f.name][index]
            before[f.name] = _masked(old) if f.kind == "identifier" else old
            after[f.name] = _masked(new) if f.kind == "identifier" else new
        examples.append(
            ImportExample(", ".join(reasons), source.row_numbers[physical], before, after)
        )
    return tuple(examples)


def _preview(
    source: SourceTable,
    mapping: Mapping,
    contract: PolicyContract,
    conversion: Conversion,
    written: pl.DataFrame,
    valuation_date: date,
    controls: Sequence[Control],
    questions: tuple[Question, ...],
) -> ImportPreview:
    totals = reconcile(source, mapping, contract, conversion, written)
    start = next((f.name for f in contract.fields if f.kind == "date" and f.name in written), None)
    return ImportPreview(
        _rows(source, conversion, written),
        totals,
        control_results(totals, controls),
        conversion.rejections,
        conversion.exclusions,
        conversion.findings,
        questions,
        _validate(contract, written, valuation_date),
        _counts(written["Premium Frequency"]) if "Premium Frequency" in written else {},
        _counts(written[start].dt.year()) if start else {},
        _examples(source, mapping, contract, conversion, valuation_date),
    )


def preview_import(
    source: SourceTable,
    mapping: Mapping,
    valuation_date: date,
    controls: Sequence[Control] = (),
) -> ImportPreview:
    """Review mapped rows, reconciliations, controls and product validation before writing."""
    contract = policy_contract(mapping.product)
    questions = open_questions(source, mapping)
    try:
        conversion = convert(source, mapping, contract, valuation_date)
    except InputError:
        if not any(q.kind == "modal_factors" for q in questions):
            raise
        return ImportPreview(
            ImportRows(source.physical_rows, source.blank_rows, 0, 0, 0),
            (),
            (),
            (),
            (),
            source.findings,
            questions,
            (),
            {},
            {},
            (),
        )
    return _preview(
        source, mapping, contract, conversion, conversion.frame, valuation_date, controls, questions
    )


def _guard(preview: ImportPreview, accept_rejected: str) -> None:
    for finding in preview.findings:
        if finding.severity == BLOCKER:
            raise InputError(finding.message + (" " + finding.remedy if finding.remedy else ""))
    for issue in preview.validation:
        if issue.severity == "error":
            raise InputError(issue.message)
    for control in preview.controls:
        if not control.ties:
            raise InputError(f"The control for {control.name} does not tie. Check the control.")
    if not all(total.ties for total in preview.totals):
        raise InputError("Import totals do not reconcile. Check the source and mapping.")
    if preview.rows.rejected and not accept_rejected.strip():
        first = min(r.first_row for r in preview.rejections)
        raise InputError(
            f"{preview.rows.rejected} row(s) rejected, first at data row {first}. "
            "Correct the source or state why valuation may proceed without them."
        )


def _manifest(
    source: SourceTable,
    mapping: Mapping,
    contract: PolicyContract,
    valuation_date: date,
    preview: ImportPreview,
    note: str,
    directory: Path,
    filename: str,
) -> dict[str, Any]:
    files = [
        {"file": p.name, "sha256": _digest(p), "size": p.stat().st_size}
        for p in sorted(directory.iterdir())
    ]
    return {
        "schema": SCHEMA,
        "product": contract.product,
        "policy_table": contract.policy_table,
        "engine_version": version("actuary-valuation-kit"),
        "created": datetime.now(UTC).isoformat(),
        "valuation_date": valuation_date.isoformat(),
        "currency": None,
        "source": {
            "name": source.name,
            "size": source.size,
            "sha256": source.sha256,
            "format": source.format,
            "sheet": source.options.sheet,
        },
        "mapping": {
            "name": mapping.name,
            "version": mapping.version,
            "digest": mapping_digest(mapping),
            "confirmed_by": mapping.confirmed_by,
            "confirmed_at": mapping.confirmed_at,
        },
        "rows": asdict(preview.rows),
        "totals": [asdict(t) for t in preview.totals],
        "controls": [asdict(c) for c in preview.controls],
        "exclusions": [asdict(e) for e in preview.exclusions],
        "rejections": [asdict(r) for r in preview.rejections],
        "accept_rejected": note,
        "findings": [f.as_dict() for f in preview.findings],
        "output": {
            "file": filename,
            "sha256": _digest(directory / filename),
            "rows": preview.rows.written,
        },
        "files": files,
    }


def write_import(
    source_path: str | Path,
    mapping: Mapping,
    out: str | Path,
    valuation_date: date,
    controls: Sequence[Control] = (),
    accept_rejected: str = "",
    options: SourceOptions | None = None,
) -> ImportResult:
    """Publish a bundle only after the Parquet read-back and source fingerprint checks pass."""
    path = Path(out)
    try:
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            raise InputError(f"{path} already contains data. Choose an empty import folder.")
        source = read_source(source_path, options or mapping.reader)
        if options is not None and source.options != mapping.reader:
            mapping = mapping.model_copy(update={"reader": source.options})
        questions = open_questions(source, mapping)
        if questions:
            raise InputError(
                f"Answer the {len(questions)} open mapping question(s) before writing."
            )
        if (
            not mapping.confirmed_by
            or not mapping.confirmed_at
            or not all(m.confirmed for m in mapping.fields.values())
        ):
            raise InputError("Confirm the mapping before writing a policy import.")
        contract = policy_contract(mapping.product)
        conversion = convert(source, mapping, contract, valuation_date)
        preview = _preview(
            source, mapping, contract, conversion, conversion.frame, valuation_date, controls, ()
        )
        _guard(preview, accept_rejected)
        filename = contract.policy_table + ".parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent, prefix=".avk-import-") as staging:
            directory = Path(staging)
            conversion.frame.rechunk().write_parquet(directory / filename)
            read_back = pl.read_parquet(directory / filename)
            if not read_back.equals(conversion.frame):
                raise InputError("Parquet read-back differs from the converted policy book.")
            preview = _preview(
                source, mapping, contract, conversion, read_back, valuation_date, controls, ()
            )
            _guard(preview, accept_rejected)
            for name, frame in (
                ("rejected", conversion.rejected),
                ("excluded", conversion.excluded),
            ):
                if frame.height:
                    frame.write_csv(directory / f"{name}.csv")
            _json(directory / "mapping.json", mapping.model_dump(mode="json"))
            manifest = _manifest(
                source,
                mapping,
                contract,
                valuation_date,
                preview,
                accept_rejected,
                directory,
                filename,
            )
            manifest["currency"] = read_back["Currency"][0] if "Currency" in read_back else None
            _json(directory / "import.json", manifest)
            if _digest(source.path) != source.sha256:
                raise InputError(f"{source.name} changed during the import. Read it again.")
            if path.exists():
                path.rmdir()
            replace_file(directory, path)
    except (OSError, pl.exceptions.PolarsError, OverflowError) as exc:
        raise InputError(
            f"Cannot write import to {path}. Check its files and folder access "
            f"({type(exc).__name__})."
        ) from None
    return ImportResult(path, path / filename, preview)


def _read_manifest(folder: Path) -> dict[str, Any]:
    data = json.loads((folder / "import.json").read_bytes())
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError("Invalid import schema")
    return data


def verify_import(folder: str | Path, source: str | Path | None = None) -> ImportVerification:
    """Check bundle members, the written totals and an optional original extract."""
    directory = Path(folder)
    problems = []
    try:
        manifest = _read_manifest(directory)
        contract = policy_contract(manifest["product"])
        filename = contract.policy_table + ".parquet"
        output = manifest["output"]
        if output["file"] != filename or manifest["policy_table"] != contract.policy_table:
            raise ValueError("Invalid policy file")
        files = {entry["file"]: entry for entry in manifest["files"]}
        rows = manifest["rows"]
        expected = {filename, "mapping.json"}
        expected.update(f"{name}.csv" for name in ("rejected", "excluded") if rows[name])
        if expected != files.keys() or len(files) != len(manifest["files"]):
            raise ValueError("Invalid bundle members")
        for name in sorted(expected):
            path = directory / name
            member = files[name]
            if (
                not path.is_file()
                or path.stat().st_size != member["size"]
                or _digest(path) != member["sha256"]
            ):
                problems.append(f"{name} does not match its recorded digest or size.")
        if not problems:
            mapping = load_mapping(directory / "mapping.json")
            if mapping_digest(mapping) != manifest["mapping"]["digest"]:
                problems.append("The mapping rules differ from the import record.")
            frame = pl.read_parquet(directory / filename)
            valuation_date = date.fromisoformat(manifest["valuation_date"])
            expected_totals = {"rows", *(f.name for f in contract.fields if f.kind == "amount")}
            totals = {t["field"]: t for t in manifest["totals"]}
            if totals.keys() != expected_totals or len(totals) != len(manifest["totals"]):
                raise ValueError("Missing or repeated control totals")
            if (
                frame.height != output["rows"]
                or frame.height != rows["written"]
                or output["sha256"] != files[filename]["sha256"]
                or rows["source"]
                != sum(rows[n] for n in ("blank", "excluded", "rejected", "written"))
            ):
                problems.append("The output digest or row counts differ from the import record.")
            row_total = totals["rows"]
            if (
                row_total["source"] != rows["source"] - rows["blank"]
                or row_total["accepted"] != rows["written"]
                or any(row_total[key] != rows[key] for key in ("excluded", "rejected"))
            ):
                problems.append("The source row totals differ from the import record.")
            figures = {}
            for name, total in totals.items():
                actual = frame.height if name == "rows" else sum_values(frame[name])
                groups = total["groups"]
                proof = math.fsum(
                    math.fsum((g["source"], g["filled"])) * g["factor"] for g in groups
                )
                if (
                    not total["ties"]
                    or not ties(actual, total["written"])
                    or not ties(
                        total["source"],
                        math.fsum(total[k] for k in ("excluded", "rejected", "accepted")),
                    )
                    or (
                        name != "rows"
                        and (
                            not ties(actual, proof)
                            or not ties(total["accepted"], math.fsum(g["source"] for g in groups))
                            or sum(g["rows"] for g in groups) != frame.height
                            or any(
                                not ties(
                                    g["written"],
                                    math.fsum((g["source"], g["filled"])) * g["factor"],
                                )
                                for g in groups
                            )
                        )
                    )
                ):
                    problems.append(f"The totals for {name} do not reconcile.")
                figures[name] = total["source"]
                figures[f"written:{name}"] = actual
            for control in manifest["controls"]:
                found = figures[control["name"]]
                difference = found - control["expected"]
                if (
                    not control["ties"]
                    or found != control["found"]
                    or difference != control["difference"]
                    or abs(difference) > control["tolerance"]
                ):
                    problems.append(f"The stated control for {control['name']} does not reconcile.")
            problems.extend(
                i.message
                for i in _validate(contract, frame, valuation_date)
                if i.severity == "error"
            )
            if source is not None:
                extract = read_source(source, mapping.reader)
                if (extract.sha256, extract.size) != (
                    manifest["source"]["sha256"],
                    manifest["source"]["size"],
                ):
                    problems.append("The source differs from its recorded fingerprint.")
                else:
                    conversion = convert(extract, mapping, contract, valuation_date)
                    fresh = reconcile(extract, mapping, contract, conversion, frame)
                    if json.loads(json.dumps([asdict(t) for t in fresh])) != manifest[
                        "totals"
                    ] or not conversion.frame.equals(frame):
                        problems.append("The source totals differ from the import record.")
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ArithmeticError,
        pl.exceptions.PolarsError,
        AvkError,
    ) as exc:
        problems.append(f"Cannot verify the import record or its files ({type(exc).__name__}).")
    return ImportVerification(not problems, tuple(problems))


def use_import(
    folder: str | Path,
    run_file: str | Path,
    out: str | Path,
    allow_demo_basis: bool = False,
) -> Path:
    """Attach a verified import to a new run file with its own output location."""
    from avk.onboarding.basis import basis_checklist, channel_problem

    directory, source, target = Path(folder), Path(run_file).resolve(), Path(out).resolve()
    verification = verify_import(directory)
    if not verification.ok:
        raise InputError("The import failed verification. " + " ".join(verification.problems))
    try:
        manifest = _read_manifest(directory)
        cfg = load_run_config(source)
        product = manifest["product"]
        if product not in cfg.products_to_run:
            raise InputError(f"The run file must include import product {product}.")
        if cfg.valuation_date.isoformat() != manifest["valuation_date"]:
            raise InputError("The run file valuation date differs from the import valuation date.")
        if not allow_demo_basis and any(
            item.origin == "demonstration" for item in basis_checklist(source, product)
        ):
            raise InputError(
                "The run file uses a demonstration basis. Supply the valuation basis "
                "or explicitly allow demonstration inputs."
            )
        written = pl.read_parquet(directory / manifest["output"]["file"])
        if problem := channel_problem(source, product, written):
            raise InputError(problem)
        output = target.with_name(target.name + ".output")
        if target.exists() or output.exists():
            raise InputError(
                f"{target} or its output folder already exists. Choose a new run file."
            )
        data = cfg.model_dump(mode="json", by_alias=True, exclude_none=True)
        inputs = data.setdefault("Inputs", {})
        inputs.setdefault("Replace", {})[manifest["policy_table"]] = {
            "Source": "parquet",
            "Path": str((directory / manifest["output"]["file"]).resolve()),
        }
        if source.parent != target.parent:
            _relocate(data, source.parent, target.parent, target)
        data["Output_path"] = str(output)
        if target.suffix.lower() == ".json":
            content = json.dumps(data, indent=2) + "\n"
        elif target.suffix.lower() in (".yml", ".yaml"):
            content = yaml.safe_dump(data, sort_keys=False)
        else:
            raise InputError("Choose a .json, .yml or .yaml name for the new run file.")
        _publish(target, content.encode())
    except OSError:
        raise InputError(
            f"Cannot write {target}. Check the destination and its folder access."
        ) from None
    return Path(out)
