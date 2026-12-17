"""Policy errors and warnings, shared by CLI checks and API pre-flight.

Product rules live with their product (`products/<family>/validation.py`).
"""

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date
from typing import ClassVar, Literal

import polars as pl

from avk.inputs.policies import dates, numeric


@dataclass(frozen=True)
class Issue:
    severity: Literal["error", "warning"]
    message: str


class BookRule(ABC):
    """An invariant of the whole book. Each batch is folded into bounded state and the
    verdict is given once every batch has been seen, so it cannot depend on the batch size,
    the row order, the row groups or the source format."""

    @abstractmethod
    def observe(self, frame: pl.DataFrame, first_row: int) -> None:
        """Fold in one batch of raw policy rows; `first_row` is its first data row (from 1)."""

    @abstractmethod
    def issues(self) -> list[Issue]:
        """The verdict over every row observed."""


@dataclass
class SingleValueRule(BookRule):
    """Every policy row holds the same value of `column` (a run values one Currency).

    The state is the first row's value, row and mismatch counts, the first mismatching data
    row and at most `LIMIT` distinct values; messages give counts and rows, never values."""

    table: str
    column: str
    remedy: str
    first: str | None = None
    rows: int = 0
    differing: int = 0
    first_differing: int | None = None
    distinct: set[str | None] = field(default_factory=set)
    LIMIT: ClassVar[int] = 16

    def observe(self, frame: pl.DataFrame, first_row: int) -> None:
        if frame.is_empty():
            return
        values = frame[self.column].cast(pl.String)
        if self.rows == 0:
            self.first = values[0]
            self.distinct.add(self.first)
        self.rows += values.len()
        differ = values.is_not_null() if self.first is None else values.ne_missing(self.first)
        count = int(differ.sum())
        if not count:
            return
        self.differing += count
        if self.first_differing is None:
            self.first_differing = first_row + int(differ.arg_max() or 0)
        if len(self.distinct) < self.LIMIT:
            for value in values.filter(differ).unique(maintain_order=True).head(self.LIMIT):
                if len(self.distinct) >= self.LIMIT:
                    break
                self.distinct.add(value)

    def issues(self) -> list[Issue]:
        if not self.differing:
            return []
        count = len(self.distinct)
        distinct = f"at least {count}" if count >= self.LIMIT else str(count)
        return [
            Issue(
                "error",
                f"{self.table}: a run holds a single {self.column}; {self.differing} of "
                f"{self.rows} row(s) differ from the {self.column} of data row 1, first at "
                f"data row {self.first_differing}; the book holds {distinct} distinct values. "
                f"{self.remedy}",
            )
        ]


def book_issues(rules: Iterable[BookRule]) -> list[Issue]:
    return [issue for rule in rules for issue in rule.issues()]


# While a streamed batch is validated, book rules are folded by the caller instead.
_BATCH: ContextVar[bool] = ContextVar("avk_validation_batch", default=False)


@contextmanager
def batch_scope() -> Iterator[None]:
    """Validate one batch of a streamed book: `validate_at` leaves the book rules to the
    caller, which observes every batch with one set of `book_rules()`."""
    token = _BATCH.set(True)
    try:
        yield
    finally:
        _BATCH.reset(token)


@dataclass(frozen=True)
class MaturityRule:
    """Raw columns and the family's retained inclusive policy-month convention."""

    start_column: str
    term_column: str
    adjust_day: bool = False

    def expired(self, frame: pl.DataFrame, valuation_date: date) -> pl.Expr:
        start = dates(self.start_column, frame.schema[self.start_column])
        duration = (
            (valuation_date.year - start.dt.year()) * 12
            + valuation_date.month
            - start.dt.month()
            + 1
        )
        if self.adjust_day:
            duration = duration - (valuation_date.day < start.dt.day()).cast(pl.Int64)
        return duration > numeric(self.term_column) * 12


class PolicyValidator(ABC):
    """Checks raw policy rows before preparation; never raises for a data problem."""

    @property
    @abstractmethod
    def maturity_rule(self) -> MaturityRule:
        """Every product declares its maturity columns and retained duration convention."""

    @abstractmethod
    def validate(self, frame: pl.DataFrame) -> list[Issue]: ...

    def book_rules(self) -> tuple[BookRule, ...]:
        """Fresh book-wide rules for one run; none unless the product declares them."""
        return ()

    def validate_at(self, frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
        """Row rules, then (for a whole book, not a `batch_scope` batch) the book rules."""
        issues = self.validate(frame)
        if not any(issue.severity == "error" for issue in issues):
            expired = frame.filter(self.maturity_rule.expired(frame, valuation_date))
            if expired.height:
                issues.append(
                    Issue(
                        "error", f"{expired.height} policy row(s) matured before the valuation date"
                    )
                )
        if not _BATCH.get() and not any(issue.severity == "error" for issue in issues):
            rules = self.book_rules()
            for rule in rules:
                rule.observe(frame, 1)
            issues.extend(book_issues(rules))
        return issues

    def validate_companions(
        self,
        policies: pl.DataFrame,
        companions: Mapping[str, pl.DataFrame],
        valuation_date: date,
    ) -> list[Issue]:
        """Check the companion rows of `policies` (a whole book or one streamed batch).

        Rows of other policies are out of scope here; `companion_orphans` reports rows
        whose policy is in no batch, once the whole book has been seen."""
        return []

    def companion_orphans(
        self,
        known: Callable[[pl.Series], pl.Series],
        companions: Mapping[str, pl.DataFrame],
    ) -> list[Issue]:
        """Companion rows naming no policy of the book: `known(numbers)` is True where a
        policy number belongs to the run's book (compared as the prepared Policy_Number)."""
        return []
