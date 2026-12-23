"""The IFRS 17 section: does the published measurement and roll-forward hang together?

Everything here is read from the tables the run published, so a reviewer who only has the
pack can work it out again. It checks arithmetic. It says nothing about accounting policy.
"""

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import astuple, dataclass, field, fields
from typing import Any

import polars as pl

from avk.outputs.names import column_name
from avk.review.controls import FAILS, TIES, compared
from avk.review.findings import BLOCKER, REVIEW, Finding
from avk.review.finished import Table

SECTION = "avk.review-ifrs17/1"
NOT_PUBLISHED = "not published"
CONTINUING, NEW, GONE, PASSED = "continuing", "new", "gone", "began and ended"
_CURRENT = ("bel_current", "ra_current", "ri_bel_current", "ri_ra_current")
BALANCES = ("csm", "loss_component", "ri_csm", "loss_recovery_component")
MOVES = ("new_business", "interest", "experience", "assumptions", "release")
STEPS = ("opening", *MOVES, "closing")
AMOUNTS = ("bel", "ra", "ri_bel", "ri_ra")
OUT_OF_SCOPE = (
    "the accounting policy choices, including grouping, coverage units and other comprehensive "
    "income",
    "how the discount rates and the risk adjustment were set",
    "the transition approach and where the opening balances come from",
    "the premium allocation approach, and whether the general model or the variable fee approach "
    "is the right one for a contract",
    "insurance revenue, service expenses, presentation and disclosure",
    "investment components and currency translation",
)
LABELS = {
    "csm": "Contractual service margin",
    "loss_component": "Loss component",
    "ri_csm": "Reinsurance held: margin",
    "loss_recovery_component": "Reinsurance held: loss recovery",
    "bel": "Best estimate",
    "ra": "Risk adjustment",
    "ri_bel": "Reinsurance held: best estimate",
    "ri_ra": "Reinsurance held: risk adjustment",
}
ALL = "all"
_KEYS = ("portfolio", "cohort", "profitability")
_ZERO = 1e-5  # the money tolerance near zero: a balance below it is no balance
_RECOGNISED = {
    "csm": "csm_at_recognition",
    "loss_component": "loss_component",
    "ri_csm": "ri_csm_at_recognition",
    "loss_recovery_component": "loss_recovery_component",
}
# Margins are released with coverage, losses and their recovery with the outflows released.
_COVERAGE = ("provided_coverage_units", "future_coverage_units", "release_fraction")
_OUTFLOWS = ("released_outflows", "future_outflows", "loss_release_fraction")
_RELEASE = {
    "csm": _COVERAGE,
    "loss_component": _OUTFLOWS,
    "ri_csm": _COVERAGE,
    "loss_recovery_component": _OUTFLOWS,
}
_ROLLED = (
    *(f"{balance}_{step}" for balance in BALANCES for step in STEPS),
    *(f"{amount}_current" for amount in AMOUNTS),
    *_COVERAGE,
    *_OUTFLOWS,
)
_RATES = tuple(f"{amount}_{rate}" for amount in AMOUNTS for rate in ("current", "locked"))
_RECOGNITION = ("recognition_bel", "recognition_ra", "recognition_fcf", *_RECOGNISED.values())

type Group = tuple[str, str, str]


@dataclass(frozen=True)
class Line:
    """One figure, what it was held against, and the file and column each comes from."""

    product: str
    portfolio: str
    cohort: str
    profitability: str
    part: str
    measure: str
    value: float | None
    against: float | None
    difference: float | None
    tolerance: float | None
    result: str
    source: str
    against_source: str

    @property
    def group(self) -> str:
        return " ".join((self.portfolio, self.cohort, self.profitability))


@dataclass(frozen=True)
class Section:
    lines: tuple[Line, ...]
    findings: tuple[Finding, ...]

    def rows(self) -> list[tuple[Any, ...]]:
        return [astuple(line) for line in self.lines]


HEADER = tuple(item.name for item in fields(Line))


@dataclass(frozen=True)
class _Row:
    """One group of one published table."""

    table: str
    group: Group
    cells: Mapping[str, float | None]

    def __getitem__(self, column: str) -> float | None:
        return self.cells.get(column)

    def source(self, *columns: str) -> str:
        return " + ".join(f"{self.table}:{column_name(column)}" for column in columns)


@dataclass(frozen=True)
class _Published:
    """The groups of one product in one table, in the order the run wrote them."""

    name: str
    columns: frozenset[str]
    rows: tuple[_Row, ...]
    by_group: Mapping[Group, _Row] = field(default_factory=dict)

    @property
    def repeated(self) -> list[Group]:
        return [group for group, count in Counter(r.group for r in self.rows).items() if count > 1]


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _read(table: Table) -> dict[str, _Published]:
    """The table by product; a table of one product has no product column."""
    wanted = {*_ROLLED, *_RATES, *_RECOGNITION, "policies", "pv_claims", "pv_recoveries"}
    written = {name.lower(): name for name in table.columns if name.lower() in wanted}
    named = "Product" in table.columns
    keys = [name for name in _KEYS if name in table.columns]
    frame = (
        table.scan().select([*(["Product"] if named else []), *keys, *written.values()]).collect()
    )
    found: dict[str, list[_Row]] = {}
    for item in frame.with_columns(pl.col(keys).cast(pl.String)).iter_rows(named=True):
        group = tuple(str(item.get(key) or "") for key in _KEYS)
        cells = {name: _finite(item[column]) for name, column in written.items()}
        product = str(item["Product"]) if named else str(table.product)
        found.setdefault(product, []).append(
            _Row(table.name, (group[0], group[1], group[2]), cells)
        )
    if not found and not named:
        found[str(table.product)] = []
    return {
        product: _Published(
            table.name,
            frozenset(written),
            tuple(rows),
            {row.group: row for row in reversed(rows)},
        )
        for product, rows in found.items()
    }


def _sum(values: Iterable[float | None]) -> float | None:
    """The sum, or nothing when any part has no value."""
    known = list(values)
    present = [value for value in known if value is not None]
    return math.fsum(present) if len(present) == len(known) else None


def _limit(row: _Row | None, loss: float | None) -> float | None:
    """The part of a loss that reinsurance is expected to pay (IFRS 17 paragraph B119F)."""
    if row is None or loss is None:
        return None
    claims, recoveries = row["pv_claims"], row["pv_recoveries"]
    if claims is None or recoveries is None:
        return None
    return loss * min(max(recoveries / claims, 0.0), 1.0) if claims > 0 else 0.0


def _share(part: float | None, rest: float | None) -> float | None:
    if part is None or rest is None:
        return None
    return part / (part + rest) if part + rest > 0 else 0.0


class _Product:
    """The lines and findings of one product."""

    def __init__(
        self,
        code: str,
        closing: _Published | None,
        opening: _Published | None,
        prior: _Published | None,
        moved: _Published | None,
        earlier: _Published | None,
    ) -> None:
        self.code = code
        self.closing, self.opening, self.prior = closing, opening, prior
        self.moved, self.earlier = moved, earlier
        self.lines: list[Line] = []
        self.findings: list[Finding] = []

    # Writing lines ------------------------------------------------------------------------

    def _line(
        self,
        group: Group,
        part: str,
        measure: str,
        value: float | None,
        source: str,
        against: float | None = None,
        against_source: str = "",
        result: str = "",
        difference: float | None = None,
        tolerance: float | None = None,
    ) -> Line:
        line = Line(
            self.code, *group, part, measure, value, against, difference, tolerance, result,
            source, against_source,
        )  # fmt: skip
        self.lines.append(line)
        return line

    def _check(
        self,
        group: Group,
        part: str,
        measure: str,
        value: float | None,
        source: str,
        against: float | None,
        against_source: str,
        *,
        money: bool = True,
        most: bool = False,
    ) -> Line:
        """A figure that must equal another, or with `most` be between zero and it."""
        held = compared(measure, against, value, exact=False, note="")
        difference, tolerance, result = held.difference, held.tolerance, held.status
        if difference is not None and tolerance is not None:
            tolerance -= 0.0 if money else _ZERO  # a share is not money: no floor near zero
            above = difference if most else abs(difference)
            below = -(value or 0.0) if most else 0.0
            result = TIES if max(above, below) <= tolerance else FAILS
        return self._line(
            group, part, measure, value, source, against, against_source, result, difference,
            tolerance,
        )  # fmt: skip

    def _found(self, rule: str, severity: str, message: str, remedy: str) -> None:
        self.findings.append(
            Finding(rule, severity, f"{self.code}: {message}", remedy, f"{self.code} {rule}")
        )

    def _broken(self, rule: str, lines: Iterable[Line], what: str, remedy: str) -> None:
        """One finding for every group that breaks the same rule, the largest break first."""
        failing = sorted(
            (line for line in lines if line.result == FAILS and line.difference is not None),
            key=lambda line: -abs(line.difference or 0.0),
        )
        if not failing:
            return
        groups = list(dict.fromkeys(line.group for line in failing))
        worst = failing[0]
        self._found(
            rule,
            BLOCKER,
            f"{what} in {_named(groups)}. Largest difference: {worst.difference:,.8g}, "
            f"{worst.measure} of {worst.group}.",
            remedy,
        )

    # The parts ----------------------------------------------------------------------------

    def build(self) -> None:
        self._gaps()
        self._repeated()
        if self.moved is not None:
            self._groups(self.moved)
            self._roll(self.moved)
        self._rates()
        self._recognition()
        if self.moved is not None:
            self._release(self.moved)
            self._loss(self.moved)
            self._group_table(self.moved)

    def _gaps(self) -> None:
        """Columns and cells that are not there. They are never read as zero."""
        for table, wanted in (
            (self.moved, _ROLLED),
            (self.closing, (*_RATES, *_RECOGNITION, "pv_claims", "pv_recoveries")),
            (self.prior, _RECOGNITION),
        ):
            if table is None:
                continue
            absent = [name for name in wanted if name not in table.columns]
            if absent:
                self._found(
                    "IFRS 17 column not published",
                    REVIEW,
                    f"{table.name} does not hold {', '.join(absent)}. What needs them is not "
                    "checked, and nothing was derived in their place.",
                    "Check these amounts another way.",
                )
            empty = {
                name: [row.group for row in table.rows if row[name] is None]
                for name in wanted
                if name in table.columns
            }
            bad = {name: groups for name, groups in empty.items() if groups}
            if bad:
                groups = dict.fromkeys(group for found in bad.values() for group in found)
                self._found(
                    "IFRS 17 value missing",
                    BLOCKER,
                    f"{table.name} has no number for {', '.join(bad)} in "
                    f"{_named([' '.join(group) for group in groups])}.",
                    "Find out why the run could not calculate it, and value again.",
                )

    def _repeated(self) -> None:
        for table in (self.moved, self.closing, self.opening, self.prior):
            if table is not None and table.repeated:
                self._found(
                    "IFRS 17 repeated group",
                    BLOCKER,
                    f"{table.name} holds more than one row for "
                    f"{_named([' '.join(group) for group in table.repeated])}.",
                    "A group is one row. Find out which row is right.",
                )

    def _groups(self, moved: _Published) -> None:
        """Every group at the start against the end of the period."""
        closing, opening = self.closing, self.opening
        if closing is None or opening is None:
            return
        gone, kept, started = [], [], []
        passed = self._passed(moved)
        for group in dict.fromkeys(
            row.group for table in (opening, closing, moved) for row in table.rows
        ):
            before, after = opening.by_group.get(group), closing.by_group.get(group)
            state = CONTINUING if before and after else GONE if before else NEW
            if group in passed:
                state = PASSED
            self._line(
                group,
                "groups",
                "group",
                after["policies"] if after else 0.0,
                f"{closing.name}:policies",
                before["policies"] if before else 0.0,
                f"{opening.name}:policies",
                state,
            )
            row = moved.by_group.get(group)
            if row is None or (before is None and after is None):
                continue
            opened = [row[f"{balance}_opening"] or 0.0 for balance in BALANCES]
            closed = [row[f"{balance}_closing"] or 0.0 for balance in BALANCES]
            if state == NEW and any(abs(value) > _ZERO for value in opened):
                started.append(row)
            elif state == GONE and any(abs(value) > _ZERO for value in closed):
                kept.append(row)
            elif state == GONE and any(abs(value) > _ZERO for value in opened):
                gone.append(row)
        self._unmatched(moved, opening, closing)
        remedy = "Trace the policies of the group from the opening file to the closing file."
        if kept:
            self._found(
                "IFRS 17 group gone",
                BLOCKER,
                f"{_named(_names(kept))} has no contracts left but still has a closing balance.",
                remedy,
            )
        if gone:
            self._found(
                "IFRS 17 group gone",
                REVIEW,
                f"{_named(_names(gone))} had an opening balance and has no contracts left. "
                "Its whole balance was released.",
                remedy,
            )
        if started:
            self._found(
                "IFRS 17 new group",
                BLOCKER,
                f"{_named(_names(started))} has an opening balance but no contracts at the start.",
                "Correct the opening balances, or the group of the contracts.",
            )

    def _passed(self, moved: _Published) -> set[tuple[str, str, str]]:
        """Groups that began and ended within the period: recognised, and in no balance."""
        assert self.opening is not None and self.closing is not None
        dates = {*self.opening.by_group, *self.closing.by_group}
        recognised = set() if self.prior is None else set(self.prior.by_group) - dates
        ends = [f"{balance}_{step}" for balance in BALANCES for step in ("opening", "closing")]
        ends += [*_CURRENT, "future_coverage_units", "future_outflows"]  # nothing is left to serve
        return {
            group
            for group in recognised & set(moved.by_group)
            if all(abs(moved.by_group[group][name] or 0.0) <= _ZERO for name in ends)
        }

    def _unmatched(self, moved: _Published, opening: _Published, closing: _Published) -> None:
        measured = {*opening.by_group, *closing.by_group}
        for groups, text in (
            (measured - set(moved.by_group), f"measured but not in {moved.name}"),
            (
                set(moved.by_group) - measured - self._passed(moved),
                f"in {moved.name} but in no group table",
            ),
        ):
            if groups:
                self._found(
                    "IFRS 17 group missing",
                    BLOCKER,
                    f"{_named(sorted(' '.join(group) for group in groups))} is {text}.",
                    "Find out why the tables do not hold the same groups.",
                )

    def _roll(self, moved: _Published) -> None:
        """Opening and every movement against the closing, by group and in total."""
        part, checks = "roll-forward", []
        for balance in BALANCES:
            names = [f"{balance}_{step}" for step in STEPS]
            if not moved.columns.issuperset(names):
                continue
            whole = (ALL, ALL, ALL)
            sums = {name: _sum(row[name] for row in moved.rows) for name in names}
            total = _Row(moved.name, whole, sums)
            for row in (*moved.rows, total):
                for step in STEPS[:-1]:
                    name = f"{balance}_{step}"
                    self._line(row.group, part, f"{balance} {step}", row[name], row.source(name))
                checks.append(
                    self._check(
                        row.group,
                        part,
                        f"{balance} closing",
                        row[names[-1]],
                        row.source(names[-1]),
                        _sum(row[name] for name in names[:-1]),
                        row.source(*names[:-1]),
                    )
                )
        self._broken(
            "IFRS 17 roll-forward",
            [line for line in checks if line.portfolio != ALL and line.result == FAILS] or checks,
            "Opening and movements do not give the closing balance",
            "Find the movement that is missing or wrong. The pack does not correct it.",
        )
        self._earlier(moved)

    def _earlier(self, moved: _Published) -> None:
        """The opening balances against the roll-forward that ended where this one starts."""
        if self.earlier is None:
            return
        checks = []
        for row in moved.rows:
            before = self.earlier.by_group.get(row.group)
            for balance in BALANCES:
                name = f"{balance}_closing"
                checks.append(
                    self._check(
                        row.group,
                        "roll-forward",
                        f"{balance} opening against the earlier closing",
                        row[f"{balance}_opening"],
                        row.source(f"{balance}_opening"),
                        before[name] if before else 0.0,
                        f"{self.earlier.name}:{name}",
                    )
                )
        self._broken(
            "IFRS 17 opening balance",
            checks,
            "The opening balance is not the closing balance of the earlier roll-forward",
            "Use the closing balances of the earlier period, or explain the restatement.",
        )

    def _rates(self) -> None:
        """Every estimate at current and at locked-in rates."""
        table = self.closing
        if table is None:
            return
        for amount in AMOUNTS:
            now, locked = f"{amount}_current", f"{amount}_locked"
            for row in (
                *table.rows,
                _Row(
                    table.name,
                    (ALL, ALL, ALL),
                    {
                        n: _sum(r[n] for r in table.rows)
                        for n in (now, locked)
                        if n in table.columns
                    },
                ),
            ):
                a, b = row[now], row[locked]
                self._line(
                    row.group,
                    "rates",
                    f"{amount} current less locked",
                    a,
                    row.source(now),
                    b,
                    row.source(locked),
                    NOT_PUBLISHED if not table.columns.issuperset((now, locked)) else "",
                    None if a is None or b is None else a - b,
                )

    def _recognition(self) -> None:
        """Where the balances start: at recognition, a group has a margin or a loss."""
        table = self.prior if self.moved is not None else self.closing
        if table is None or not table.columns.issuperset(_RECOGNITION):
            return
        part, checks, both = "recognition", [], []
        for row in table.rows:
            margin, loss = row["csm_at_recognition"], row["loss_component"]
            fulfilment = row["recognition_fcf"]
            checks.append(
                self._check(
                    row.group,
                    part,
                    "fulfilment cashflows at recognition",
                    fulfilment,
                    row.source("recognition_fcf"),
                    _sum((row["recognition_bel"], row["recognition_ra"])),
                    row.source("recognition_bel", "recognition_ra"),
                )
            )
            checks.append(
                self._check(
                    row.group,
                    part,
                    "margin less loss at recognition",
                    None if margin is None or loss is None else margin - loss,
                    row.source("csm_at_recognition", "loss_component"),
                    None if fulfilment is None else -fulfilment,
                    row.source("recognition_fcf"),
                )
            )
            if margin is not None and loss is not None and min(margin, loss) > _ZERO:
                both.append(row)
        self._broken(
            "IFRS 17 recognition",
            checks,
            "The margin or loss at recognition does not follow from the fulfilment cashflows",
            "Check the group at recognition.",
        )
        self._together(both, "at recognition")

    def _together(self, rows: Sequence[_Row], when: str) -> None:
        if rows:
            self._found(
                "IFRS 17 margin and loss together",
                BLOCKER,
                f"{_named(_names(rows))} holds a contractual service margin and a loss component "
                f"{when}.",
                "A group is either profitable or onerous. Check how the change was allocated.",
            )

    def _release(self, moved: _Published) -> None:
        """Every release worked out again from the units or outflows published beside it."""
        part, checks = "release", []
        for row in moved.rows:
            for provided, future, fraction in (_COVERAGE, _OUTFLOWS):
                if not moved.columns.issuperset((provided, future, fraction)):
                    continue
                self._line(row.group, part, provided, row[provided], row.source(provided))
                self._line(row.group, part, future, row[future], row.source(future))
                checks.append(
                    self._check(
                        row.group,
                        part,
                        fraction,
                        row[fraction],
                        row.source(fraction),
                        _share(row[provided], row[future]),
                        f"{row.source(provided)} / ({row.source(provided, future)})",
                        money=False,
                    )
                )
            for balance, (_, _, fraction) in _RELEASE.items():
                before = [f"{balance}_{step}" for step in STEPS[:-2]]
                name = f"{balance}_release"
                if not moved.columns.issuperset((*before, name, fraction)):
                    continue
                held, share = _sum(row[column] for column in before), row[fraction]
                checks.append(
                    self._check(
                        row.group,
                        part,
                        f"{balance} release recalculated",
                        row[name],
                        row.source(name),
                        None if held is None or share is None else -held * share + 0.0,
                        f"minus ({row.source(*before)}) x {row.source(fraction)}",
                    )
                )
        self._broken(
            "IFRS 17 release",
            checks,
            "The release does not follow from the published coverage units or outflows",
            "Check the coverage units, the outflows and the balance before release.",
        )

    def _loss(self, moved: _Published) -> None:
        """A margin or a loss, never both; and a recovery within its share of the loss."""
        both = [
            row
            for row in moved.rows
            if min(row["csm_closing"] or 0.0, row["loss_component_closing"] or 0.0) > _ZERO
        ]
        self._together(both, "at the end of the period")
        if self.closing is None or not self.closing.columns.issuperset(
            ("pv_claims", "pv_recoveries")
        ):
            return
        names = ("loss_component_closing", "loss_recovery_component_closing")
        if not moved.columns.issuperset(names):
            return
        table = self.closing
        self._broken(
            "IFRS 17 loss recovery",
            [
                self._check(
                    row.group,
                    "loss",
                    "loss recovery against its share of the loss",
                    row[names[1]],
                    row.source(names[1]),
                    _limit(table.by_group.get(row.group), row[names[0]]),
                    f"{row.source(names[0])} x {table.name}:PV_RECOVERIES / {table.name}:PV_CLAIMS",
                    most=True,
                )
                for row in moved.rows
                if row.group in table.by_group
            ],
            "The loss-recovery component is negative, or more than the share of the loss that "
            "reinsurance is expected to pay",
            "Check the recoveries and the loss component of the group (IFRS 17 B119F).",
        )

    def _group_table(self, moved: _Published) -> None:
        """New business and current estimates against the group tables they come from."""
        pairs = [
            (self.closing, f"{amount}_current", f"{amount}_current", f"{amount} current")
            for amount in AMOUNTS
        ] + [
            (self.prior, f"{balance}_new_business", column, f"{balance} new_business")
            for balance, column in _RECOGNISED.items()
        ]
        checks = [
            self._check(
                row.group,
                "group table",
                f"{measure} against the group table",
                row[name],
                row.source(name),
                table.by_group[row.group][column],
                f"{table.name}:{column}",
            )
            for table, name, column, measure in pairs
            if table is not None and name in moved.columns and column in table.columns
            for row in moved.rows
            if row.group in table.by_group
        ]
        self._broken(
            "IFRS 17 group table",
            checks,
            "The roll-forward does not agree with the group table",
            "Both tables come from one run. Find out which one was changed or replaced.",
        )


def _names(rows: Iterable[_Row]) -> list[str]:
    return [" ".join(row.group) for row in rows]


def _named(groups: Sequence[str], shown: int = 5) -> str:
    rest = f" and {len(groups) - shown} more" if len(groups) > shown else ""
    return f"{len(groups)} group(s): {', '.join(groups[:shown])}{rest}"


def ifrs17_section(tables: Iterable[Table]) -> Section | None:
    """The section for the base case of a run, or nothing when it published no IFRS 17 table."""
    published: dict[str, dict[str, _Published]] = {}
    for table in tables:
        if table.kind == "IFRS 17 groups":
            published.setdefault(str(table.case), {}).update(_read(table))
        elif table.kind == "IFRS 17 roll-forward":
            published.setdefault(f"rolled {table.case}", {}).update(_read(table))
    if not published:
        return None
    parts = ("Base", "Opening", "Prior assumptions", "rolled Base", "rolled Opening")
    found = [published.get(part, {}) for part in parts]
    lines: list[Line] = []
    findings: list[Finding] = []
    for code in dict.fromkeys((*found[3], *found[0])):
        product = _Product(code, *(part.get(code) for part in found))
        product.build()
        lines += product.lines
        findings += product.findings
    return Section(tuple(lines), tuple(findings)) if lines else None
