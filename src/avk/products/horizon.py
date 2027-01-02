"""Contract endpoints on the projection grid, including step zero."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING

import polars as pl

from avk.inputs.validation import Stage, row_finding
from avk.products.term.bindings import IFRS_SCHEDULES
from avk.runtime.errors import Finding

if TYPE_CHECKING:
    from avk.assumptions.context import AssumptionContext

REQUIRED = {"US_UNIVERSAL_LIFE", "UNIVERSAL_LIFE", "DEFERRED_ANNUITY", "IMMEDIATE_ANNUITY"}


def maturity(points: pl.DataFrame) -> pl.Series:
    # policy_month(t) = prepared duration + t. Credit life floors fractional months.
    return (points["Policy_Term"] * 12).floor().cast(pl.Int64) - points["Duration_in_Months"].cast(
        pl.Int64
    )


def required_years(last: int) -> int:
    return max(0, (last + 12) // 12)


def calendar_month(valuation: date, step: int) -> str:
    year, month = divmod(valuation.year * 12 + valuation.month - 1 + step, 12)
    return f"{year:04}-{month + 1:02}"


def expense_year_findings(
    code: str, points: pl.DataFrame, contexts: Mapping[str, "AssumptionContext"], months: int
) -> list[Finding]:
    """The IFRS 17 renewal expenses are read by policy year. A year that the table does not have
    would cost nothing, so it is refused."""
    held = {
        item.table.name: item.table.values.shape[0]
        for context in contexts.values()
        for name, item in context.curves.items()
        if name in IFRS_SCHEDULES
    }
    if not held:
        return []
    last = pl.min_horizontal(
        pl.col("Duration_in_Months") + months - 1, (pl.col("Policy_Term") * 12).floor()
    )
    reached = points.select(((last + 11) // 12).cast(pl.Int64)).to_series()
    furthest = reached.to_frame().max().item()
    return [
        row_finding(
            "error",
            "basis.expense_years",
            f"{table}: {years} policy years, but {{count}} of {{total}} {code} policies reach "
            f"policy year {furthest} (first at data row {{row}})",
            points,
            reached > years,
            column="Policy Term (Years)",
            identifier="Policy_Number",
            accepted=f"a table of at least {furthest} years",
            action=f"Add the later policy years to {table}",
            stage=Stage.BASIS,
        )
        for table, years in held.items()
        if (reached > years).any()
    ]


def dated(issue: Finding, steps: pl.Series, valuation: date) -> Finding:
    """Look up only the sample, before translating rows to source locations."""
    return replace(
        issue,
        sample=tuple(
            replace(place, observed=calendar_month(valuation, steps[place.row - 1]))
            if place.row is not None
            else place
            for place in issue.sample
        ),
    )


def horizon_findings(
    code: str,
    points: pl.DataFrame,
    steps: pl.Series,
    months: int,
    *,
    required: bool,
    made_from: str | None = None,
    valuation_date: date | None = None,
) -> list[Finding]:
    """`made_from` is the built-in product whose endpoint a product of another code has."""
    made_from = made_from or code
    short = steps >= max(months, 1)
    if not short.any():
        return []
    latest = steps.max()
    assert isinstance(latest, int)
    years = required_years(latest)
    action = f"Set Projection_Term to at least {years} years for the full runoff"
    column = "Policy Term (Years)"
    if made_from == "UNIT_LINKED":
        settlement = short & (points["V_settlement_on"] == 1)
        if settlement.any():
            required = True
            short = settlement
    if required:
        end = "maturity"
        if made_from in ("IMMEDIATE_ANNUITY", "DEFERRED_ANNUITY"):
            end = "last possible payment"
            column = "Guarantee Period (Months)"
        message = (
            f"Projection_Term {months // 12} years ends before the {end} of "
            f"{{count}} {code} policies; set it to at least {{needed}} years"
        )
        if made_from == "UNIT_LINKED":
            message = "policies_ul: settlement period extends beyond Projection_Term"
    else:
        end = "end" if made_from.endswith("_RIDER") or made_from == "CREDIT_LIFE" else "maturity"
        message = (
            f"{code}: truncated projection: Projection_Term {months // 12} years ends before "
            f"the {end} of {{count}} of {{total}} policies (first at data row {{row}}). "
            f"Cashflows after projection step {months - 1} "
            "are excluded, so reserves and present values are a research projection, not a "
            f"complete reserve. {action}"
        )
    # Prepared points use other names than the policy file; the sample shows the file's value.
    prepared = "Guarantee_Months" if column.startswith("Guarantee") else "Policy_Term"
    if prepared in points.columns:
        points = points.with_columns(pl.col(prepared).alias(column))
    issue = row_finding(
        "error" if required else "warning",
        "horizon.short" if required else "horizon.truncated",
        message,
        points,
        short,
        column=column,
        identifier="Policy_Number",
        accepted=f"Projection_Term of at least {years} years",
        action=action,
        stage=Stage.HORIZON,
        needed=years,
    )
    return [dated(issue, steps, valuation_date) if valuation_date else issue]
