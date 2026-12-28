"""Term policy validation, the decrement-probability domain and the runoff check."""

import math
from collections.abc import Callable, Mapping

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionContext
from avk.inputs.policies import numeric
from avk.inputs.validation import Issue, MaturityRule, Stage
from avk.model.data import Table
from avk.model.lang import Binding, Product
from avk.products.authoring import GROUPED as GROUPED
from avk.products.authoring import (
    ROW_COUNT,
    PolicyChecks,
    ProductPolicyValidator,
    blank_text,
)
from avk.products.authoring import ambiguous as ambiguous
from avk.products.horizon import horizon_findings, maturity
from avk.products.term.bindings import SEX
from avk.runtime.errors import Occurrence

REQUIRED = (
    "Policy Number",
    "Policy Start Date",
    "Policy Term (Years)",
    "Premium Payment Term",
    "Sum Assured",
    "Premium Amount",
    "Premium Frequency",
    "Distribution Channel",
    "Age at Policy Start",
    "Gender",
    "Smoking Status",
)
# Accepted labels and the codes preparation assigns them; validation lists the labels. A sex
# code is the column's position in the mortality tables' declared order (bindings.SEX).
GENDER_CODES = {
    "M": SEX.index("Male"),
    "F": SEX.index("Female"),
    "Male": SEX.index("Male"),
    "Female": SEX.index("Female"),
}
SMOKING_CODES = {"NS": 0, "S": 1, "Non-Smoker": 0, "Smoker": 1}
GENDERS = list(GENDER_CODES)
SMOKING = list(SMOKING_CODES)
# Instalments a year. Premium and lapse timing count 12 / frequency whole months between
# instalments, so a frequency must divide the year. A single premium is one annual
# instalment: Premium Frequency 1 with Premium Payment Term 1.
FREQUENCIES = (1, 2, 3, 4, 6, 12)
RANGE_PART = 100_000  # policies whose table ranges are taken together
# The formulas read no status: every policy is projected as in force and premium-paying.
# The demo writes 1 and a blank is accepted. Any other code needs a model-owner decision.
STATUS_COLUMNS = ("Policy_Status", "Policy Status")
STATUSES = (1.0,)
TERMS = ("Policy Term (Years)", "Premium Payment Term")
AGE = "Age at Policy Start"


class TermPolicyValidator(ProductPolicyValidator):
    def final_steps(self, points: pl.DataFrame, tables: Mapping[str, Table]) -> pl.Series:
        # Rider duration already adjusts for the day. Claim stock and waiver end at term.
        return maturity(points)

    maturity_rule = MaturityRule("Policy Start Date", "Policy Term (Years)")

    def __init__(self, code: str, *, premium_column: str = "Premium Amount") -> None:
        super().__init__(code)
        self.premium_column = premium_column

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks(self.prefix)
        required = tuple(
            self.premium_column if name == "Premium Amount" else name for name in REQUIRED
        )
        if not checks.required(frame, required):
            return checks.issues
        checks.identifiers(frame, self.identifier)
        numeric_columns = (
            "Sum Assured",
            self.premium_column,
            AGE,
            *TERMS,
            "Premium Frequency",
            "Distribution Channel",
        )
        converted = frame.select(numeric(column) for column in numeric_columns)
        readable = {}
        for column in numeric_columns:
            series = converted[column]
            valid = checks.numeric_format(
                frame,
                column,
                series,
                f"column '{column}' has non-numeric value(s) or non-finite value(s)",
            )
            fractional = series != series.floor()
            if column in TERMS or column == AGE:
                is_term = column in TERMS
                negative = series <= 0 if is_term else series < 0
                domain = "whole years above 0" if is_term else "whole years at or above 0"
                sign = "non-positive" if is_term else "negative"
                action = (
                    "Supply the term as a positive whole number of years"
                    if is_term
                    else "Supply the age in completed years at the policy start"
                )
                checks.rows(
                    "error",
                    "value.out_of_range",
                    f"column '{column}' has {sign} value(s)",
                    frame,
                    valid & negative,
                    column=column,
                    accepted=domain if is_term else "numbers at or above 0",
                    action=action,
                )
                remedy = "" if is_term else f". {action}"
                checks.rows(
                    "error",
                    "value.not_whole",
                    f"column '{column}' must be a whole number of years; "
                    f"{{count}} row(s) are not, first at data row {{row}}{remedy}",
                    frame,
                    valid & ~negative & fractional,
                    column=column,
                    accepted=domain,
                    action=action,
                )
                valid = valid & ~negative & ~fractional
            elif column == "Premium Frequency":
                checks.rows(
                    "error",
                    "value.not_accepted",
                    f"column '{column}' must be one of {list(FREQUENCIES)} instalments a year; "
                    f"{ROW_COUNT}. A single premium is one annual instalment: Premium Frequency "
                    "1 and Premium Payment Term 1",
                    frame,
                    valid & ~series.is_in(list(FREQUENCIES)),
                    column=column,
                    accepted="1, 2, 3, 4, 6 or 12 instalments a year",
                    action="Use a permitted frequency, with frequency and payment term 1 "
                    "for a single premium",
                )
            elif column == "Distribution Channel":
                checks.rows(
                    "error",
                    "value.not_whole",
                    f"column '{column}' must be a whole number; {ROW_COUNT}",
                    frame,
                    valid & fractional,
                    column=column,
                    accepted="whole numbers",
                    action="Supply a whole-number distribution channel code",
                )
            else:
                checks.rows(
                    "error",
                    "value.out_of_range",
                    f"column '{column}' has negative value(s)",
                    frame,
                    valid & (series < 0),
                    column=column,
                    accepted="numbers at or above 0",
                    action="Supply a nonnegative amount",
                )
            readable[column] = valid

        term, payment = TERMS
        late = readable[payment] & readable[term] & (converted[payment] > converted[term])
        checks.rows(
            "error",
            "fields.payment_term",
            f"'{payment}' exceeds '{term}'; {ROW_COUNT}. A premium cannot fall due after "
            "the cover ends; correct either term",
            frame,
            late,
            column=payment,
            accepted="whole years at or below the policy term",
            action="Correct either term so premiums end by the end of cover",
        )
        status = next((c for c in STATUS_COLUMNS if c in frame.columns), None)
        if status is not None:
            code = frame.select(numeric(status)).to_series()
            wrong = ~code.is_in(list(STATUSES)).fill_null(False)
            grouping = ambiguous(frame, status)
            if grouping is not None:
                wrong = wrong | grouping
            checks.rows(
                "error",
                "value.not_accepted",
                f"unrecognised {status.replace('_', ' ')} value(s); {ROW_COUNT}. The template "
                "projects every policy as in force and premium-paying, so Policy Status must "
                "be 1 or blank. Remove lapsed, paid-up, claim and other policies from the "
                "extract, or ask the model owner to define their treatment",
                frame,
                ~blank_text(frame[status]) & wrong,
                column=status,
                accepted="1 or blank",
                action="Use 1 or blank for active policies, and remove policies in other statuses",
            )
        checks.dates(frame, "Policy Start Date")
        checks.labels(frame, "Gender", GENDERS)
        checks.labels(frame, "Smoking Status", SMOKING)
        premium = self.premium_column
        checks.rows(
            "warning",
            "value.zero",
            f"column '{premium}' has row(s) with zero premium",
            frame,
            readable[premium] & (converted[premium] == 0),
            column=premium,
            accepted="a nonnegative premium",
            action="Confirm or correct the zero premium",
        )
        return checks.issues


Parameters = Mapping[str, float | npt.NDArray[np.float64]]
LAPSE_TABLE = "lapse_rates_term"


def basis_margin(
    definition: type[Product], attribute: str, basis: str, params: Mapping[str, float]
) -> tuple[str, float]:
    """The margin a basis declares with `by_basis` (its name and value), as formulas read it."""
    declared = getattr(definition, attribute).per_basis[basis]
    if isinstance(declared, Binding):
        return declared.name, float(params[declared.name])
    return "no margin", float(declared)


def schedule(
    parameters: Parameters, name: str, default: float, months: int
) -> npt.NDArray[np.float64]:
    """A run parameter at projection steps 1 .. months - 1, clamped as the kernel reads it."""
    values = np.atleast_1d(np.asarray(parameters.get(name, default), dtype=np.float64))
    return values[np.clip(np.arange(1, months), 0, values.size - 1)]


def _reachable_rows(
    points: pl.DataFrame,
    months: int,
    gated: bool,
    start: int,
    size: int,
    *,
    first_lapse: int | None,
    every_step: bool,
) -> dict[int, npt.NDArray[np.bool_]]:
    """Lapse table rows each channel can reach: policy years from the first month on risk
    inside the projection to its last projected month, the maturity month or, when lapses
    stop at the end of the payment term (`gated`), that term. `first_lapse` is the first
    policy month with a lapse; None when the formula reads the rate before issue as well,
    from the table's first row. `every_step` is for a formula that also evaluates the rate at
    the valuation instant and after maturity."""
    duration = pl.col("Duration_in_Months").cast(pl.Int64)
    ends = [duration + (months - 1)]
    if not every_step:
        ends.append((pl.col("Policy_Term") * 12).cast(pl.Int64))
    if gated:
        ends.append((pl.col("Premium_Payment_Term") * 12).cast(pl.Int64))

    def distinct(part: pl.DataFrame) -> pl.DataFrame:
        return (
            part.select(
                pl.col("Distribution_Channel").cast(pl.Int64).alias("channel"),
                pl.max_horizontal(
                    duration + (0 if every_step else 1), pl.lit(first_lapse, pl.Int64)
                ).alias("first"),  # a null is ignored
                pl.min_horizontal(*ends).alias("last"),
            )
            .filter(pl.col("last") >= pl.col("first"))
            .select(
                "channel",
                (((pl.col("first") - 1) // 12 + 1 - start).clip(0, size - 1)).alias("low"),
                (((pl.col("last") - 1) // 12 + 1 - start).clip(0, size - 1)).alias("high"),
            )
            .unique()
        )

    # Distinct ranges are few: taken part by part, a large book needs no more memory.
    parts = range(0, max(1, points.height), RANGE_PART)
    ranges = pl.concat([distinct(points.slice(first, RANGE_PART)) for first in parts]).unique()
    return rows_by_key(ranges, "channel", size)


def rows_by_key(ranges: pl.DataFrame, key: str, size: int) -> dict[int, npt.NDArray[np.bool_]]:
    """Mark the union of inclusive row ranges for each key without filling any gaps."""
    reachable: dict[int, npt.NDArray[np.bool_]] = {}
    for keys, group in ranges.group_by(key):
        marks = np.zeros(size + 1, dtype=np.int64)
        np.add.at(marks, group["low"].to_numpy(), 1)
        np.add.at(marks, group["high"].to_numpy() + 1, -1)
        reachable[int(keys[0])] = np.cumsum(marks[:-1]) > 0
    return dict(sorted(reachable.items()))


def decrement_domain(
    code: str,
    definition: type[Product],
    contexts: Mapping[str, AssumptionContext],
    points: pl.DataFrame,
    parameters: Parameters,
    months: int,
) -> list[Issue]:
    """Final annual mortality and lapse probabilities on every basis, after the basis margin
    and the case shocks of one projection, must lie in [0, 1]; nothing is capped here.

    Mortality: min(clip((rate + add) x mult, 0, 1) x EMR x (1 + MAD), 1). The formula caps it
    at 1 (documented); EMR is a nonnegative band loading, so only (1 + MAD) < 0 leaves [0, 1].
    Lapse: clip((rate + add) x mult, max(0, rate - maximum decrease), 1) x (1 + MAD), with no
    cap after the margin. With both in [0, 1], deaths come out of the opening lives and lapses
    out of the survivors, so the active lives close without the floor at zero.
    """
    issues: list[Issue] = []
    shocks = lapse_shocks(parameters, months)
    for basis, context in contexts.items():
        name, mad = basis_margin(definition, "mad_mortality", basis, context.params)
        if not math.isfinite(mad) or 1 + mad < 0:
            # Show a table probability after the failed margin check.
            reference = float(context.tables["mortality"].table.values.max())
            observed = reference * (1 + mad)
            issues.append(
                Issue(
                    "error",
                    f"{code}: {basis} mortality probability is below 0 after margins "
                    f"(1 + {name} {mad:.6g} = {1 + mad:.6g}). Use a margin of at least -1",
                    "decrement.below_zero",
                    table="mortality",
                    accepted="between 0 and 1",
                    action="Use a mortality margin of at least -1",
                    count=1,
                    total=1,
                    sample=(Occurrence(observed=str(observed)),),
                    stage=Stage.BASIS,
                )
            )
        issues.extend(lapse_issues(code, definition, basis, context, points, shocks, months))
    return issues


def lapse_shocks(parameters: Parameters, months: int) -> npt.NDArray[np.float64]:
    """The distinct (addition, multiplier, maximum decrease) of the projected months."""
    add = schedule(parameters, "lapse_add", 0.0, months)
    mult = schedule(parameters, "lapse_mult", 1.0, months)
    cut = schedule(parameters, "lapse_maximum_decrease", 1.0, months)
    return np.unique(np.stack([add, mult, cut], axis=1), axis=0)


def lapse_issues(
    code: str,
    definition: type[Product],
    basis: str,
    context: AssumptionContext,
    points: pl.DataFrame,
    shocks: npt.NDArray[np.float64],
    months: int,
    *,
    first_lapse: int | None = 1,
    every_step: bool = False,
    lapse_table: str = LAPSE_TABLE,
) -> list[Issue]:
    """Final annual lapse probabilities of one basis at the cells the book can reach."""
    table = context.tables[lapse_table].table
    years, keys = table.axes
    assert years.start is not None
    # A formula that reads the rate in every month applies the switch to the monthly rate,
    # where an undefined value stays undefined.
    gated = first_lapse is not None and context.params.get("lapses_after_payment_term", 1.0) == 0
    name, mad = basis_margin(definition, "mad_lapse", basis, context.params)
    # Reachable (channel, policy year) cells: at most the table's size, never policy rows.
    cells = [
        (channel, years.start + int(row), float(table.values[row, keys.keys.index(channel)]))
        for channel, rows in _reachable_rows(
            points,
            months,
            gated,
            years.start,
            years.size,
            first_lapse=first_lapse,
            every_step=every_step,
        ).items()
        for row in np.flatnonzero(rows)
    ]
    if not cells:
        return []
    rate = np.array([cell[2] for cell in cells])[:, None]
    lower = np.maximum(0.0, rate - shocks[:, 2])
    shocked = np.minimum(np.maximum((rate + shocks[:, 0]) * shocks[:, 1], lower), 1.0)
    final = shocked * (1 + mad)

    def describe_cell(cell: int, column: int) -> str:
        channel, year, value = cells[cell]
        a, m, d = shocks[column]
        shock = ""
        if a != 0 or m != 1 or d != 1:
            shock = f", lapse addition {a:.6g}, lapse multiplier {m:.6g}"
            if d != 1:
                shock += f", maximum decrease {d:.6g}"
        return f"channel {channel}, policy year {year}: {lapse_table} {value:.6g}{shock}"

    return probability_issues(code, basis, "lapse", lapse_table, final, name, mad, describe_cell)


def probability_issues(
    code: str,
    basis: str,
    rate_name: str,
    table: str,
    final: npt.NDArray[np.float64],
    margin_name: str,
    margin: float,
    describe_cell: Callable[[int, int], str],
) -> list[Issue]:
    """Report the most extreme table cell and shock for each failed bound."""
    issues: list[Issue] = []
    for kind, bad, label, rule in (
        ("exceeds 1", ~(final <= 1.0), "largest", "decrement.above_one"),
        ("is below 0", ~(final >= 0.0), "smallest", "decrement.below_zero"),
    ):
        if not bad.any():
            continue
        pick = (
            np.argmax(np.where(bad, final, -np.inf))
            if label == "largest"
            else (np.argmin(np.where(bad, final, np.inf)))
        )
        cell, column = (int(i) for i in np.unravel_index(pick, final.shape))
        issues.append(
            Issue(
                "error",
                f"{code}: {basis} {rate_name} probability {kind} after margins and shocks "
                f"({label} {float(final[cell, column]):.6g} for {describe_cell(cell, column)}, "
                f"x (1 + {margin_name} {margin:.6g})). "
                "Final "
                "probabilities are not capped: change the table rate, the margin or the "
                "shock so that every reachable probability lies within [0, 1]",
                rule,
                table=table,
                accepted="between 0 and 1",
                action="Change the table rate, margin or shock to keep probabilities "
                "between 0 and 1",
                count=int(bad.sum()),
                total=final.size,
                sample=(Occurrence(observed=str(float(final[cell, column]))),),
                stage=Stage.BASIS,
            )
        )
    return issues


RETENTION = "Reinsurance Retention Limit abs"
CEDED_SHARE = "Reinsurance Retention Limit proportion"


def parameter_issues(
    code: str,
    contexts: Mapping[str, AssumptionContext],
    rules: Mapping[str, tuple[Callable[[float], bool], str]],
) -> list[Issue]:
    """Product parameters that a formula cannot use, each once: name to test and description."""
    values = {
        (name, float(context.params[name]))
        for context in contexts.values()
        for name in rules
        if name in context.params
    }
    return [
        Issue(
            "error",
            f"{code}: {name} is {value:.6g}, but must be {accepted}",
            "basis.invalid_parameter",
            table="product_parameters",
            column=name,
            accepted=accepted,
            action=f"Supply {accepted} in the basis",
            sample=(Occurrence(observed=str(value)),),
            stage=Stage.BASIS,
        )
        for name, value in sorted(values)
        for accepts, accepted in [rules[name]]
        if not accepts(value)
    ]


# Settings the basis must hold for Term although no formula reads them, each with the value
# that asks for nothing. The check warns about any other value.
UNREAD = {
    "Use Male Mortality for Female": 0.0,
    "Setback in years": 0.0,
    "Reserving Method": 1.0,
    "Operational Risk Charge - Earned Premium": 0.0,
    "Operational risk charge - Technical provisions": 0.0,
    "Cost of Capital Charge": 0.0,
    "Minimum SA Multiplier": 1.0,
    "Capital Expense Multiplier": 1.0,
    "Capital Expense Inflation Addition": 0.0,
    "Mass Lapse Stress Factor": 0.0,
    "Catastrophe Risk Factor": 0.0,
    "Diversification Floor Factor": 0.0,
    "IFRS17 Multiplier Renewal Expenses": 1.0,
    "IFRS17 Addition Renewal Expenses": 0.0,
    "IFRS 17 RA Ratio": 0.0,
    "IFRS 17 RI RA Ratio": 0.0,
    "IFRS17 Multiplier Initial Commission": 1.0,
}


def ceded_share(value: float) -> bool:
    """A share of the cover above the retention. Beyond 1 the reinsurer would pay more than
    the policy does; below 0 the insurer would."""
    return 0 <= value <= 1


# What the reinsurance of term, credit life and the riders accepts. A retention below 0 would
# cede more than the cover.
CESSION: Mapping[str, tuple[Callable[[float], bool], str]] = {
    RETENTION: (lambda value: value >= 0, "an amount of 0 or more"),
    CEDED_SHARE: (ceded_share, "a share between 0 and 1"),
}


def runoff(code: str, points: pl.DataFrame, months: int) -> list[Issue]:
    return horizon_findings(code, points, maturity(points), months, required=False)
