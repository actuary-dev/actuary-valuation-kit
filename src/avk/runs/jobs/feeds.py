"""Schedule declarations, bounded file checks and calendar-based feed decisions."""

import hashlib
import io
import json
import os
import re
import shutil
from calendar import monthrange
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import chain
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Literal, Self

import polars as pl
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

from avk.inputs.registry import Location
from avk.inputs.sources import IDENTIFIER_COLUMNS, CsvSource, ResolvedInputs, _header, _trimmed
from avk.runs.jobs.manifest import digest


class Declaration(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, hide_input_in_errors=True)


def month_end(period: str) -> datetime:
    start = datetime.strptime(period, "%Y-%m")
    return start.replace(day=monthrange(start.year, start.month)[1])


def local_time(at: datetime, zone: str) -> datetime:
    """Use Polars' IANA database even on hosts without system zone files."""
    if at.tzinfo is None:
        return at
    instant = pl.Series([at.astimezone(UTC)])
    wall: datetime = instant.dt.convert_time_zone(zone).dt.replace_time_zone(None).item()
    return wall


class Feed(Declaration):
    table: str = Field(alias="Table")
    file: str = Field(alias="File")
    control: str | None = Field(default=None, alias="Control")
    due: timedelta = Field(alias="Due")
    cutoff: timedelta = Field(alias="Cutoff")

    @field_validator("file", "control")
    @classmethod
    def pattern(cls, value: str | None) -> str | None:
        if value is not None and (
            "{period}" not in value or re.search("[{}]", value.replace("{period}", ""))
        ):
            raise ValueError("Expected a {period} pattern")
        return value

    @field_validator("due", "cutoff", mode="before")
    @classmethod
    def duration(cls, value: object) -> timedelta:
        if type(value) is int and 0 <= value <= 999999999:
            return timedelta(days=value)
        if isinstance(value, str) and re.fullmatch(r"P(?:\d+W|\d*D?(?:T[\d.HMS]+)?)", value):
            return TypeAdapter(timedelta).validate_python(value)
        raise ValueError("Expected days or an ISO duration")

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.cutoff < self.due:
            raise ValueError("Cutoff precedes Due")
        return self


Month = Annotated[str, Field(pattern=r"^[0-9]{4}-(0[1-9]|1[012])$")]
Label = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]+$")]


class Periods(Declaration):
    first: Month = Field(alias="First")
    last: Month | None = Field(default=None, alias="Last")

    @model_validator(mode="after")
    def ordered(self) -> Self:
        month_end(self.first)
        if self.last and self.first > self.last:
            raise ValueError("Last precedes First")
        return self


class Schedule(Declaration):
    schema_id: Literal["avk.schedule/1"] = Field(alias="schema")
    name: str = Field(alias="Name", pattern="^[a-z0-9-]+$")
    run_file: str = Field(alias="Run_File", min_length=1)
    feeds: dict[Label, Feed] = Field(alias="Feeds", min_length=1)
    periods: Periods = Field(alias="Periods")
    zone: str = Field(default="UTC", alias="Time_Zone")
    read_only: bool = Field(default=False, alias="Require_Read_Only")

    @field_validator("zone")
    @classmethod
    def known(cls, value: str) -> str:
        try:
            local_time(datetime(2000, 1, 1, tzinfo=UTC), value)
        except Exception:
            raise ValueError("Unknown Time_Zone") from None
        return value


@dataclass(frozen=True)
class Facts:
    name: str
    period: str
    sha256: str | None
    partial: bool = False


@dataclass(frozen=True)
class History:
    current: str | None = None
    other: tuple[str, ...] = ()
    arrived_late: bool | None = None


@dataclass(frozen=True)
class FeedStatus:
    name: str
    period: str
    state: str
    message: str
    sha256: str | None
    arrived_late: bool | None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


_MESSAGES = {
    "waiting": "has not arrived and is not yet due",
    "late": "is overdue",
    "missing": "is missing at or after cutoff",
    "partial": "is incomplete or could not be verified",
    "duplicate": "matches a delivery frozen for another month",
    "restated": "differs from the frozen delivery",
    "ready": "is ready",
}


def assess(declaration: Feed, facts: Facts, history: History, at: datetime) -> FeedStatus:
    """Compare local wall time to deadlines measured from the close of the month."""
    elapsed = at.replace(tzinfo=None) - month_end(facts.period) - timedelta(days=1)
    late = history.arrived_late
    if facts.sha256 is None and not facts.partial:
        state = (
            "waiting"
            if elapsed < declaration.due
            else "late"
            if elapsed < declaration.cutoff
            else "missing"
        )
    else:
        if late is None:
            late = elapsed >= declaration.due
        if facts.partial:
            state = "partial"
        elif facts.sha256 in history.other:
            state = "duplicate"
        elif history.current and facts.sha256 != history.current:
            state = "restated"
        else:
            state = "ready"
    return FeedStatus(
        facts.name,
        facts.period,
        state,
        f"{facts.name} for {facts.period} {_MESSAGES[state]}.",
        facts.sha256,
        late,
    )


def _matches(control: Path, sha: str, size: int, frames: Iterator[pl.DataFrame]) -> bool:
    checks = json.loads(control.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    if (
        not isinstance(checks, dict)
        or not checks
        or checks.keys() - {"rows", "bytes", "sha256", "totals"}
    ):
        return False
    if any(type(checks[k]) is not int for k in ("rows", "bytes") if k in checks):
        return False
    if checks.get("bytes", size) != size or checks.get("sha256", sha) != sha:
        return False
    if "rows" not in checks and "totals" not in checks:
        return True
    expected = checks.get("totals", {})
    if not isinstance(expected, dict) or ("totals" in checks and not expected):
        return False
    if any(type(v) not in (int, Decimal) for v in expected.values()):
        return False
    sums = {key: Fraction() for key in expected}
    count = 0

    for frame in frames:
        count += frame.height
        if sums:
            for row in frame.select(list(sums)).iter_rows(named=True):
                for key in sums:
                    sums[key] += Fraction(Decimal(str(row[key])))
    return count == checks.get("rows", count) and sums == expected


def _controlled(path: Path, control: Path) -> tuple[str, bool]:
    """Hash the same snapshot the valuation readers parse."""
    if path.suffix.lower() != ".parquet":
        content = path.read_bytes()
        sha = hashlib.sha256(content).hexdigest()
        _trimmed("feed", path, _header(content))
        frame = CsvSource.read(io.BytesIO(content), IDENTIFIER_COLUMNS)
        frame = frame.rename(_trimmed("feed", path, frame.columns))
        return sha, _matches(control, sha, len(content), iter([frame]))

    # Keep large books bounded and isolate the reader from delivery replacements.
    with TemporaryDirectory() as folder:
        snapshot = Path(folder) / "feed.parquet"
        shutil.copyfile(path, snapshot)
        location = Location.model_validate({"Source": "parquet", "Path": str(snapshot)})
        inputs = ResolvedInputs({"feed": location})
        batches = inputs.policy_batches("feed", 8192)
        try:
            first = next(batches)  # Validate names even for byte and digest controls.
            sha = inputs.fingerprints["feed"]
            return sha, _matches(control, sha, snapshot.stat().st_size, chain([first], batches))
        finally:
            if hasattr(batches, "close"):
                batches.close()


def observe(name: str, period: str, path: Path, control: Path | None) -> Facts:
    """Bracket the digest and optional controls with two file observations."""
    sha = None
    try:
        first = path.stat()
    except FileNotFoundError:
        return Facts(name, period, None)
    except OSError:
        return Facts(name, period, None, True)
    try:
        sha, valid = (digest(path), True) if control is None else _controlled(path, control)
        last = path.stat()
        stable = (first.st_size, first.st_mtime_ns) == (last.st_size, last.st_mtime_ns)
        return Facts(name, period, sha, not (valid and stable))
    except Exception:
        return Facts(name, period, sha, True)


def can_write(path: Path) -> bool | None:
    """Probe an existing delivery without creating or truncating it."""
    try:
        os.close(os.open(path, os.O_WRONLY))
    except PermissionError:
        return False
    except OSError:
        return None
    return True
