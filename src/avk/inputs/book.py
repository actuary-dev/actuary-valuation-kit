"""Rules and verdicts of a whole policy book, folded batch by batch.

A CSV book arrives as one frame and a Parquet book in batches. `BookFindings` gives both the
same verdict: every batch is examined, rows count from 1 in the book, counts add up, and only
the first stage with errors is reported (`avk.inputs.validation.Stage`).
"""

import re
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from itertools import repeat

import polars as pl

from avk.inputs.validation import BookRule, Issue, Stage, row_finding
from avk.runtime.errors import (
    AvkError,
    Finding,
    InputError,
    findings_of,
    keep_first_stage,
    merge_findings,
)

# Identifiers per lookup: below SQLite's limit on the variables of one statement.
_LOOKUP = 900


class UniqueIdentifierRule(BookRule):
    """No policy number appears on more than one row. Numbers are compared as written ("0001"
    is not policy 1) and blanks are left to the row rules.

    The first batch stays in memory. From the second on, the numbers live in a private
    temporary database that SQLite deletes when it is closed, so memory does not grow with
    the book."""

    def __init__(self, column: str, template: str) -> None:
        self.column = column
        self.template = template
        self._found: list[Finding] = []
        self._first: pl.Series | None = None
        self._index: sqlite3.Connection | None = None
        self._batches = 0

    def observe(self, frame: pl.DataFrame, first_row: int) -> None:
        values = frame[self.column].cast(pl.String)
        named = (values.str.strip_chars() != "").fill_null(False)
        repeated = named & ~values.is_first_distinct()
        fresh = values.filter(named & ~repeated)
        self._batches += 1
        if self._first is None and self._index is None:
            self._first = fresh
        else:
            if self._index is None:
                assert self._first is not None
                self._index = sqlite3.connect("")
                self._index.execute("PRAGMA journal_mode=OFF")
                self._index.execute("PRAGMA cache_size=-2048")
                self._index.execute(
                    "CREATE TABLE ids (value TEXT PRIMARY KEY, batch INTEGER) WITHOUT ROWID"
                )
                self._insert(self._first, 1)
                self._first = None
            if self._insert(fresh, self._batches) < fresh.len():
                earlier = self._lookup(fresh.to_list(), before=self._batches)
                repeated = repeated | (named & values.is_in(earlier.implode()))
        if repeated.any():
            found = row_finding(
                "error",
                "policy.duplicate_id",
                self.template,
                frame,
                repeated,
                column=self.column,
                accepted="a policy number used once in the book",
                action="Remove the repeated rows, or correct their policy numbers",
                stage=Stage.ROW,
                identifier=self.column,
            )
            self._found = merge_findings([*self._found, found.shifted(first_row - 1)])

    def _insert(self, values: pl.Series, batch: int) -> int:
        assert self._index is not None
        before = self._index.total_changes
        self._index.executemany(
            "INSERT OR IGNORE INTO ids VALUES (?, ?)", zip(values, repeat(batch), strict=False)
        )
        return self._index.total_changes - before

    def _lookup(self, candidates: Sequence[str], *, before: int) -> pl.Series:
        assert self._index is not None
        found: list[str] = []
        for start in range(0, len(candidates), _LOOKUP):
            chunk = candidates[start : start + _LOOKUP]
            marks = ",".join("?" * len(chunk))
            found.extend(
                row[0]
                for row in self._index.execute(
                    f"SELECT value FROM ids WHERE batch < ? AND value IN ({marks})",
                    (before, *chunk),
                )
            )
        return pl.Series(found, dtype=pl.String)

    def contains(self, values: pl.Series) -> pl.Series:
        """True where a value is a policy number observed so far."""
        text = values.cast(pl.String, strict=False)
        if self._index is None:
            known = pl.Series([], dtype=pl.String) if self._first is None else self._first
        else:
            known = self._lookup(text.drop_nulls().unique().to_list(), before=self._batches + 1)
        return text.is_in(known.implode()).fill_null(False)

    def issues(self) -> list[Issue]:
        return list(self._found)

    def close(self) -> None:
        if self._index is not None:
            self._index.close()
            self._index = None


class DayMonthRule(BookRule):
    """Dates such as 05/03/2024 are read day first. The book confirms that convention when one
    of its dates has a day above 12; a book with no such date could have been written month
    first, and this rule then says so. ISO dates and real date columns are unambiguous."""

    _WRITTEN = r"^\s*(\d{1,2})[/-](\d{1,2})[/-]\d{4}"

    def __init__(self, column: str) -> None:
        self.column = column
        self._confirmed = False
        self._found: list[Finding] = []
        self._rows = 0

    def observe(self, frame: pl.DataFrame, first_row: int) -> None:
        self._rows += frame.height
        if self._confirmed or self.column not in frame.columns:
            return
        if frame.schema[self.column] != pl.String:
            return
        parts = frame.select(
            pl.col(self.column).str.extract(self._WRITTEN, 1).cast(pl.Int64).alias("first"),
            pl.col(self.column).str.extract(self._WRITTEN, 2).cast(pl.Int64).alias("second"),
        )
        first, second = parts["first"], parts["second"]
        if (first > 12).any():
            self._confirmed = True
            self._found = []
            return
        either = ((second <= 12) & (first != second)).fill_null(False)
        if either.any():
            found = row_finding(
                "warning",
                "value.ambiguous_date",
                f"column '{self.column}': {{count}} date(s), first at data row {{row}}, could be "
                "read day first or month first. They are read day first, and no date in the "
                "book has a day above 12 to confirm it",
                frame,
                either,
                column=self.column,
                accepted="dates written as YYYY-MM-DD, or day first",
                action="Confirm that the extract writes the day first, or write YYYY-MM-DD",
                stage=Stage.ROW,
            )
            self._found = merge_findings([*self._found, found.shifted(first_row - 1)])

    def issues(self) -> list[Issue]:
        return [replace(item, total=self._rows) for item in self._found]


class BookFindings:
    """The findings of one book, gathered batch by batch, and their verdict."""

    def __init__(self, table: str) -> None:
        self.table = table
        self.rows = 0
        self.failed = False  # a batch was refused: nothing will be projected
        self.refusal: AvkError | None = None  # a failure that is not about a policy row
        self._items: list[Finding] = []

    def add(self, issues: Iterable[Finding], *, first_row: int, stage: int = 0) -> bool:
        """Fold in one batch's findings, none earlier than `stage`; False when it has errors.
        Rows of the policy table are moved to their place in the book."""
        found = [
            replace(
                item.shifted(first_row - 1) if item.table in (None, self.table) else item,
                stage=max(item.stage, stage),
            )
            for item in issues
        ]
        self._items = merge_findings([*self._items, *found])
        passed = not any(item.severity == "error" for item in found)
        self.failed = self.failed or not passed
        return passed

    def refuse(self, error: AvkError, *, first_row: int, stage: int) -> None:
        """A step refused a batch. An `InputError` is about its rows; any other error is kept
        for the end, since a whole-book check would report bad rows first."""
        if isinstance(error, InputError):
            self.add(findings_of(error), first_row=first_row, stage=stage)
        else:
            self.refusal = self.refusal or error
            self.failed = True

    def clean(self, before: int) -> bool:
        """True when no rule of a stage earlier than `before` has failed."""
        return not any(item.severity == "error" and item.stage < before for item in self._items)

    def verdict(
        self, companions: Mapping[str, int] | None = None, last: Iterable[Finding] = ()
    ) -> list[Finding]:
        """What a check of the whole book reports. `companions` gives their row counts; the
        findings `last` compete by stage but are listed after the others."""
        heights = {self.table: self.rows, **(companions or {})}
        return keep_first_stage(
            replace(item, total=heights[item.table or self.table])
            if item.total is not None and (item.table or self.table) in heights
            else item
            for item in (*self._items, *last)
        )


def near_names(missing: Iterable[str], present: Iterable[str]) -> list[str]:
    """Present columns that differ from a missing one only in case, spaces or punctuation."""

    def plain(name: str) -> str:
        return re.sub(r"[^a-z0-9]", "", name.casefold())

    wanted = {plain(name) for name in missing}
    return [name for name in present if plain(name) in wanted]
