"""Term policy validation, the decrement-probability domain and the runoff check."""

import math
from collections.abc import Mapping

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionContext
from avk.inputs.policies import dates, numeric
from avk.inputs.validation import Issue, MaturityRule, PolicyValidator
from avk.model.lang import Binding, Product
from avk.products.term.bindings import SEX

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
# The formulas read no status: every policy is projected as in force and premium-paying.
# The demo writes 1 and a blank is accepted. Any other code needs a model-owner decision.
STATUS_COLUMNS = ("Policy_Status", "Policy Status")
STATUSES = (1.0,)
# Comma thousands groups only. "1,200.50" is unambiguous; "1,5" or "12,00" may be decimals.
GROUPED = r"^\s*[+-]?\d{1,3}(,\d{3})+(\.\d*)?\s*$"
TERMS = ("Policy Term (Years)", "Premium Payment Term")


def rows(mask: pl.Series) -> str:
    """Affected row count and the first data row (from 1), never the values themselves."""
    return f"{mask.sum()} row(s), first at data row {int(mask.arg_max() or 0) + 1}"


def ambiguous(frame: pl.DataFrame, column: str) -> pl.Series | None:
    """Text values whose commas are not thousands groups; None for a numeric column."""
    if frame.schema[column] != pl.String:
        return None
    text = frame[column]
    return (text.str.contains(",", literal=True) & ~text.str.contains(GROUPED)).fill_null(False)


class TermPolicyValidator(PolicyValidator):
    maturity_rule = MaturityRule("Policy Start Date", "Policy Term (Years)")

    def __init__(self, code: str) -> None:
        self.prefix = f"[{code}] policy data"

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        prefix = self.prefix
        if frame.is_empty():
            return [Issue("error", f"{prefix} has no policies")]
        missing = sorted(set(REQUIRED) - set(frame.columns))
        if missing:
            return [Issue("error", f"{prefix}: missing required column(s): {missing}")]
        issues = []
        if frame["Policy Number"].is_duplicated().any():
            issues.append(
                Issue("error", f"{prefix}: duplicate value(s) in identifier column 'Policy Number'")
            )
        if frame["Policy Number"].is_null().any():
            issues.append(Issue("error", f"{prefix}: missing identifier in 'Policy Number'"))
        numeric_columns = (
            "Sum Assured",
            "Premium Amount",
            "Age at Policy Start",
            "Policy Term (Years)",
            "Premium Payment Term",
            "Premium Frequency",
            "Distribution Channel",
        )
        converted = frame.select(numeric(column) for column in numeric_columns)
        valid = set()
        for column in numeric_columns:
            series = converted[column]
            grouping = ambiguous(frame, column)
            fractional = series != series.floor()
            if grouping is not None and grouping.any():
                # Checked before the comma-stripping conversion, which reads "1,5" as 15.
                issues.append(
                    Issue(
                        "error",
                        f"{prefix}: column '{column}' has ambiguous digit grouping; "
                        f"{rows(grouping)}. Write numbers without separators or with comma "
                        "thousands groups such as 1,200.50",
                    )
                )
            elif series.is_null().any() or (~series.is_finite()).any():
                issues.append(
                    Issue(
                        "error",
                        f"{prefix}: column '{column}' has non-numeric value(s) "
                        "or non-finite value(s)",
                    )
                )
            elif column in TERMS:
                if (series <= 0).any():
                    issues.append(
                        Issue("error", f"{prefix}: column '{column}' has non-positive value(s)")
                    )
                elif fractional.any():
                    # Terms count whole policy years. Preparation must not shorten 2.75 to 2,
                    # and a fractional policy term would never reach its maturity month.
                    issues.append(
                        Issue(
                            "error",
                            f"{prefix}: column '{column}' must be a whole number of years; "
                            f"{fractional.sum()} row(s) are not, first at data row "
                            f"{int(fractional.arg_max() or 0) + 1}",
                        )
                    )
                else:
                    valid.add(column)
            elif column == "Premium Frequency":
                wrong = ~series.is_in([float(f) for f in FREQUENCIES])
                if wrong.any():
                    issues.append(
                        Issue(
                            "error",
                            f"{prefix}: column '{column}' must be one of {list(FREQUENCIES)} "
                            f"instalments a year; {rows(wrong)}. A single premium is one annual "
                            "instalment: Premium Frequency 1 and Premium Payment Term 1",
                        )
                    )
            elif column == "Distribution Channel":
                if fractional.any():
                    issues.append(
                        Issue(
                            "error",
                            f"{prefix}: column '{column}' must be a whole number; "
                            f"{rows(fractional)}",
                        )
                    )
            elif (series < 0).any():
                issues.append(Issue("error", f"{prefix}: column '{column}' has negative value(s)"))
            elif column == "Age at Policy Start" and fractional.any():
                # Preparation reads the entry age as completed years; 31.9 would become 31.
                issues.append(
                    Issue(
                        "error",
                        f"{prefix}: column '{column}' must be a whole number of years; "
                        f"{fractional.sum()} row(s) are not, first at data row "
                        f"{int(fractional.arg_max() or 0) + 1}. Supply the age in completed "
                        "years at the policy start",
                    )
                )
        if valid == set(TERMS):
            late = converted["Premium Payment Term"] > converted["Policy Term (Years)"]
            if late.any():
                issues.append(
                    Issue(
                        "error",
                        f"{prefix}: 'Premium Payment Term' exceeds 'Policy Term (Years)'; "
                        f"{rows(late)}. A premium cannot fall due after the cover ends; "
                        "correct either term",
                    )
                )
        status = next((c for c in STATUS_COLUMNS if c in frame.columns), None)
        if status is not None:
            # A blank is an empty cell, an empty quoted text or spaces.
            blank = frame[status].cast(pl.String).str.strip_chars().replace("", None).is_null()
            code = frame.select(numeric(status)).to_series()
            wrong = ~blank & ~code.is_in(list(STATUSES)).fill_null(False)
            if wrong.any():
                issues.append(
                    Issue(
                        "error",
                        f"{prefix}: unrecognised {status.replace('_', ' ')} value(s); "
                        f"{rows(wrong)}. The template projects every policy as in force and "
                        "premium-paying, so Policy Status must be 1 or blank. Remove lapsed, "
                        "paid-up, claim and other policies from the extract, or ask the model "
                        "owner to define their treatment",
                    )
                )
        if (
            frame.select(dates("Policy Start Date", frame.schema["Policy Start Date"]))
            .to_series()
            .is_null()
            .any()
        ):
            issues.append(
                Issue(
                    "error", f"{prefix}: date column 'Policy Start Date' has unparseable value(s)"
                )
            )
        for column, allowed in (("Gender", GENDERS), ("Smoking Status", SMOKING)):
            if frame[column].is_null().any() or (~frame[column].is_in(allowed)).any():
                issues.append(
                    Issue("error", f"{prefix}: unrecognised {column} value(s); expected {allowed}")
                )
        if (converted["Premium Amount"] == 0).any():
            issues.append(
                Issue("warning", f"{prefix}: column 'Premium Amount' has row(s) with zero premium")
            )
        return issues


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


def _schedule(
    parameters: Parameters, name: str, default: float, months: int
) -> npt.NDArray[np.float64]:
    """A run parameter at projection steps 1 .. months - 1, clamped as the kernel reads it."""
    values = np.atleast_1d(np.asarray(parameters.get(name, default), dtype=np.float64))
    return values[np.clip(np.arange(1, months), 0, values.size - 1)]


def _reachable_rows(
    points: pl.DataFrame, months: int, gated: bool, start: int, size: int
) -> dict[int, npt.NDArray[np.bool_]]:
    """Lapse table rows each channel can reach: policy years from the first month on risk
    inside the projection to its last projected month, the maturity month or, when lapses
    stop at the end of the payment term (`gated`), that term."""
    duration = pl.col("Duration_in_Months").cast(pl.Int64)
    ends = [duration + (months - 1), (pl.col("Policy_Term") * 12).cast(pl.Int64)]
    if gated:
        ends.append((pl.col("Premium_Payment_Term") * 12).cast(pl.Int64))
    # Lapses are tested from policy month 1 only. Distinct ranges are few; no policy array
    # is copied out of a streamed (memory-mapped) book.
    ranges = (
        points.select(
            pl.col("Distribution_Channel").cast(pl.Int64).alias("channel"),
            pl.max_horizontal(duration + 1, pl.lit(1, pl.Int64)).alias("first"),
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
    reachable: dict[int, npt.NDArray[np.bool_]] = {}
    for channel, group in ranges.group_by("channel"):
        marks = np.zeros(size + 1, dtype=np.int64)
        np.add.at(marks, group["low"].to_numpy(), 1)
        np.add.at(marks, group["high"].to_numpy() + 1, -1)
        reachable[int(channel[0])] = np.cumsum(marks[:-1]) > 0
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
    add = _schedule(parameters, "lapse_add", 0.0, months)
    mult = _schedule(parameters, "lapse_mult", 1.0, months)
    cut = _schedule(parameters, "lapse_maximum_decrease", 1.0, months)
    shocks = np.unique(np.stack([add, mult, cut], axis=1), axis=0)
    for basis, context in contexts.items():
        name, mad = basis_margin(definition, "mad_mortality", basis, context.params)
        if not math.isfinite(mad) or 1 + mad < 0:
            issues.append(
                Issue(
                    "error",
                    f"{code}: {basis} mortality probability is below 0 after margins "
                    f"(1 + {name} {mad:.6g} = {1 + mad:.6g}). Use a margin of at least -1",
                )
            )
        table = context.tables[LAPSE_TABLE].table
        years, keys = table.axes
        assert years.start is not None
        gated = context.params.get("lapses_after_payment_term", 1.0) == 0
        name, mad = basis_margin(definition, "mad_lapse", basis, context.params)
        # Reachable (channel, policy year) cells: at most the table's size, never policy rows.
        cells = [
            (channel, years.start + int(row), float(table.values[row, keys.keys.index(channel)]))
            for channel, rows in _reachable_rows(
                points, months, gated, years.start, years.size
            ).items()
            for row in np.flatnonzero(rows)
        ]
        if not cells:
            continue
        rate = np.array([cell[2] for cell in cells])[:, None]
        lower = np.maximum(0.0, rate - shocks[:, 2])
        shocked = np.minimum(np.maximum((rate + shocks[:, 0]) * shocks[:, 1], lower), 1.0)
        final = shocked * (1 + mad)
        for kind, bad, label in (
            ("exceeds 1", ~(final <= 1.0), "largest"),
            ("is below 0", ~(final >= 0.0), "smallest"),
        ):
            if not bad.any():
                continue
            pick = (
                np.argmax(np.where(bad, final, -np.inf))
                if label == "largest"
                else (np.argmin(np.where(bad, final, np.inf)))
            )
            cell, column = np.unravel_index(pick, final.shape)
            channel, year, value = cells[cell]
            a, m, d = shocks[column]
            shock = ""
            if a != 0 or m != 1 or d != 1:
                shock = f", lapse addition {a:.6g}, lapse multiplier {m:.6g}"
                if d != 1:
                    shock += f", maximum decrease {d:.6g}"
            issues.append(
                Issue(
                    "error",
                    f"{code}: {basis} lapse probability {kind} after margins and shocks "
                    f"({label} {float(final[cell, column]):.6g} for channel {channel}, policy "
                    f"year {year}: {LAPSE_TABLE} {value:.6g}{shock}, x (1 + {name} {mad:.6g})). "
                    "Final "
                    "probabilities are not capped: change the table rate, the margin or the "
                    "shock so that every reachable probability lies within [0, 1]",
                )
            )
    return issues


def runoff(code: str, points: pl.DataFrame, months: int) -> list[Issue]:
    """Policies maturing after the projection's last step. Term pays every death in the
    month of death and holds no claim stock, so its runoff ends at the maturity month
    (step Policy_Term x 12 - Duration_in_Months). A shorter projection omits later
    cashflows from every reserve and present value (zero continuation)."""
    maturity = ((points["Policy_Term"] * 12).cast(pl.Int64) - points["Duration_in_Months"]).rename(
        "maturity"
    )
    short = maturity > months - 1
    if not short.any():
        return []
    latest = maturity.max()
    assert isinstance(latest, int)
    years = math.ceil((latest + 1) / 12)
    return [
        Issue(
            "warning",
            f"{code}: truncated projection: Projection_Term {months // 12} years ends before "
            f"the maturity of {short.sum()} of {points.height} policies (first at data row "
            f"{int(short.arg_max() or 0) + 1}). Cashflows after projection step {months - 1} "
            "are excluded, so reserves and present values are a research projection, not a "
            f"complete reserve. Set Projection_Term to at least {years} years for the full "
            "runoff",
        )
    ]
