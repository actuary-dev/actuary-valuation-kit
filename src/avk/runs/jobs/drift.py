"""What moved between the published months of a schedule, against limits the user states.

Everything comes from published records: the current publication of each month, its job
manifest and its result files, each checked against its digest before it is read. Nothing is
projected and no cause is claimed. No limit is assumed: a figure is compared only with what
the limits file says.
"""

import hashlib
import math
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Self

import polars as pl
from pydantic import Field, ValidationError, model_validator

from avk.outputs.names import column_name
from avk.runs.jobs import service
from avk.runs.jobs.feeds import Declaration
from avk.runs.jobs.manifest import check_results
from avk.runs.jobs.records import Manifest
from avk.runs.jobs.schedule import current_publication, read_schedule
from avk.runs.jobs.snapshot import _raw
from avk.runs.jobs.store import JobError, store_folder

STEP = "Projection_Step"
Verdict = Literal["within", "above", "unknown"]


class Figure(Declaration):
    """One value of a published table and how far it may move."""

    name: str = Field(alias="Name", min_length=1)
    result: str = Field(alias="Result", min_length=1)
    column: str = Field(alias="Column", min_length=1)
    step: int = Field(default=0, alias="Step", ge=0)
    absolute: float | None = Field(default=None, alias="Absolute", ge=0, allow_inf_nan=False)
    relative: float | None = Field(default=None, alias="Relative", ge=0, allow_inf_nan=False)
    total_absolute: float | None = Field(
        default=None, alias="Total_Absolute", ge=0, allow_inf_nan=False
    )
    total_relative: float | None = Field(
        default=None, alias="Total_Relative", ge=0, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def limited(self) -> Self:
        limits = (self.absolute, self.relative, self.total_absolute, self.total_relative)
        if all(limit is None for limit in limits):
            raise ValueError("State a limit: Absolute, Relative, Total_Absolute or Total_Relative")
        return self


class Limits(Declaration):
    schema_id: Literal["avk.drift-limits/1"] = Field(alias="schema")
    figures: list[Figure] = Field(alias="Figures", min_length=1)

    @model_validator(mode="after")
    def distinct(self) -> Self:
        names = [figure.name for figure in self.figures]
        if len(set(names)) != len(names):
            raise ValueError("Give every figure its own Name")
        return self


@dataclass(frozen=True)
class Month:
    """One month's current publication, or why it cannot be used."""

    period: str
    version: str | None = None
    job_id: str | None = None
    restated: str | None = None  # the reason of the restatement that is current
    problem: str | None = None


@dataclass(frozen=True)
class Changes:
    """What differs between two published months, by name."""

    inputs: tuple[str, ...]
    formulas: tuple[str, ...]
    engine: tuple[str, str] | None
    source: bool | None  # the engine's source differs; None where a manifest does not record it


@dataclass(frozen=True)
class Movement:
    figure: str
    span: Literal["month", "total"]
    since: str
    period: str
    before: float | None
    after: float | None
    change: float | None
    relative: float | None  # change over the size of the earlier value; None from zero
    absolute_limit: float | None
    relative_limit: float | None
    verdict: Verdict
    note: str = ""


@dataclass(frozen=True)
class Drift:
    """A schedule's movements between published months."""

    name: str
    months: tuple[Month, ...]
    changes: Mapping[str, Changes]  # by the later month
    movements: tuple[Movement, ...]

    @property
    def ok(self) -> bool:
        """Every month is published and verified, and every movement is within its limits."""
        return all(month.problem is None for month in self.months) and all(
            item.verdict == "within" for item in self.movements
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": "avk.drift/1",
            "name": self.name,
            "ok": self.ok,
            "months": [asdict(month) for month in self.months],
            "changes": {period: asdict(item) for period, item in self.changes.items()},
            "movements": [asdict(item) for item in self.movements],
        }


def load_limits(path: str | Path) -> Limits:
    try:
        return Limits.model_validate(_raw(Path(path)))
    except ValidationError as exc:
        error = exc.errors()[0]
        place = ".".join(str(part) for part in error["loc"])
        raise JobError(f"Drift limits, {place or 'file'}: {error['msg']}") from None
    except Exception:
        raise JobError("Cannot read the drift limits file.") from None


@dataclass(frozen=True)
class _Published:
    month: Month
    manifest: Manifest
    values: Mapping[str, float | str]  # by figure: its value, or why it has none


def _value(result: service.JobResult, figure: Figure) -> float | str:
    if figure.result not in result.names:
        return f"no result named {figure.result}"
    written = {column_name(c.name): c.name for c in result.entry(figure.result).columns}
    wanted = column_name(figure.column)
    missing = [name for name in (wanted, STEP) if name not in written]
    if missing:
        return f"{figure.result} has no column {missing[0]}"
    path = result.folder / result.entry(figure.result).parquet.file
    rows = pl.read_parquet(path, columns=list({written[wanted], written[STEP]}))
    values = rows.filter(pl.col(written[STEP]) == figure.step)[written[wanted]]
    if values.len() != 1:
        return f"{figure.result} has {values.len()} rows at step {figure.step}"
    if not values.dtype.is_numeric():
        return f"{figure.column} is not a number"
    value = values.item()
    if value is None or not math.isfinite(value):
        return f"{figure.column} is undefined"
    return float(value)


def _month(store: Path, folder: Path, limits: Limits) -> _Published | Month:
    period = folder.name
    try:
        publication = current_publication(folder)
    except JobError as exc:
        return Month(period, problem=str(exc))
    if publication is None:
        return Month(period, problem="not published")
    month = Month(period, publication.version, publication.job_id, publication.reason)
    try:
        result = service.result(publication.job_id, store=store)
        payload = (result.folder / "manifest.json").read_bytes()
        problems = check_results(result.folder, result.manifest)
        if hashlib.sha256(payload).hexdigest() != publication.manifest_sha256:
            problems.append("the job manifest is not the published one")
    except (JobError, OSError):
        problems = ["its job results cannot be read"]
    if problems:
        return Month(month.period, month.version, month.job_id, month.restated, problems[0])
    values = {figure.name: _value(result, figure) for figure in limits.figures}
    return _Published(month, result.manifest, values)


def _changes(before: Manifest, after: Manifest) -> Changes:
    def differing(old: Mapping[str, str], new: Mapping[str, str]) -> tuple[str, ...]:
        return tuple(sorted(name for name in {*old, *new} if old.get(name) != new.get(name)))

    engines = before.engine.version, after.engine.version
    sources = before.engine.source_sha256, after.engine.source_sha256
    return Changes(
        differing(
            {name: item.sha256 for name, item in before.inputs.items() if name != "run_file"},
            {name: item.sha256 for name, item in after.inputs.items() if name != "run_file"},
        ),
        differing(
            {code: item.kernel_identity for code, item in before.products.items()},
            {code: item.kernel_identity for code, item in after.products.items()},
        ),
        engines if engines[0] != engines[1] else None,
        sources[0] != sources[1] if None not in sources else None,
    )


def _movement(
    figure: Figure,
    span: Literal["month", "total"],
    before: _Published,
    after: _Published,
    absolute: float | None,
    relative: float | None,
) -> Movement:
    old, new = before.values[figure.name], after.values[figure.name]
    place = figure.name, span, before.month.period, after.month.period
    if isinstance(old, str) or isinstance(new, str):
        note = "; ".join(
            f"{item.month.period}: {value}"
            for item, value in ((before, old), (after, new))
            if isinstance(value, str)
        )
        first = None if isinstance(old, str) else old
        second = None if isinstance(new, str) else new
        return Movement(*place, first, second, None, None, absolute, relative, "unknown", note)
    change = new - old
    ratio = change / abs(old) if old else (0.0 if not change else None)
    verdict: Verdict = "within"
    note = ""
    if relative is not None and ratio is None:
        verdict, note = "unknown", "the earlier value is zero, so there is no relative change"
    if (absolute is not None and abs(change) > absolute) or (
        relative is not None and ratio is not None and abs(ratio) > relative
    ):
        verdict, note = "above", ""
    return Movement(*place, old, new, change, ratio, absolute, relative, verdict, note)


def schedule_drift(
    schedule: str | Path,
    limits: str | Path,
    *,
    store: str | Path,
    first: str | None = None,
    last: str | None = None,
) -> Drift:
    """Compare each published month with the one before it, and the last with the first.

    Months without a verified publication are named and left out of the comparison: the next
    month is compared with the last one before the gap. A month of the range the user gives
    that was never recorded is named too; without a range, the recorded months decide it."""
    for bound in (first, last):
        if bound is not None and not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[012])", bound):
            raise JobError(f"{bound} is not a month. Write it as YYYY-MM, for example 2026-01.")
    spec = read_schedule(Path(schedule).resolve())
    wanted = load_limits(limits)
    root = store_folder(store)
    folder = root / "schedules" / spec.name
    folders = {path.name: path for path in folder.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9]")}
    periods = sorted(p for p in folders if (first or p) <= p <= (last or p))
    if not periods:
        raise JobError(f"Schedule {spec.name} has no recorded month in this range.")
    read = [
        _month(root, folders[period], wanted)
        if period in folders
        else Month(period, problem="not published")
        for period in _span(first or periods[0], last or periods[-1])
    ]
    found = [item for item in read if isinstance(item, _Published)]
    months = tuple(item.month if isinstance(item, _Published) else item for item in read)
    movements = [
        _movement(figure, "month", before, after, figure.absolute, figure.relative)
        for before, after in zip(found, found[1:], strict=False)
        for figure in wanted.figures
        if figure.absolute is not None or figure.relative is not None
    ]
    if len(found) > 1:
        movements += [
            _movement(
                figure, "total", found[0], found[-1], figure.total_absolute, figure.total_relative
            )
            for figure in wanted.figures
            if figure.total_absolute is not None or figure.total_relative is not None
        ]
    changes = {
        after.month.period: _changes(before.manifest, after.manifest)
        for before, after in zip(found, found[1:], strict=False)
    }
    return Drift(spec.name, months, changes, tuple(movements))


def _span(first: str, last: str) -> list[str]:
    """Every calendar month from the first to the last."""
    year, month = map(int, first.split("-"))
    months = []
    while (period := f"{year:04d}-{month:02d}") <= last:
        months.append(period)
        year, month = (year, month + 1) if month < 12 else (year + 1, 1)
    return months
