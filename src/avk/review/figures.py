"""The figures of a pack: results with their meaning, differences and the policy movement.

Units, kind, sign and how a value may be combined come from the output dictionary. A missing
value, an undefined value and zero are three different things; only summable kinds are added.
"""

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any

import polars as pl

from avk.outputs.labels import MONEY, column_label, in_currency
from avk.review.finished import PATH, POLICY, STEP, FinishedRun, Table
from avk.runs.operator.dictionary import TABLE_SERIATIM, output_dictionary
from avk.runs.operator.kinds import KEY, summable
from avk.runs.operator.measures import REGISTER

CAPITAL = (
    "TOTAL_CAPITAL",
    "DIVERSIFIED_CAPITAL",
    "OPERATIONAL_RISK",
    "COST_OF_CAPITAL",
    "PV_COST_OF_CAPITAL",
)
_GROUP_SIGN = "a positive value is a liability"
_HELD_SIGN = "premiums paid less recoveries received"
# Book totals of the IFRS 17 tables, which the output dictionary does not cover.
# Tells a roll-forward total from the total of the same column over the groups.
ROLL_FORWARD = "roll-forward "
GROUP_TOTALS: dict[str, dict[str, tuple[str, str]]] = {
    "IFRS 17 groups": {
        "BEL_CURRENT": ("Best estimate of liabilities at the current rate", _GROUP_SIGN),
        "RA_CURRENT": ("Risk adjustment at the current rate", _GROUP_SIGN),
        "CSM_AT_RECOGNITION": ("Contractual service margin at recognition", _GROUP_SIGN),
        "LOSS_COMPONENT": ("Loss component at recognition", _GROUP_SIGN),
        "RI_BEL_CURRENT": ("Reinsurance held: best estimate at the current rate", _HELD_SIGN),
        "RI_RA_CURRENT": ("Reinsurance held: risk adjustment at the current rate", _HELD_SIGN),
        "RI_CSM_AT_RECOGNITION": ("Reinsurance held: margin at recognition", _HELD_SIGN),
        "LOSS_RECOVERY_COMPONENT": ("Reinsurance held: loss-recovery component", _HELD_SIGN),
    },
    "IFRS 17 roll-forward": {
        "CSM_OPENING": ("Contractual service margin at the start of the period", _GROUP_SIGN),
        "CSM_CLOSING": ("Contractual service margin at the end of the period", _GROUP_SIGN),
        "LOSS_COMPONENT_CLOSING": ("Loss component at the end of the period", _GROUP_SIGN),
        "BEL_CURRENT": ("Best estimate of liabilities at the current rate", _GROUP_SIGN),
        "RA_CURRENT": ("Risk adjustment at the current rate", _GROUP_SIGN),
    },
}


@dataclass(frozen=True)
class Figure:
    """One result and what is needed to read it correctly."""

    product: str
    case: str
    measure: str
    headline: bool
    value: float | None
    reason: str  # why there is no value; empty when there is one
    statistic: str  # one path, or the probability-weighted mean of the recorded paths
    step: int | None
    kind: str
    units: str
    sign: str
    combine: str
    definition: str
    evidence: str

    @property
    def key(self) -> tuple[str, str, str]:
        return self.product, self.case, self.measure


@dataclass(frozen=True)
class Difference:
    """One measure in the reference run (A) and the new run (B)."""

    product: str
    case: str
    measure: str
    headline: bool
    units: str
    a: float | None
    b: float | None
    change: float | None
    relative: float | None
    # ok, new, gone, undefined, zero reference, different meaning, different currency
    status: str


@dataclass(frozen=True)
class Movement:
    """A change of one book total split by the policies behind it."""

    product: str
    case: str
    measure: str
    step: int
    units: str
    a: float
    left: float
    entered: float
    continuing_change: float
    b: float


@dataclass(frozen=True)
class PolicyCounts:
    product: str
    case: str
    a: int
    left: int
    entered: int
    continuing: int
    b: int


@cache
def _dictionary(codes: tuple[str, ...], run_type: str) -> pl.DataFrame:
    return output_dictionary(codes, run_type=run_type)


def dictionary(run: FinishedRun, *, seriatim: bool) -> dict[tuple[str, str], dict[str, Any]]:
    """(product, output) to its dictionary row in the aggregate or the seriatim table."""
    run_type = str(run.settings.get("Run_Type") or "Valuation")
    frame = _dictionary(tuple(run.products), run_type)
    rows = frame.filter((pl.col("Table") == TABLE_SERIATIM) == seriatim)
    return {(row["Product"], row["Output"]): row for row in rows.iter_rows(named=True)}


def proposed_definitions(figures: Iterable[Figure]) -> int:
    """How many headline figures rest on a definition that awaits actuarial review."""
    return sum(
        figure.headline
        and (entry := REGISTER.get((figure.product, "aggregate", figure.measure))) is not None
        and entry.status == "proposed"
        for figure in figures
    )


def _plain(units: str) -> str:
    """The units without a recorded currency: EUR per policy is $ per policy."""
    return re.sub(r"^[A-Z]{3}\b", lambda _: MONEY, units)


def other_currency(a: str, b: str) -> bool:
    """Whether two amounts have the same meaning but are recorded in different currencies."""
    return a != b and _plain(a) == _plain(b) and a != _plain(a) and b != _plain(b)


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _weights(run: FinishedRun, product: str, rows: pl.DataFrame) -> tuple[list[float], str]:
    """The probability of each row's path, or why the paths cannot be combined."""
    recorded = run.paths(product)
    if recorded is None:
        return [], "The run recorded no probabilities for its economic paths."
    ids, weights = recorded.get("ids"), recorded.get("weights")
    if (
        not isinstance(ids, list)
        or not isinstance(weights, list)
        or len(ids) != len(weights)
        or len(set(ids)) != len(ids)
        or not all(isinstance(w, int | float) and w >= 0 for w in weights)
        or abs(math.fsum(weights) - 1) > 1e-9
    ):
        return [], "The recorded path probabilities are incomplete or invalid."
    found = rows[PATH].cast(pl.String).to_list()
    if sorted(found) != sorted(map(str, ids)):
        return [], "The table does not hold exactly the recorded economic paths."
    by_id = dict(zip(map(str, ids), weights, strict=True))
    return [float(by_id[name]) for name in found], ""


def _aggregate(run: FinishedRun, table: Table) -> list[Figure]:
    info = run.products.get(table.product or "")
    if info is None or STEP not in table.columns:
        return []
    meanings = dictionary(run, seriatim=False)
    step = info.headline_step
    rows = table.scan().filter(pl.col(STEP) == step).collect()
    columns = [name for name in table.columns if name not in (STEP, PATH)]
    headline = [name for name in (*info.headline_metrics, *CAPITAL) if name in columns]
    recorded = (run.paths(info.code) or {}).get("ids") or ()
    several = PATH in table.columns and (rows.height != 1 or len(recorded) > 1)
    weights, problem = [1.0], ""
    if several or (PATH in table.columns and recorded):
        weights, problem = _weights(run, info.code, rows)
    if rows.height == 0:
        problem = f"The table has no row for step {step}."
    figures = []
    currency = run.currency(info.code, table.case or "Base")
    for name in (*headline, *(c for c in columns if c not in headline)):
        row = meanings.get((info.code, name), {})
        kind = str(row.get("Kind") or "")
        if kind == KEY:
            continue
        value, reason = None, problem
        if not reason and several and not summable(kind):
            reason = "A ratio is not averaged over economic paths."
        if not reason:
            cells = [_number(cell) for cell in rows[name].to_list()]
            present = [cell for cell in cells if cell is not None]
            if len(present) == len(cells):
                value = math.fsum(w * c for w, c in zip(weights, present, strict=True))
            else:
                reason = "The run wrote no defined value (blank or not a number)."
        figures.append(
            Figure(
                product=info.code,
                case=table.case or "Base",
                measure=name,
                headline=name in headline,
                value=value,
                reason=reason,
                statistic=f"mean of {rows.height} weighted paths" if several else "one path",
                step=step,
                kind=kind or "not defined",
                units=in_currency(str(row.get("Units") or "not recorded"), currency),
                sign=str(row.get("Sign") or "not recorded"),
                combine=str(row.get("Aggregation") or "do not add: no definition is recorded"),
                definition=str(row.get("Description") or "No definition is recorded."),
                evidence=str(row.get("Evidence") or "not in the output dictionary"),
            )
        )
    return figures


def _group_totals(table: Table, run: FinishedRun) -> list[Figure]:
    meanings = GROUP_TOTALS[table.kind]
    names = [name for name in meanings if name in table.columns]
    by_product = table.kind == "IFRS 17 roll-forward" and "Product" in table.columns
    frame = table.scan().select([*(["Product"] if by_product else []), *names]).collect()
    parts = (
        [(str(key[0]), part) for key, part in frame.group_by("Product", maintain_order=True)]
        if by_product
        else [(table.product or ", ".join(run.codes), frame)]
    )
    figures = []
    for product, part in parts:
        for name in names:
            cells = [_number(cell) for cell in part[name].to_list()]
            present = [cell for cell in cells if cell is not None]
            complete = len(present) == len(cells)
            definition, sign = meanings[name]
            figures.append(
                Figure(
                    product=product,
                    case=table.case or "Base",
                    measure=f"{ROLL_FORWARD if by_product else ''}{name}",
                    headline=True,
                    value=math.fsum(present) if complete else None,
                    reason="" if complete else "A group has no defined value.",
                    statistic="sum of the groups",
                    step=None,
                    kind="IFRS 17 group total",
                    units=in_currency(MONEY, run.currency(product, table.case or "Base")),
                    sign=sign,
                    combine="sum over groups and products",
                    definition=f"{definition}, summed over the IFRS 17 groups.",
                    evidence="IFRS 17 group table",
                )
            )
    return figures


def results(run: FinishedRun) -> list[Figure]:
    """Every book-level figure at its reported step, headline measures first."""
    figures = [figure for table in run.named("aggregate") for figure in _aggregate(run, table)]
    for kind in GROUP_TOTALS:
        for table in run.named(kind):
            figures.extend(_group_totals(table, run))
    return sorted(figures, key=lambda figure: not figure.headline)


def measure_label(measure: str) -> str:
    """The plain name of a figure's measure, which is an output column."""
    name = measure.removeprefix(ROLL_FORWARD)
    return column_label(name) + (", roll-forward" if name != measure else "")


def differences(a: Sequence[Figure], b: Sequence[Figure]) -> list[Difference]:
    """Every figure of either run, B against A."""
    left, right = {f.key: f for f in a}, {f.key: f for f in b}
    rows = []
    for key in dict.fromkeys((*right, *left)):
        old, new = left.get(key), right.get(key)
        known = new or old
        assert known is not None
        before = None if old is None else old.value
        after = None if new is None else new.value
        change: float | None = None
        relative: float | None = None
        if old is None:
            status = "new"
        elif new is None:
            status = "gone"
        elif before is None or after is None:
            status = "undefined"
        elif (_plain(old.units), old.kind, old.step, old.sign) != (
            _plain(new.units),
            new.kind,
            new.step,
            new.sign,
        ):
            status = "different meaning"
        elif other_currency(old.units, new.units):
            status = "different currency"
        else:
            change = after - before
            status = "ok"
            if before != 0:
                relative = change / abs(before)
            elif after != 0:
                status = "zero reference"
        rows.append(
            Difference(*key, known.headline, known.units, before, after, change, relative, status)
        )
    return rows


def _policy_values(table: Table, names: Sequence[str]) -> pl.DataFrame:
    return (
        table.scan()
        .select(pl.col(POLICY).cast(pl.String), *(pl.col(n).cast(pl.Float64) for n in names))
        .collect()
    )


def movements(a: FinishedRun, b: FinishedRun) -> tuple[list[PolicyCounts], list[Movement]]:
    """The change of each policy-level total split into policies that stayed, left and entered:
    B = A - left + entered + change on continuing policies. No policy number leaves here."""
    counts, rows = [], []
    meanings = dictionary(b, seriatim=True)
    old = {(table.product, table.case): table for table in a.named("seriatim")}
    for table in b.named("seriatim"):
        before = old.get((table.product, table.case))
        if before is None or table.product is None or table.case is None:
            continue
        if any(POLICY not in t.columns or PATH in t.columns for t in (before, table)):
            continue
        names = [
            name
            for name in table.columns
            if name in before.columns
            and summable(str(meanings.get((table.product, name), {}).get("Kind")))
        ]
        left, right = _policy_values(before, names), _policy_values(table, names)
        if left[POLICY].is_duplicated().any() or right[POLICY].is_duplicated().any():
            continue
        stayed = right[POLICY].is_in(left[POLICY].implode())
        kept = left[POLICY].is_in(right[POLICY].implode())
        counts.append(
            PolicyCounts(
                table.product,
                table.case,
                left.height,
                int((~kept).sum()),
                int((~stayed).sum()),
                int(stayed.sum()),
                right.height,
            )
        )
        steps = b.products[table.product].seriatim_steps
        for name in names:
            meant = str(meanings[(table.product, name)]["Units"])
            before_units, units = (
                in_currency(meant, run.currency(table.product, table.case)) for run in (a, b)
            )
            if other_currency(before_units, units):
                continue
            if any(not part[name].is_finite().fill_null(False).all() for part in (left, right)):
                continue
            rows.append(
                Movement(
                    product=table.product,
                    case=table.case,
                    measure=name,
                    step=int(steps.get(name, 0)),
                    units=units,
                    a=math.fsum(left[name]),
                    left=math.fsum(left[name].filter(~kept)),
                    entered=math.fsum(right[name].filter(~stayed)),
                    continuing_change=math.fsum(
                        (*right[name].filter(stayed), *(-left[name].filter(kept)))
                    ),
                    b=math.fsum(right[name]),
                )
            )
    return counts, rows


def table_total(
    run: FinishedRun, table: Table, name: str, step: int
) -> tuple[float | None, Mapping[str, Any]]:
    """The total of a policy-level column and its meaning."""
    meaning = dictionary(run, seriatim=True).get((table.product or "", name), {})
    column = table.scan().select(pl.col(name).cast(pl.Float64)).collect()[name]
    if not column.is_finite().fill_null(False).all():
        return None, meaning
    return math.fsum(column), meaning
