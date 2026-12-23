"""Actual against expected on one annual probability table, and a proposed new table.

`experience_study` compares the events of a period with those the current table expects.
`propose_table` writes the table the study points to as a new file with the status
`proposed`, and `shadow_run` writes a run file that values the book on it beside the current
basis. Nothing here changes the current basis: its run file and tables are only read, and no
approval is recorded.
"""

import csv
import hashlib
import io
import json
import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.analysis.output_paths import protect_inputs, run_input_paths
from avk.inputs.public_formats import field_name
from avk.inputs.sources import CsvSource, ParquetSource, Sources
from avk.model.data import Axis, Table
from avk.products.registry import ProductRegistry
from avk.runs.check import check
from avk.runs.config import RunConfig
from avk.runs.run_file import normalize, path_sites, read_run_file, rebase_path, set_site
from avk.runtime.errors import ConfigError, InputError, OutputError

Array = npt.NDArray[np.float64]
Index = npt.NDArray[np.int64]
Weight = Literal["events", "amounts"]

PRODUCT = "TERM"
# Table: its public format and the key columns of that format, in the order of the table's axes.
TABLES = {
    "lapse_rates_term": ("avk_lapse_v1", ("year", "channel")),
    "mortality": ("avk_mortality_v1", ("age", "field")),
}
FULL_CREDIBILITY = 1082.22  # (1.645 / 0.05)^2 events: within 5% with 90% probability
SHADOW_CASE = "Proposed basis"
AMOUNTS = ("Exposure_Amount", "Event_Amount")
MEASURES: dict[str, type[pl.DataType]] = {
    "Exposure_Years": pl.Float64,
    "Events": pl.Float64,
    "Expected_Events": pl.Float64,
    "AE_Events": pl.Float64,
    "AE_Lower": pl.Float64,
    "AE_Upper": pl.Float64,
    "Exposure_Amount": pl.Float64,
    "Event_Amount": pl.Float64,
    "Expected_Amount": pl.Float64,
    "AE_Amount": pl.Float64,
    "Credibility": pl.Float64,
    "Factor": pl.Float64,
    "Reason": pl.String,
}
DEFINITIONS = {
    "Exposure_Years": "Initial exposure: a policy with the event counts for its whole year.",
    "Expected_Events": "Exposure times the current rate (and any Loading, at most 1), per row.",
    "AE_Events": "Events divided by expected events; blank where none are expected.",
    "AE_Lower, AE_Upper": "Approximate 95% interval of AE_Events for Poisson events, on the "
    "square-root scale: (sqrt(events) -/+ 0.98)^2 / expected; blank below 5 events.",
    "AE_Amount": "The same ratio by amount; it has no interval.",
    "Credibility": "min(1, sqrt(expected events / events for full credibility)).",
    "Factor": "Credibility x A/E + (1 - credibility) x 1.",
    "Applied_Factor": "The factor of the cell's group, which a proposal uses.",
}


@dataclass(frozen=True)
class ExperienceStudy:
    """Actual against expected by table cell and by group, and the factor of each group."""

    product: str
    table: str
    group_by: tuple[str, ...]
    parameters: Mapping[str, Any]
    by_cell: pl.DataFrame  # the cells with exposure or events
    by_group: pl.DataFrame
    total: Mapping[str, Any]
    warnings: tuple[str, ...]
    notes: tuple[str, ...]
    table_sha256: str
    experience_sha256: str
    files: tuple[Path, ...] = ()
    # Where the study's inputs are: never written out, and never written to.
    source: Path = field(default_factory=Path, repr=False)
    inputs: frozenset[Path] = field(default_factory=frozenset, repr=False)


@dataclass(frozen=True)
class Proposal:
    """A new table file that nobody has approved, and the record of how it was made."""

    table: str
    path: Path
    record: Path
    sha256: str
    current_sha256: str
    capped: tuple[Mapping[str, Any], ...]
    status: str = "proposed"


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _read(path: Path, keys: tuple[str, ...]) -> tuple[pl.DataFrame, str]:
    """The experience file and the digest of the bytes it was read from."""
    try:
        content = path.read_bytes()
        if path.suffix.lower() == ".parquet":
            return ParquetSource.read(io.BytesIO(content)), _digest(content)
        header = next(csv.reader(io.StringIO(content.decode("utf-8-sig"))), [])
        repeated = sorted({name for name in header if header.count(name) > 1})
        if repeated:
            raise InputError(f"Experience file: column(s) {repeated} appear twice")
        numeric = {*keys, "Exposure_Years", "Events", *AMOUNTS, "Loading"} - {"field"}
        text = {name.strip() for name in header if name.strip() not in numeric}
        return CsvSource.read(io.BytesIO(content), text=text), _digest(content)
    except (OSError, UnicodeError, csv.Error, pl.exceptions.PolarsError) as exc:
        kind = type(exc).__name__
        raise InputError(f"Experience file {path.name} cannot be read ({kind})") from exc


def _refuse(bad: npt.NDArray[np.bool_], problem: str) -> None:
    if bad.any():
        raise InputError(f"Experience file: data row {int(np.argmax(bad)) + 1}: {problem}")


def _numbers(frame: pl.DataFrame, name: str) -> Array:
    if not frame.schema[name].is_numeric():
        raise InputError(f"Experience file: {name} must hold numbers")
    values = frame[name].cast(pl.Float64).fill_null(float("nan")).to_numpy()
    _refuse(~np.isfinite(values), f"{name} is missing or not a finite number")
    return np.asarray(values)


def _positions(axis: Axis, column: str, frame: pl.DataFrame, names: tuple[str, ...]) -> Index:
    """The table row or column each key reads, by the rule the model itself applies."""
    if names:
        keys = frame[column].cast(pl.String).to_list()
        found = {name: index for index, name in enumerate(names)}
        _refuse(np.array([key not in found for key in keys], bool), f"{column} not in {names}")
        return np.array([found[key] for key in keys], np.int64)
    values = _numbers(frame, column)
    _refuse(values != np.floor(values), f"{column} must be a whole number")
    if axis.kind == "keymap":
        place = {key: index for index, key in enumerate(axis.keys)}
        _refuse(
            np.array([key not in place for key in values], bool), f"{column} not in {axis.keys}"
        )
        return np.array([place[key] for key in values], np.int64)
    start = axis.start or 0
    last = start + axis.size - 1
    if axis.below != "clamp":
        _refuse(values < start, f"{column} is below {start}, the first of the table")
    if axis.above != "clamp":
        _refuse(values > last, f"{column} is above {last}, the last of the table")
    return np.asarray(np.clip(values, start, last) - start, np.int64)


def _labels(table: Table, names: tuple[str, ...]) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
    first, second = table.axes
    start = first.start or 0
    return tuple(range(start, start + first.size)), names or second.keys


def _checked(
    frame: pl.DataFrame, keys: tuple[str, ...], loaded: bool
) -> tuple[dict[str, Array], list[str]]:
    """The measures of each row, after the checks a count or an amount must pass."""
    needed = (*keys, "Exposure_Years", "Events")
    missing = [name for name in needed if name not in frame.columns]
    if missing:
        raise InputError(f"Experience file: missing column(s) {missing}; it needs {list(needed)}")
    if frame.is_empty():
        raise InputError("Experience file: no rows")
    given = [name for name in AMOUNTS if name in frame.columns]
    if len(given) == 1:
        raise InputError(f"Experience file: {AMOUNTS[0]} and {AMOUNTS[1]} are given together")
    if given and "Currency" in frame.columns:
        held = sorted(frame["Currency"].cast(pl.String).drop_nulls().unique())
        if len(held) > 1:
            raise InputError(
                f"Experience file: the amounts are in {', '.join(held)}. Study each currency alone"
            )
    if "Loading" in frame.columns and not loaded:
        raise InputError("Experience file: Loading applies to mortality only")
    columns = ["Exposure_Years", "Events", *given]
    columns += ["Loading"] if "Loading" in frame.columns else []
    values = {name: _numbers(frame, name) for name in columns}
    for name in columns:
        _refuse(values[name] < 0, f"{name} is negative")
    exposure, events = values["Exposure_Years"], values["Events"]
    _refuse(events != np.floor(events), "Events must be a whole number")
    above = events > exposure
    _refuse(above & (exposure <= 1), "Events are above Exposure_Years")
    warnings = []
    if above.any():
        warnings.append(f"{int(above.sum())} grouped rows have more events than exposure years.")
    others = [name for name in frame.columns if name not in (*needed, *AMOUNTS, "Loading")]
    repeated = frame.height - frame.unique().height
    if others and repeated:
        warnings.append(
            f"{repeated} rows repeat an earlier row in every column, {', '.join(others)} "
            "included. Each row counts: remove those entered twice."
        )
    if given:
        amount, paid = values["Exposure_Amount"], values["Event_Amount"]
        _refuse((exposure == 0) & (amount > 0), "Exposure_Amount without Exposure_Years")
        _refuse((events == 0) & (paid > 0), "Event_Amount without Events")
        if (paid > amount).any():
            count = int((paid > amount).sum())
            warnings.append(f"{count} rows have a larger Event_Amount than Exposure_Amount.")
    return values, warnings


def _sums(values: Array, group: Index, count: int) -> list[float]:
    """Exactly rounded totals, so the order of the rows changes nothing."""
    order = np.argsort(group, kind="stable")
    ordered = values[order]
    bounds = np.searchsorted(group[order], np.arange(count + 1))
    return [math.fsum(ordered[a:b]) for a, b in zip(bounds, bounds[1:], strict=False)]


def _ratio(actual: float, expected: float) -> float | None:
    return actual / expected if expected > 0 else None


@dataclass(frozen=True)
class _Method:
    weight: Weight
    full_credibility: float
    minimum_events: float

    def row(self, sums: Mapping[str, float]) -> dict[str, Any]:
        events, expected = sums["Events"], sums["Expected_Events"]
        by_number = _ratio(events, expected)
        amounts = "Expected_Amount" in sums
        by_amount = _ratio(sums["Event_Amount"], sums["Expected_Amount"]) if amounts else None
        lower = upper = None
        if by_number is not None and events >= 5:
            root = math.sqrt(events)
            lower, upper = ((root + side * 0.98) ** 2 / expected for side in (-1, 1))
        credibility = min(1.0, math.sqrt(expected / self.full_credibility))
        ratio = by_number if self.weight == "events" else by_amount
        reason = None
        if ratio is None:
            reason = "no expected events"
        elif events < self.minimum_events:
            reason = f"fewer than {self.minimum_events:g} events"
        factor = 1.0
        if ratio is not None and reason is None:
            factor = credibility * ratio + (1 - credibility)
        return {
            "Exposure_Years": sums["Exposure_Years"],
            "Events": events,
            "Expected_Events": expected,
            "AE_Events": by_number,
            "AE_Lower": lower,
            "AE_Upper": upper,
            "Exposure_Amount": sums.get("Exposure_Amount"),
            "Event_Amount": sums.get("Event_Amount"),
            "Expected_Amount": sums.get("Expected_Amount"),
            "AE_Amount": by_amount,
            "Credibility": credibility,
            "Factor": factor,
            "Reason": reason,
        }

    def rows(self, values: Mapping[str, Array], group: Index, count: int) -> list[dict[str, Any]]:
        sums = {name: _sums(column, group, count) for name, column in values.items()}
        return [self.row({name: column[i] for name, column in sums.items()}) for i in range(count)]


def _method(weight: Weight, full_credibility: float, minimum_events: float) -> _Method:
    if weight not in ("events", "amounts"):
        raise ConfigError("Experience study: weight is events or amounts")
    if not math.isfinite(full_credibility) or full_credibility <= 0:
        raise ConfigError("Experience study: the events for full credibility must be above 0")
    if not math.isfinite(minimum_events) or minimum_events < 0:
        raise ConfigError("Experience study: the minimum number of events cannot be negative")
    return _Method(weight, full_credibility, minimum_events)


def _write(path: Path, content: bytes) -> Path:
    """Write a file of a study, preserving the files of another study."""
    try:
        if path.exists() and path.read_bytes() != content:
            raise OutputError(f"{path.name} is of another study: choose another output folder")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    except OSError as exc:
        raise OutputError(f"Cannot write {path.name}: {type(exc).__name__}") from exc
    return path


def _json(content: Mapping[str, Any]) -> bytes:
    return (json.dumps(content, indent=2, allow_nan=False, default=str) + "\n").encode()


def _notes(
    table: str, frame: pl.DataFrame, keys: tuple[str, ...], codes: Sequence[str]
) -> Iterator[str]:
    yield "Rates are those of the table itself, before margins, shocks and case overrides."
    if table == "mortality":
        yield (
            "The model also multiplies this rate by a loading for smoker status and sum assured. "
            + (
                "The file's Loading column brings it into the expected deaths."
                if "Loading" in frame.columns
                else "The file has no Loading column, so a loading of 1 is assumed."
            )
        )
        yield "Reinsurance premiums read their own table, reinsurance_mortality: it stays as it is."
    else:
        yield (
            "The model lets policies lapse only at the end of a paid period, and after the premium "
            "payment term only when lapses_after_payment_term is 1. Leave out exposure in which "
            "no lapse could happen."
        )
    registry = ProductRegistry.default()
    others = [
        code
        for code in codes
        if code != PRODUCT
        and table
        in {b.logical_name for b in registry.for_code(code).assumption_spec().tables.values()}
    ]
    if others:
        yield f"{', '.join(others)} of this run file read the same table: a new one moves them too."
    known = {*keys, "Exposure_Years", "Events", *AMOUNTS, "Loading"}
    unused = [name for name in frame.columns if name not in known]
    if unused:
        yield f"Columns not used: {', '.join(unused)}."


def experience_study(
    config: str | Path | RunConfig,
    experience: str | Path,
    *,
    table: str,
    product: str | None = None,
    weight: Weight = "events",
    group_by: Sequence[str] = (),
    full_credibility: float = FULL_CREDIBILITY,
    minimum_events: float = 0,
    output: str | Path | None = None,
    root: str | Path | None = None,
) -> ExperienceStudy:
    """Compare the events of a period with those the run file's current table expects.

    `experience` is a CSV or Parquet file with the key columns of the table file, the initial
    exposure `Exposure_Years` and the `Events` of each cell or policy-year; `Exposure_Amount`
    and `Event_Amount` add the comparison by amount. `group_by` names the key columns that get
    a factor each; without it one factor covers the table.
    """
    if table not in TABLES:
        raise ConfigError(f"No experience study of table {table!r}; it takes {sorted(TABLES)}")
    if product not in (None, PRODUCT):
        raise ConfigError(f"No experience study of product {product!r}; it takes {PRODUCT}")
    method = _method(weight, full_credibility, minimum_events)
    _, keys = TABLES[table]
    groups = tuple(key for key in keys if key in group_by)
    unknown = [name for name in group_by if name not in keys]
    if unknown:
        raise ConfigError(f"Cannot group {table} by {unknown}; its key columns are {list(keys)}")
    report = check(config, root=root)
    codes = report.config.products_to_run
    if PRODUCT not in codes:
        raise ConfigError(f"The run file values {list(codes)}; the study needs {PRODUCT}")
    current = report.products.get(PRODUCT, report).tables[table]
    binding = ProductRegistry.default().for_code(PRODUCT).assumption_spec().tables[table]
    names = tuple(map(field_name, binding.columns)) if binding.kind == "age_sex" else ()

    location = report.inputs.location(table)
    source = Path(experience)
    inputs = frozenset(run_input_paths(report, root) | {source})
    frame, digest = _read(source, keys)
    values, warnings = _checked(frame, keys, table == "mortality")
    if weight == "amounts" and "Event_Amount" not in values:
        raise InputError(f"Experience file: weight by amount needs {AMOUNTS[0]} and {AMOUNTS[1]}")

    first, second = (
        _positions(axis, key, frame, names if axis.kind == "keymap" else ())
        for axis, key in zip(current.axes, keys, strict=True)
    )
    rate = np.minimum(current.values[first, second] * values.pop("Loading", np.ones(1)), 1.0)
    values["Expected_Events"] = values["Exposure_Years"] * rate
    if "Exposure_Amount" in values:
        values["Expected_Amount"] = values["Exposure_Amount"] * rate

    labels = _labels(current, names)
    width = len(labels[1])
    cells, cell = np.unique(first * width + second, return_inverse=True)
    places = [
        {keys[0]: labels[0][index // width], keys[1]: labels[1][index % width]}
        for index in cells.tolist()
    ]
    parts = zip(keys, np.divmod(cells, width), (width, 1), strict=True)
    grouped = sum((part * size for key, part, size in parts if key in groups), np.zeros_like(cells))
    _, example, of_cell = np.unique(grouped, return_index=True, return_inverse=True)
    by_group = [
        {key: places[index][key] for key in groups} | row
        for index, row in zip(
            example.tolist(), method.rows(values, of_cell[cell], len(example)), strict=True
        )
    ]
    by_cell = [
        place | row | {"Applied_Factor": by_group[group]["Factor"]}
        for place, row, group in zip(
            places, method.rows(values, cell, len(cells)), of_cell.tolist(), strict=True
        )
    ]
    key_types = {key: pl.String if key == "field" else pl.Int64 for key in keys}
    study = ExperienceStudy(
        PRODUCT,
        table,
        groups,
        {
            "weight": weight,
            "full_credibility": full_credibility,
            "minimum_events": minimum_events,
        },
        pl.DataFrame(by_cell, {**key_types, **MEASURES, "Applied_Factor": pl.Float64}),
        pl.DataFrame(by_group, {**{key: key_types[key] for key in groups}, **MEASURES}),
        method.rows(values, np.zeros(frame.height, np.int64), 1)[0],
        tuple(warnings),
        tuple(_notes(table, frame, keys, codes)),
        report.inputs.fingerprints[table],
        digest,
        source=Path(location.path or ""),
        inputs=inputs,
    )
    return study if output is None else _written(study, Path(output))


def _written(study: ExperienceStudy, folder: Path) -> ExperienceStudy:
    content = {
        "product": study.product,
        "table": study.table,
        "table_sha256": study.table_sha256,
        "experience_sha256": study.experience_sha256,
        "group_by": list(study.group_by),
        "parameters": dict(study.parameters),
        "total": dict(study.total),
        "groups": study.by_group.to_dicts(),
        "warnings": list(study.warnings),
        "notes": list(study.notes),
        "definitions": DEFINITIONS,
    }
    files = (
        ("experience_by_cell.csv", study.by_cell.write_csv().encode()),
        ("experience_by_group.csv", study.by_group.write_csv().encode()),
        ("experience.json", _json(content)),
    )
    protect_inputs((folder / name for name, _ in files), study.inputs)
    written = tuple(_write(folder / name, data) for name, data in files)
    return replace(study, files=written)


def _with_values(content: bytes, values: Sequence[float | None]) -> bytes:
    """The CSV text with new numbers in its value column; None keeps a cell as it is written."""
    header, *lines = content.decode("utf-8").splitlines(keepends=True)
    columns = [name.strip().strip('"').strip() for name in header.lstrip("\ufeff").split(",")]
    place = columns.index("value")
    result, new = [header], iter(values)
    for line in lines:
        value = next(new) if line.strip() else None
        if value is not None:
            text = line.rstrip("\r\n")
            cells = text.split(",")
            cells[place] = repr(value)
            line = ",".join(cells) + line[len(text) :]
        result.append(line)
    return "".join(result).encode()


def propose_table(study: ExperienceStudy, output: str | Path) -> Proposal:
    """Write the current table times the study's factors as a new file, at most 1 per cell.

    Only the value column changes, and a cell whose factor is 1 keeps its text. The record
    `proposal.json` beside it has the status `proposed`. The current table is only read.
    """
    form, keys = TABLES[study.table]
    if not study.source.is_file():
        raise ConfigError(f"A proposal for {study.table} needs a table read from a file")
    content = study.source.read_bytes()
    if _digest(content) != study.table_sha256:
        raise ConfigError(f"{study.source.name} has changed since the study: run the study again")
    parquet = study.source.suffix.lower() == ".parquet"
    reader = ParquetSource.read if parquet else CsvSource.read
    frame = reader(io.BytesIO(content))
    if set(frame.columns) != {*keys, "value"}:
        raise ConfigError(f"A proposal for {study.table} needs a table in the {form} layout")
    factors = {
        tuple(row[key] for key in study.group_by): row["Factor"]
        for row in study.by_group.iter_rows(named=True)
    }
    # A Parquet table may hold its years as text or decimals, as the engine accepts them.
    types = {key: pl.String if key == "field" else pl.Int64 for key in study.group_by}
    groups = list(frame.select(pl.col(key).cast(kind) for key, kind in types.items()).iter_rows())
    if lost := [group for group in factors if group and group not in groups]:
        raise ConfigError(f"{study.source.name} has no cell of the group(s) {lost}")
    values: list[float | None] = []
    capped = []
    for index, row in enumerate(frame.iter_rows(named=True)):  # table cells, never policies
        factor = factors.get(groups[index] if groups else (), 1.0)
        current = float(row["value"])  # a Parquet table may hold it as text or a decimal
        proposed = current * factor
        if proposed > 1:
            capped.append({key: row[key] for key in keys} | {"uncapped": proposed})
            proposed = 1.0
        values.append(None if proposed == current else proposed)
    expected = frame.with_columns(
        value=pl.Series(values, dtype=pl.Float64).fill_null(frame["value"].cast(pl.Float64))
    )
    if parquet:
        buffer = io.BytesIO()
        expected.write_parquet(buffer)
        new = buffer.getvalue()
    else:
        new = _with_values(content, values)
    read = reader(io.BytesIO(new)).with_columns(pl.col("value").cast(pl.Float64))
    if not read.equals(expected):
        raise OutputError(f"{study.source.name} cannot be copied cell by cell")

    folder = Path(output)
    path = folder / f"{study.table}_proposed{'.parquet' if parquet else '.csv'}"
    shown = [*study.group_by, "Events", "Expected_Events", "AE_Events", "AE_Amount"]
    record = {
        "status": "proposed",
        "meaning": "Nobody has approved this table. A run uses it only if its run file names it.",
        "product": study.product,
        "table": study.table,
        "format": form,
        "current_sha256": study.table_sha256,
        "proposed_file": path.name,
        "proposed_sha256": _digest(new),
        "experience_sha256": study.experience_sha256,
        "method": {name: DEFINITIONS[name] for name in ("Credibility", "Factor")},
        "parameters": dict(study.parameters),
        "group_by": list(study.group_by),
        "factors": study.by_group.select(*shown, "Credibility", "Factor", "Reason").to_dicts(),
        "capped_cells": len(capped),
        "capped": capped,
        "warnings": list(study.warnings),
        "notes": list(study.notes),
    }
    saved = folder / "proposal.json"
    protect_inputs((path, saved), study.inputs | {study.source})
    _write(path, new)
    _write(saved, _json(record))
    return Proposal(study.table, path, saved, _digest(new), study.table_sha256, tuple(capped))


def shadow_run(
    config: str | Path, proposal: Proposal, output: str | Path, *, root: str | Path | None = None
) -> Path:
    """Write a run file that values the base beside one case on the proposed table.

    Everything else is the base run file's own; its cases, if any, are left out. The new file is
    checked and not run. It writes its results to its own folder under `output`.
    """
    base, folder = Path(config), Path(output)
    raw, _ = read_run_file(base)
    try:
        settings, _ = normalize(raw, RunConfig)
    except ValueError as exc:
        raise ConfigError(f"{base.name}: {exc}") from exc
    if settings.get("Run_Type") not in ("Valuation", "Sensitivities"):
        raise ConfigError("A shadow run needs a Valuation or Sensitivities run file")
    form, _ = TABLES[proposal.table]
    if _digest(proposal.path.read_bytes()) != proposal.sha256:
        raise ConfigError(f"{proposal.path.name} has changed since it was proposed")
    path = folder / "shadow_run.json"
    inputs = {base, proposal.path, proposal.record}
    inputs.update(
        base.parent / value for _, value, kind in path_sites(settings) if kind != "opaque"
    )
    original = RunConfig.model_validate(settings)
    if original.inputs is not None:
        locations = Sources.resolve(original.inputs, base=base.resolve().parent).locations
        inputs.update(Path(item.path) for item in locations.values() if item.path)
    protect_inputs((path,), inputs)
    settings.pop("Cases", None)
    settings.pop("Scope_Digest", None)  # the pin covers the base run file, not this one
    for where, value, kind in list(path_sites(settings)):
        if kind == "path":
            set_site(settings, where, rebase_path(value, base.parent, folder))
    source = {"Path": rebase_path(proposal.path.name, proposal.path.parent, folder), "Format": form}
    if proposal.path.suffix == ".parquet":
        source["Source"] = "parquet"
    settings["Cases"] = [{"Name": SHADOW_CASE, "Overrides": {"Tables": {proposal.table: source}}}]
    settings["Output_path"] = str((folder / "shadow_output").resolve())
    created = not path.exists()
    _write(path, _json(settings))
    try:
        report = check(path, root=root)
        if report.inputs.fingerprints[proposal.table] != proposal.current_sha256:
            raise ConfigError(f"The run file's {proposal.table} is not the table of the proposal")
    except Exception:
        if created:
            path.unlink()
        raise
    return path
