"""Policy errors and warnings, shared by CLI checks and API pre-flight.

Product rules live with their product (`products/<family>/validation.py`).
"""

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import IntEnum
from typing import ClassVar

import polars as pl

from avk.inputs.policies import dates, numeric
from avk.model.data import Table
from avk.runtime.errors import SAMPLE_LIMIT, Finding, Occurrence, Severity

# A rule's result. `Issue("error", message)` remains valid; rules supply the other fields.
Issue = Finding


class Stage(IntEnum):
    """When a rule runs. A rule of a later stage assumes that every earlier stage passed on the
    whole book, so a streamed book reports only the first stage that has errors."""

    STRUCTURE = 0  # the table has rows and every required column
    BLANK = 1  # no required value is missing
    FORMAT = 2  # numbers and dates can be read
    ROW = 3  # each value lies in its accepted domain
    CROSS = 4  # fields of one row agree
    DATED = 5  # rows agree with the valuation date
    AFTER_DATES = 6  # row rules that wait until the dates agree
    # Invariants of the whole book see only the batches that passed, so every row rule comes
    # earlier: at the same stage the verdict would depend on the batch size.
    BOOK = 7
    COMPANION = 8  # companion columns and policy references exist
    COMPANION_BLANK = 9  # no required companion value is missing
    COMPANION_FORMAT = 10  # companion numbers and dates can be read
    COMPANION_DOMAIN = 11  # companion rows agree with their policies
    BASIS = 12  # rows agree with the run's assumption tables
    HORIZON = 13  # the projection reaches the end of every policy


def row_finding(
    severity: Severity,
    code: str,
    template: str,
    frame: pl.DataFrame,
    mask: pl.Series,
    *,
    table: str | None = None,
    column: str | None = None,
    accepted: str | None = None,
    action: str | None = None,
    stage: int = Stage.ROW,
    identifier: str = "Policy Number",
    product: str | None = None,
    needed: int | None = None,
) -> Finding:
    """The finding of one rule over raw policy rows: `mask` is True where a row fails it. Rows
    count from 1 within `frame`; the run gate shifts them to the row of the source."""
    places = mask.fill_null(False).arg_true()
    shown = places.head(SAMPLE_LIMIT).to_list()

    def text(name: str | None) -> list[str | None]:
        if name is None or name not in frame.columns:
            return [None] * len(shown)
        cells = frame[name].gather(shown)
        written = cells.cast(pl.String, strict=False)
        if cells.dtype.is_float():
            # A CSV table reads -1 as a number, whose text would be -1.0.
            written = written.str.strip_suffix(".0")
        return ["" if value is None else value for value in written]

    return Finding(
        severity,
        code=code,
        template=template,
        table=table,
        column=column,
        accepted=accepted,
        action=action,
        count=places.len(),
        total=frame.height,
        sample=tuple(
            Occurrence(row + 1, policy, value)
            for row, policy, value in zip(shown, text(identifier), text(column), strict=True)
        ),
        product=product,
        stage=stage,
        needed=needed,
    )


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
                code="book.mixed_value",
                template=f"{self.table}: a run holds a single {self.column}; {{count}} of "
                f"{{total}} row(s) differ from the {self.column} of data row 1, first at "
                f"data row {{row}}; the book holds {distinct} distinct values. "
                f"{self.remedy}",
                table=self.table,
                column=self.column,
                accepted=f"one {self.column} for the whole book",
                action=self.remedy,
                count=self.differing,
                total=self.rows,
                sample=(Occurrence(self.first_differing),),
                stage=Stage.BOOK,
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


def day_to_come(start: pl.Expr, valuation_date: date) -> pl.Expr:
    """1 when the day of the start date is still to come in the valuation month. The last day of
    a month stands for the days that the month does not have."""
    if (valuation_date + timedelta(days=1)).day == 1:
        return pl.lit(0, dtype=pl.Int64)
    return (valuation_date.day < start.dt.day()).cast(pl.Int64)


@dataclass(frozen=True)
class MaturityRule:
    """Raw columns and the family's retained inclusive policy-month convention."""

    start_column: str
    term_column: str
    adjust_day: bool = False
    month_end: bool = False  # the last day of a month stands for the days it does not have

    def expired(self, frame: pl.DataFrame, valuation_date: date) -> pl.Expr:
        start = dates(self.start_column, frame.schema[self.start_column])
        duration = (
            (valuation_date.year - start.dt.year()) * 12
            + valuation_date.month
            - start.dt.month()
            + 1
        )
        if self.adjust_day:
            early = (valuation_date.day < start.dt.day()).cast(pl.Int64)
            duration = duration - (day_to_come(start, valuation_date) if self.month_end else early)
        return duration > numeric(self.term_column) * 12


class PolicyValidator(ABC):
    """Checks raw policy rows before preparation; never raises for a data problem."""

    # The raw column naming each policy; its text is the policy number of the run.
    identifier: ClassVar[str] = "Policy Number"
    # Text date columns read day first, which the run gate checks over the whole book.
    day_first_dates: ClassVar[tuple[str, ...]] = ("Policy Start Date",)

    @property
    @abstractmethod
    def maturity_rule(self) -> MaturityRule:
        """Every product declares its maturity columns and retained duration convention."""

    @abstractmethod
    def validate(self, frame: pl.DataFrame) -> list[Issue]: ...

    def final_steps(self, points: pl.DataFrame, tables: Mapping[str, Table]) -> pl.Series | None:
        """Last possible step per prepared row, when the product declares one."""
        return None

    def duplicate_template(self) -> str | None:
        """The message for a repeated policy number, which the run gate finds over the whole
        book; None leaves a book read as one frame to `validate`."""
        return None

    def book_rules(self) -> tuple[BookRule, ...]:
        """Fresh book-wide rules for one run; none unless the product declares them."""
        return ()

    maturity_stage: ClassVar[Stage] = Stage.DATED

    def validate_at(self, frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
        """Row rules, then (for a whole book, not a `batch_scope` batch) the book rules."""
        issues = self.validate(frame)
        if not any(issue.severity == "error" for issue in issues):
            maturity = self.maturity_rule
            expired = frame.select(maturity.expired(frame, valuation_date)).to_series()
            if expired.any():
                issues.append(
                    row_finding(
                        "error",
                        "policy.matured",
                        "{count} policy row(s) matured before the valuation date",
                        frame,
                        expired,
                        column=maturity.term_column,
                        accepted=f"a maturity date on or after {valuation_date.isoformat()}",
                        action="Remove matured policies from the extract, or correct the start "
                        "date, the term or the valuation date",
                        stage=self.maturity_stage,
                        identifier=self.identifier,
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
