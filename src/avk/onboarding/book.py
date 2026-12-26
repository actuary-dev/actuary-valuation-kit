"""Import a policy table and its companion tables as one reconciled book."""

import json
from collections.abc import Mapping as Tables
from dataclasses import dataclass
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

import polars as pl

from avk.inputs.validation import Issue
from avk.onboarding.contracts import _registry
from avk.onboarding.converting import Conversion, convert, identifier_collision, withhold
from avk.onboarding.importing import (
    ImportPreview,
    ImportVerification,
    _digest,
    _json,
    _preview,
    _publish_folder,
    _ready,
    _source_difference,
    _stage,
    _verify_table,
    preview_import,
)
from avk.onboarding.mapping import Mapping, load_mapping
from avk.onboarding.profiling import text_values
from avk.onboarding.proposal import open_questions
from avk.onboarding.reading import read_source
from avk.onboarding.source import SourceTable
from avk.onboarding.tables import book_tables, table_contract
from avk.onboarding.totals import Control
from avk.runtime.errors import AvkError, InputError

SCHEMA = "avk.import-book/1"


@dataclass(frozen=True)
class BookTable:
    """One table of a book: its extract, its mapping and its control totals."""

    path: Path
    mapping: Mapping
    controls: tuple[Control, ...] = ()


@dataclass(frozen=True)
class BookPreview:
    """The evidence for each table, the checks across tables and what only a basis can settle."""

    tables: dict[str, ImportPreview]
    validation: tuple[Issue, ...]
    to_check: tuple[str, ...]


@dataclass(frozen=True)
class BookResult:
    """Locate the published tables and retain their read-back previews."""

    folder: Path
    files: dict[str, Path]
    preview: BookPreview


def load_book(path: str | Path) -> dict[str, BookTable]:
    """Read the list of extracts and mappings. Its paths start from the file's own folder."""
    file = Path(path)
    try:
        data = json.loads(file.read_bytes())
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            raise InputError(f"{file} needs schema {SCHEMA}. Check the file version.")
        product, entries = str(data["product"]), dict(data["tables"])
        if unknown := data.keys() - {"schema", "product", "tables"}:
            raise InputError(f"{file} has an unknown entry {sorted(unknown)[0]}.")
        tables = {}
        for name, entry in entries.items():
            if unknown := entry.keys() - {"source", "mapping", "controls"}:
                raise InputError(f"{file}: {name} has an unknown entry {sorted(unknown)[0]}.")
            tables[name] = BookTable(
                file.parent / entry["source"],
                load_mapping(file.parent / entry["mapping"]),
                tuple(Control(k, float(v)) for k, v in entry.get("controls", {}).items()),
            )
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise InputError(
            f"Cannot read the book file {file}. Give a product, and a source and a mapping "
            f"for each table ({type(exc).__name__})."
        ) from None
    if wrong := [n for n, t in tables.items() if t.mapping.product != product]:
        raise InputError(f"The mapping of {wrong[0]} is not for {product}. Check the book file.")
    return tables


def _product(tables: Tables[str, BookTable]) -> str:
    """The one product of a book whose tables are all named, known and present."""
    products = {t.mapping.product for t in tables.values()}
    if len(products) != 1:
        raise InputError("Give the tables of one product.")
    product = products.pop()
    known = book_tables(product)
    for name, table in tables.items():
        if name not in known:
            raise InputError(f"{product} has no table {name}. Choose from {', '.join(known)}.")
        if table.mapping.table != name:
            raise InputError(
                f"The mapping given for {name} was written for {table.mapping.table or 'no table'}."
            )
    for name, required in known.items():
        if required and name not in tables:
            raise InputError(f"{product} needs the table {name}. Add its extract and mapping.")
    return product


def _identifier(product: str, name: str) -> str:
    return next(f.name for f in table_contract(product, name).fields if f.kind == "identifier")


def _original_keys(source: SourceTable, mapping: Mapping, field: str) -> pl.Series:
    column = mapping.fields[field].source
    if column is None or column not in source.columns:
        return pl.repeat(None, source.frame.height, dtype=pl.String, eager=True).rename(field)
    return source.frame[column].cast(pl.String).rename(field)


def _within(keys: pl.Series, chosen: pl.Series, others: pl.Series | None = None) -> pl.Series:
    found = keys.is_in(chosen.drop_nulls().implode())
    if others is not None:
        found &= ~keys.is_in(others.drop_nulls().implode())
    return found.fill_null(False)


def _convert(
    product: str,
    sources: Tables[str, SourceTable],
    mappings: Tables[str, Mapping],
    valuation_date: date,
) -> dict[str, Conversion]:
    """Convert each table, then keep policies and their companion rows together.

    A companion row of an excluded policy is excluded with it, before its own checks. A policy
    with a rejected companion row is rejected, because part of its data is missing, and the
    other rows of a rejected policy leave the book too."""
    main, *linked = [name for name in book_tables(product) if name in sources]
    names = {name: _identifier(product, name) for name in sources}
    originals = {
        name: _original_keys(sources[name], mappings[name], names[name]) for name in sources
    }
    keys = {name: text_values(original) for name, original in originals.items()}
    # Spelling differences between tables can be harmless. A collision within one table
    # makes the original spelling significant throughout the book.
    if any(identifier_collision(original, keys[name]) for name, original in originals.items()):
        keys = {
            name: original.set(keys[name].is_null(), None) for name, original in originals.items()
        }
    policies = convert(
        sources[main],
        mappings[main],
        table_contract(product, main),
        valuation_date,
        book_keys=keys[main],
    )
    kept = keys[main].filter(~policies.excluded_mask)
    outside = keys[main].filter(policies.excluded_mask)
    done = {}
    for name in linked:
        done[name] = convert(
            sources[name],
            mappings[name],
            table_contract(product, name),
            valuation_date,
            leave_out=(_within(keys[name], outside, kept), names[name], "The policy is excluded."),
            book_keys=keys[name],
        )
        broken = keys[name].filter(~(done[name].accepted_mask | done[name].excluded_mask))
        policies = withhold(
            sources[main],
            policies,
            _within(keys[main], broken),
            names[main],
            f"rejected row in {name}",
            reject=True,
        )
    accepted = keys[main].filter(policies.accepted_mask)
    refused = keys[main].filter(~(policies.accepted_mask | policies.excluded_mask))
    for name in linked:
        done[name] = withhold(
            sources[name],
            done[name],
            _within(keys[name], refused, accepted),
            names[name],
            "The policy is rejected.",
            reject=False,
        )
    return {main: policies, **done}


def _linked_issues(
    product: str, frames: Tables[str, pl.DataFrame], valuation_date: date
) -> tuple[Issue, ...]:
    """The product's own checks of companion rows against the policies that are written."""
    main, *linked = [name for name in book_tables(product) if name in frames]
    policies = frames[main]
    if not linked or policies.is_empty():
        return ()
    validator = _registry().for_code(product).validator()
    companions = {name: frames[name] for name in linked}
    numbers = policies[_identifier(product, main)].implode()
    return (
        *validator.validate_companions(policies, companions, valuation_date),
        *validator.companion_orphans(lambda ids: ids.cast(pl.String).is_in(numbers), companions),
    )


def _to_check(product: str, frames: Tables[str, pl.DataFrame]) -> tuple[str, ...]:
    return tuple(
        f"{name}: {f.name} ({frames[name][f.name].n_unique()} different value(s)) is checked "
        f"against {f.lookup} when the book is attached to a run file."
        for name in frames
        for f in table_contract(product, name).fields
        if f.lookup and f.name in frames[name]
    )


def _read(tables: Tables[str, BookTable]) -> dict[str, SourceTable]:
    return {name: read_source(t.path, t.mapping.reader) for name, t in tables.items()}


def preview_book(tables: Tables[str, BookTable], valuation_date: date) -> BookPreview:
    """Review every table and the checks across tables before anything is written."""
    product = _product(tables)
    sources = _read(tables)
    questions = {n: open_questions(sources[n], t.mapping) for n, t in tables.items()}
    if any(questions.values()):
        # The tables cannot be compared before each column has its meaning.
        previews = {
            n: preview_import(sources[n], t.mapping, valuation_date, t.controls)
            for n, t in tables.items()
        }
        return BookPreview(previews, (), ())
    mappings = {n: t.mapping for n, t in tables.items()}
    conversions = _convert(product, sources, mappings, valuation_date)
    frames = {n: c.frame for n, c in conversions.items()}
    return BookPreview(
        {
            n: _preview(
                sources[n],
                mappings[n],
                table_contract(product, n),
                conversions[n],
                frames[n],
                valuation_date,
                tables[n].controls,
                (),
            )
            for n in conversions
        },
        _linked_issues(product, frames, valuation_date),
        _to_check(product, frames),
    )


def rejected_rows(tables: Tables[str, BookTable], valuation_date: date) -> dict[str, str]:
    """For each table with rejected rows, their row numbers and reasons as CSV text."""
    product = _product(tables)
    done = _convert(
        product, _read(tables), {n: t.mapping for n, t in tables.items()}, valuation_date
    )
    return {
        name: conversion.rejected.select(conversion.rejected.columns[:2]).write_csv()
        for name, conversion in done.items()
        if conversion.rejected.height
    }


def _guard_links(issues: tuple[Issue, ...]) -> None:
    for issue in issues:
        if issue.severity == "error":
            raise InputError(issue.message)


def write_book(
    tables: Tables[str, BookTable],
    out: str | Path,
    valuation_date: date,
    accept_rejected: str = "",
) -> BookResult:
    """Publish all tables together, or nothing. Each table keeps its own import record."""
    path = Path(out)
    product = _product(tables)
    with _publish_folder(path) as directory:
        sources = _read(tables)
        for name, table in tables.items():
            _ready(sources[name], table.mapping, name + ": ")
        mappings = {n: t.mapping for n, t in tables.items()}
        conversions = _convert(product, sources, mappings, valuation_date)
        frames = {n: c.frame for n, c in conversions.items()}
        previews, records = {}, {}
        for name, conversion in conversions.items():
            folder = directory / name
            folder.mkdir()
            previews[name] = _stage(
                folder,
                sources[name],
                mappings[name],
                table_contract(product, name),
                valuation_date,
                conversion,
                tables[name].controls,
                accept_rejected,
                name + ": ",
            )
            records[name] = {"sha256": _digest(folder / "import.json")}
        issues = _linked_issues(product, frames, valuation_date)
        _guard_links(issues)
        preview = BookPreview(previews, issues, _to_check(product, frames))
        _json(
            directory / "import.json",
            {
                "schema": SCHEMA,
                "product": product,
                "policy_table": next(iter(conversions)),
                "engine_version": version("actuary-valuation-kit"),
                "created": datetime.now(UTC).isoformat(),
                "valuation_date": valuation_date.isoformat(),
                "accept_rejected": accept_rejected,
                "tables": records,
                "findings": [{"severity": i.severity, "message": i.message} for i in issues],
                "to_check": list(preview.to_check),
            },
        )
    return BookResult(path, {n: path / n / f"{n}.parquet" for n in conversions}, preview)


def verify_book(folder: Path, manifest: dict[str, Any], source: Path | None) -> ImportVerification:
    """Check each table's record and files, the links between tables and optional extracts."""
    problems: list[str] = []
    try:
        product = manifest["product"]
        records = manifest["tables"]
        known = book_tables(product)
        if not records.keys() <= known.keys() or any(
            required and name not in records for name, required in known.items()
        ):
            raise ValueError("Invalid book members")
        for name, record in records.items():
            if _digest(folder / name / "import.json") != record["sha256"]:
                problems.append(f"{name}: the import record differs from the book record.")
            problems += [f"{name}: {p}" for p in _verify_table(folder / name, name)]
        if problems:
            return ImportVerification(False, tuple(problems))
        valuation_date = date.fromisoformat(manifest["valuation_date"])
        frames = {n: pl.read_parquet(folder / n / f"{n}.parquet") for n in records}
        issues = _linked_issues(product, frames, valuation_date)
        problems += [i.message for i in issues if i.severity == "error"]
        if source is not None:
            problems += _compare_sources(folder, product, load_book(source), frames, valuation_date)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        pl.exceptions.PolarsError,
        AvkError,
    ) as exc:
        problems.append(f"Cannot verify the book record or its files ({type(exc).__name__}).")
    return ImportVerification(not problems, tuple(problems))


def _compare_sources(
    folder: Path,
    product: str,
    tables: dict[str, BookTable],
    frames: dict[str, pl.DataFrame],
    valuation_date: date,
) -> list[str]:
    """Convert the extracts again with the recorded mappings and compare the result."""
    if tables.keys() != frames.keys():
        return ["The book file lists other tables than the import."]
    records = {n: json.loads((folder / n / "import.json").read_bytes())["source"] for n in frames}
    mappings = {n: load_mapping(folder / n / "mapping.json") for n in frames}
    sources = {n: read_source(tables[n].path, mappings[n].reader) for n in frames}
    changed = [
        f"{n}: the source differs from its recorded fingerprint."
        for n in frames
        if (sources[n].sha256, sources[n].size) != (records[n]["sha256"], records[n]["size"])
    ]
    if changed:
        return changed
    fresh = _convert(product, sources, mappings, valuation_date)
    return [
        difference
        for n in frames
        if (difference := _source_difference(n, sources[n], fresh[n], frames[n])) is not None
    ]
