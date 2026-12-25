"""The same run again with new policies and a new date, and what differs from the last time.

The new run is made from the last run's own setup, so its settings and changed assumptions stay.
Only the policies and the valuation date are replaced. The engine's check of the new run says what
else differs, such as an assumption file that was edited in between.
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
from avk import api

from .cards import Json, NotFound
from .steps import MOST_ROWS, POLICIES, SWITCHED, _alike, _stamp

MONTHS = [name.lower() for name in calendar.month_name]
READABLE = (".csv", ".parquet")
OTHER = "Open Import policies, choose the file and match its columns. Then ask again."
# Parts of a scope that say nothing new beside the policies and the date, or nothing to a person.
QUIET = {"digest", "schema", "policies", "valuation_date", "files", "outputs", "paths", "build"}


@dataclass
class Source:
    """The new policies: a file for each policy table of the product."""

    name: str  # as the person knows it
    files: dict[str, Path]
    settings_from: str = ""


@dataclass
class Compared:
    before: int
    after: int
    joined: int = 0
    left: int = 0
    changed: int = 0
    stamp: str | None = None  # the one date the new file is stamped with
    notes: list[str] = field(default_factory=list)


def month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def valuation_date(words: str | None, last: str) -> str | None:
    """The date some words mean, as 2026-01-31. A month without a year is the next one."""
    text, before = (words or "").strip().lower(), date.fromisoformat(last[:10])
    if not text:
        return None
    try:
        exact = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text)
        if exact:
            return date(*map(int, exact.groups())).isoformat()
        written = re.search(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b", text)
        if written:  # day first, as the import reads it
            day, month, year = map(int, written.groups())
            return date(year, month, day).isoformat()
        short = "|".join(name[:3] for name in MONTHS[1:])
        named = re.search(
            rf"(?:\b(\d{{1,2}})(?:st|nd|rd|th)? (?:of )?)?\b({short})"
            r"[a-z]*(?: (\d{1,2})(?:st|nd|rd|th)?\b(?!\d))?,?(?: (\d{4}))?",
            text,
        )
        if named is None:
            return None
        month = next(n for n, name in enumerate(MONTHS) if n and name.startswith(named[2]))
        given = named[1] or named[3]
        year = int(named[4]) if named[4] else before.year + (month <= before.month)
        return (date(year, month, int(given)) if given else month_end(year, month)).isoformat()
    except ValueError:
        raise NotFound(f'"{words}" is not a date. Write it as 2026-01-31.') from None


def next_month_end(last: str) -> str:
    later = date.fromisoformat(last[:10]).replace(day=1) + timedelta(days=32)
    return month_end(later.year, later.month).isoformat()


def policy_files(run_file: Path, product: str) -> dict[str, Path]:
    """The policy files a run file reads for a product, by table."""
    return {
        item.name: Path(item.path)
        for item in api.describe_run(run_file).inputs
        if item.category == POLICIES and product in item.products and item.path
    }


def read(path: Path) -> pl.DataFrame:
    if path.suffix.lower() == ".parquet":
        return pl.read_parquet(path)
    return pl.read_csv(path, infer_schema_length=None)


def _heads(path: Path) -> list[str]:
    scan = pl.scan_parquet if path.suffix.lower() == ".parquet" else pl.scan_csv
    try:
        return scan(path).collect_schema().names()
    except (OSError, pl.exceptions.PolarsError):
        return []


def newer(old: Path, finished: str) -> list[Path]:
    """Files like the old policy file, beside it, that were written after the last run ended."""
    try:
        since = datetime.fromisoformat(finished).astimezone(UTC).timestamp()
    except ValueError:
        return []
    wanted = set(_heads(old))
    found = [
        path
        for path in (old.parent.iterdir() if old.parent.is_dir() else ())
        if path.suffix.lower() in READABLE
        and path.is_file()
        and path.stat().st_mtime > since
        and wanted
        and wanted <= set(_heads(path))
    ]
    return sorted(found, key=lambda path: path.stat().st_mtime, reverse=True)


def compared(run_file: Path, table: str, path: Path) -> Compared:
    """The new policies against those the last run read."""
    old, new = api.read_input(run_file, table), read(path)
    lost = [name for name in old.columns if name not in new.columns]
    if lost:
        raise NotFound(
            f"{path.name} is not written like the last policy file: it has no "
            f"{', '.join(lost[:5])}. {OTHER}"
        )
    if new.height > MOST_ROWS:
        raise NotFound(
            f"{path.name} has more than {MOST_ROWS:,} policies, too many to repeat from here. "
            "Link its folder on the Books page and run it from there."
        )
    key = api.identifier_column(old.columns)
    seen = Compared(old.height, new.height)
    stamp = _stamp(new)
    if stamp:
        dates = new[stamp].cast(pl.String).drop_nulls().str.slice(0, 10).unique()
        if dates.len() == 1:
            seen.stamp = str(dates[0])
    if key:
        first, second = _alike(old, new.select(old.columns))
        first, second = (
            frame.with_columns(pl.col(key).cast(pl.String)).drop(filter(None, [_stamp(frame)]))
            for frame in (first, second)
        )
        ids = [set(frame[key].drop_nulls()) for frame in (first, second)]
        seen.joined, seen.left = len(ids[1] - ids[0]), len(ids[0] - ids[1])
        kept = second.filter(pl.col(key).is_in(list(ids[0])))
        same = kept.join(first, on=kept.columns, how="semi", nulls_equal=True).height
        seen.changed = kept.height - same
    return seen


def differences(old: Json, new: Json) -> Iterator[tuple[str, str, str]]:
    """What differs between two scopes besides the policies and their date."""
    for key in sorted((old.keys() & new.keys()) - QUIET):
        first, second = old.get(key), new.get(key)
        if first == second:
            continue
        label = key.replace("_", " ").capitalize()
        if isinstance(first, dict) and isinstance(second, dict):
            for name in sorted(first.keys() | second.keys()):
                own = name.startswith(("policies_", "policy_"))
                if first.get(name) != second.get(name) and not own:
                    plain = name.replace("_", " ").capitalize()
                    if key == "inputs":
                        yield plain, "as the last run read it", "the file has changed since"
                    elif key != "case_inputs":
                        yield f"{label}: {plain}", _short(first.get(name)), _short(second.get(name))
        else:
            yield label, _short(first), _short(second)


def settings_changed(run_file: Path, now: Path, own: Json) -> Iterator[tuple[str, str, str]]:
    """Settings of the book's run file that were edited since a run. `own` are the run's own."""
    before, after = (dict(api.describe_run(path).declared) for path in (run_file, now))
    for name in sorted((before.keys() | after.keys()) - SWITCHED - own.keys()):
        if before.get(name) != after.get(name):
            yield name.replace("_", " "), _short(before.get(name)), _short(after.get(name))


def _short(value: object) -> str:
    if value is None or value == [] or value == {}:
        return "not set"
    text = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    return text if len(text) <= 60 else f"{text[:57]}..."
