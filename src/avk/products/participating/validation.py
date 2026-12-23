"""Participating validation: policy rows, product and regulation tables, eligibility.

`ParticipatingPolicyValidator` checks the raw policy rows (no tables needed).
`check_tables` and `check_policies_against_tables` need the run's loaded tables and are
called by the model-point adapter; both return messages that the caller raises together.
A policy-level message names the rule and up to five failing Policy Numbers.
"""

from collections.abc import Callable, Mapping
from datetime import date

import numpy as np
import polars as pl

from avk.inputs.policies import dates, numeric
from avk.inputs.validation import (
    BookRule,
    Issue,
    MaturityRule,
    PolicyValidator,
    SingleValueRule,
    Stage,
)
from avk.model.data import Table
from avk.products.authoring import blank_text, key_faults, parameter_fault
from avk.products.authoring import parameter as read_parameter
from avk.products.participating import features
from avk.products.participating.bindings import (
    BONUS_RATES_TABLE,
    BONUS_SCALES_TABLE,
    CODE,
    DECLARED_RATES_TABLE,
    DYNAMIC_LAPSE_PARAMETERS,
    FUND_CURVES_TABLE,
    FUND_MIX_TABLE,
    GENDER_CODES,
    GSV_SCALES_TABLE,
    LIMITED_TERM_SLOTS,
    MEASUREMENT_MODELS,
    MODES,
    OPTIONAL_VALUE_COLUMNS,
    PARAMETER_DEFAULTS,
    POLICY_CAPITAL_FIELDS,
    POLICY_CAPITAL_TABLE,
    POLICY_COLUMNS,
    POLICY_TABLE,
    PREMIUM_FREQUENCIES,
    REGULATION_TABLE,
    SMOKER_CODES,
    STATUS_PAID_UP,
    STATUS_REVIVED,
    STATUSES,
    VARIANTS_TABLE,
)
from avk.products.unit_linked.features import rule_findings, table_fault
from avk.products.unit_linked.validation import RowRules, structure
from avk.runtime.errors import keep_first_stage

WEIGHT_TOLERANCE = 1e-12
RETURN_TOLERANCE = 1e-12
FRACTION_TOLERANCE = 1e-12
STEP_TOLERANCE = 1e-9
# Amounts derived from other inputs (premiums paid, paid-up sum assured).
AMOUNT_RELATIVE, AMOUNT_ABSOLUTE = 1e-9, 0.01
NAMED = 5  # failing Policy Numbers listed in a message

DATE_COLUMNS = ("Valuation Date", "Policy Start Date", "Date of Birth", "Status Date")
NUMBER_COLUMNS = (
    "Policy Term (Years)",
    "Premium Payment Term (Years)",
    "Premium Frequency",
    "Annualised Premium",
    "Sum Assured",
    "Distribution Channel",
    "Age at Policy Start",
    "Underwriting Class",
    "EMR",
    "Flat Extra",
    "Flat Extra Term (Years)",
    "Policy Status",
    "Paid Up Sum Assured",
    "Premiums Paid To Date",
    "Instalments Paid",
    "Vested Reversionary Bonus",
    "Opening Asset Share",
    "Asset Share Scaling",
    "Issue Cohort",
    "Profitability Group",
    "Transition Approach",
)
INTEGER_COLUMNS = (
    "Policy Term (Years)",
    "Premium Payment Term (Years)",
    "Distribution Channel",
    "Age at Policy Start",
    "Underwriting Class",
    "Flat Extra Term (Years)",
    "Instalments Paid",
    "Issue Cohort",
)
CODE_COLUMNS = {
    "Premium Frequency": PREMIUM_FREQUENCIES,
    "Policy Status": STATUSES,
    "Profitability Group": (0, 1, 2),
    "Transition Approach": (0, 1, 2),
}
AMOUNT_COLUMNS = tuple(
    c for c in NUMBER_COLUMNS if c not in INTEGER_COLUMNS and c not in CODE_COLUMNS
)

# One Currency per run, checked over the whole book (`SingleValueRule`), never per batch.
CURRENCY_REMEDY = "Split the book by Currency and value each currency in its own run"


def named(table: str, rule: str, numbers: pl.Series) -> str:
    """`table: rule (n policy(ies): first five numbers ...)`."""
    shown = ", ".join(str(n) for n in numbers.head(NAMED).to_list())
    more = ", ..." if numbers.len() > NAMED else ""
    return f"{table}: {rule} ({numbers.len()} policy(ies): {shown}{more})"


def whole_months(start: pl.Expr, valuation: date) -> pl.Expr:
    """Whole months from `start` to the valuation date: 0 for a policy written on it."""
    months = (valuation.year - start.dt.year()) * 12 + valuation.month - start.dt.month()
    return (months - (start.dt.day() > valuation.day).cast(pl.Int32)).cast(pl.Int64)


def completed_years(birth: pl.Expr, start: pl.Expr) -> pl.Expr:
    """Age last birthday at `start` for a birth date `birth`."""
    before = (start.dt.month() < birth.dt.month()) | (
        (start.dt.month() == birth.dt.month()) & (start.dt.day() < birth.dt.day())
    )
    return (start.dt.year() - birth.dt.year() - before.cast(pl.Int32)).cast(pl.Int64)


class ParticipatingPolicyValidator(PolicyValidator):
    def final_steps(self, points: pl.DataFrame, tables: Mapping[str, Table]) -> pl.Series:
        # maturity closes both active and paid-up lives, including revived policies.
        return (points["Policy_Term_Months"] - points["Duration_in_Months"]).cast(pl.Int64)

    # Whole months elapsed reach the term on the maturity date: matured before valuation.
    maturity_stage = Stage.AFTER_DATES
    maturity_rule = MaturityRule("Policy Start Date", "Policy Term (Years)", adjust_day=True)

    def __init__(self, code: str = CODE) -> None:
        self.code = code

    def book_rules(self) -> tuple[BookRule, ...]:
        """One Currency per run, over the whole book rather than one validated batch."""
        return (SingleValueRule(POLICY_TABLE, "Currency", CURRENCY_REMEDY),)

    day_first_dates = (*DATE_COLUMNS, *OPTIONAL_VALUE_COLUMNS)

    def duplicate_template(self) -> str:
        return f"{POLICY_TABLE}: Policy Number must be unique ({{count}} policy(ies): {{ids}})"

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        return policy_findings(frame, self.code)

    def validate_at(self, frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
        issues = super().validate_at(frame, valuation_date)
        if any(i.severity == "error" and i.stage < Stage.DATED for i in issues):
            return issues
        return keep_first_stage(issues + dated_findings(frame, valuation_date))

    def validate_companions(
        self, policies: pl.DataFrame, companions: Mapping[str, pl.DataFrame], valuation_date: date
    ) -> list[Issue]:
        table = companions[POLICY_CAPITAL_TABLE]
        if set(table.columns) != {"Policy_Number", *POLICY_CAPITAL_FIELDS}:
            return [
                Issue(
                    "error",
                    f"{POLICY_CAPITAL_TABLE}: expected Policy_Number and both capital fields",
                    "companion.invalid",
                    table=POLICY_CAPITAL_TABLE,
                    stage=Stage.COMPANION,
                )
            ]
        ids = table["Policy_Number"].cast(pl.String)
        scoped = ids.is_in(policies["Policy Number"].cast(pl.String).implode())
        r = RowRules(table, POLICY_CAPITAL_TABLE, Stage.COMPANION, identifier="Policy_Number")
        r.add(
            scoped & ids.is_duplicated(),
            "Policy_Number",
            "companion.duplicate",
            "policy identifiers must be nonempty and unique",
        )
        for c in POLICY_CAPITAL_FIELDS:
            values = table[c].cast(pl.Float64, strict=False)
            r.add(
                scoped & (~values.is_finite().fill_null(False) | (values < 0)),
                c,
                "companion.invalid",
                "capital must be finite and nonnegative",
            )
        p = RowRules(policies, POLICY_TABLE, Stage.COMPANION)
        p.add(
            ~policies["Policy Number"].cast(pl.String).is_in(ids.implode()),
            "Policy Number",
            "companion.missing_row",
            "one capital row per policy",
            message=f"{POLICY_CAPITAL_TABLE}: every policy needs a capital row",
        )
        return r.faults + p.faults

    def companion_orphans(
        self, known: Callable[[pl.Series], pl.Series], companions: Mapping[str, pl.DataFrame]
    ) -> list[Issue]:
        table = companions[POLICY_CAPITAL_TABLE]
        if "Policy_Number" not in table.columns:
            return []
        ids = table["Policy_Number"]
        r = RowRules(table, POLICY_CAPITAL_TABLE, Stage.COMPANION, identifier="Policy_Number")
        r.add(
            blank_text(ids),
            "Policy_Number",
            "companion.invalid",
            "policy identifiers must be nonempty and unique",
        )
        r.add(
            ~known(ids) & ~blank_text(ids),
            "Policy_Number",
            "companion.orphan",
            "unknown policy identifier",
            "a policy number in the book",
        )
        return r.faults


def policy_messages(frame: pl.DataFrame, code: str = CODE) -> list[str]:
    return [f.message for f in policy_findings(frame, code)]


def policy_findings(frame: pl.DataFrame, code: str = CODE) -> list[Issue]:
    if missing := structure(frame, POLICY_COLUMNS, POLICY_TABLE):
        return missing
    r = RowRules(frame, POLICY_TABLE, Stage.BLANK)
    r.blanks(tuple(c for c in POLICY_COLUMNS if c not in OPTIONAL_VALUE_COLUMNS))
    if r.faults:
        return r.faults + r.group_warnings()
    r.stage = Stage.FORMAT
    values = r.formats(NUMBER_COLUMNS, (*DATE_COLUMNS, *OPTIONAL_VALUE_COLUMNS))
    if r.faults:
        return r.faults + r.group_warnings()
    r.domains(
        values,
        code,
        {
            "Gender": tuple(GENDER_CODES),
            "Smoking Status": tuple(SMOKER_CODES),
            "Measurement Model": MEASUREMENT_MODELS,
        },
        INTEGER_COLUMNS,
        CODE_COLUMNS,
        AMOUNT_COLUMNS,
        "Policy Number must be unique ({count} policy(ies): {ids})",
        named=True,
    )
    for c in ("EMR", "Asset Share Scaling"):
        r.add(values[c] <= 0, c, "value.out_of_range", f"{c} must be positive")
    if r.faults:
        return r.faults + r.group_warnings()
    r.stage = Stage.CROSS
    age = values.select(
        completed_years(pl.col("Date of Birth"), pl.col("Policy Start Date"))
    ).to_series()
    r.add(
        age.cast(pl.Float64) != values["Age at Policy Start"],
        "Age at Policy Start",
        "fields.age",
        "Age at Policy Start must equal completed years from Date of Birth to Policy Start Date",
    )
    r.add(
        values["Revival Date"].is_not_null() != (values["Policy Status"] == STATUS_REVIVED),
        "Revival Date",
        "fields.state",
        "Revival Date is required for Policy Status 2 and must be empty otherwise",
    )
    return r.faults + r.group_warnings()


def dated_messages(frame: pl.DataFrame, valuation_date: date) -> list[str]:
    return [f.message for f in dated_findings(frame, valuation_date)]


def dated_findings(frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
    r = RowRules(frame, POLICY_TABLE, Stage.DATED, named=True)
    parsed = frame.select(
        dates(c, frame.schema[c]) for c in (*DATE_COLUMNS, *OPTIONAL_VALUE_COLUMNS)
    )
    start, since, revival = (
        parsed["Policy Start Date"],
        parsed["Status Date"],
        parsed["Revival Date"],
    )
    r.add(
        parsed["Valuation Date"] != valuation_date,
        "Valuation Date",
        "fields.dates",
        f"Valuation Date must equal the run's valuation date {valuation_date.isoformat()}",
    )
    r.add(
        (start > since) | (since > valuation_date),
        "Status Date",
        "fields.dates",
        "dates must satisfy Policy Start Date <= Status Date <= valuation date",
    )
    r.add(
        revival.is_not_null() & ((revival < since) | (revival > valuation_date)),
        "Revival Date",
        "fields.dates",
        "dates must satisfy Status Date <= Revival Date <= valuation date",
    )
    return r.faults


# Tables ---------------------------------------------------------------------------------


def keyed_frame(table: Table) -> pl.DataFrame:
    """A keyed table as a frame: a `key` column then one column per field."""
    return pl.DataFrame(
        {"key": [str(k) for k in table.axes[0].keys]}
        | {str(f): table.values[:, i] for i, f in enumerate(table.axes[1].keys)}
    )


def keyed_frames(tables: Mapping[str, Table]) -> dict[str, pl.DataFrame]:
    return {
        name: keyed_frame(tables[name])
        for name in (VARIANTS_TABLE, BONUS_RATES_TABLE, REGULATION_TABLE, FUND_MIX_TABLE)
    }


def bonus_scale(tables: Mapping[str, Table], field: str) -> Table:
    return tables[f"{BONUS_SCALES_TABLE}/{field}"]


def parameter(tables: Mapping[str, Table], name: str) -> float:
    """One value of the product's column of `product_parameters`."""
    if name not in tables["product_parameters"].axes[0].keys and name in PARAMETER_DEFAULTS:
        return PARAMETER_DEFAULTS[name]
    return read_parameter(tables, name)


def expected_return(mix: pl.DataFrame) -> float:
    """Expected annual return of the fund mix, gross of the investment expense."""
    return float((mix["weight"] * mix["expected_return"]).sum())


def equity_weight(mix: pl.DataFrame) -> float:
    return float(mix.filter(pl.col("is_equity") == 1)["weight"].sum())


def _year_frame(table: Table, field: str) -> pl.DataFrame:
    return pl.DataFrame({field: np.asarray(table.values, dtype=np.float64).ravel()})


def check_tables(tables: Mapping[str, Table]) -> list[str]:
    return [f.message for f in table_findings(tables)]


def _parameter_finding(name: str, message: str) -> Issue:
    return parameter_fault(name, message, message).findings[0]


def table_findings(tables: Mapping[str, Table]) -> list[Issue]:
    """Rules of the product and regulation tables, before any policy uses them."""
    frames = keyed_frames(tables)
    variants, rates = frames[VARIANTS_TABLE], frames[BONUS_RATES_TABLE]
    regulation, mix = frames[REGULATION_TABLE], frames[FUND_MIX_TABLE]
    messages = [
        *rule_findings(variants, features.VARIANT_FIELDS, VARIANTS_TABLE),
        *rule_findings(rates, features.BONUS_RATE_FIELDS, BONUS_RATES_TABLE),
        *rule_findings(regulation, features.REGULATION_FIELDS, REGULATION_TABLE),
        *rule_findings(mix, features.FUND_MIX_FIELDS, FUND_MIX_TABLE),
    ]
    derived = features.DERIVED_BONUS_RATE
    if derived.name in rates.columns:
        messages.extend(rule_findings(rates, (derived,), BONUS_RATES_TABLE))
    elif (rates["bonus_mode"] == 1).any():
        messages.append(
            table_fault(
                BONUS_RATES_TABLE,
                f"{BONUS_RATES_TABLE}: {derived.name} is required when bonus_mode is 1",
            )
        )
    for rule in features.BONUS_SCALE_FIELDS:
        frame = _year_frame(bonus_scale(tables, rule.name), rule.name)
        messages.extend(rule_findings(frame, (rule,), BONUS_SCALES_TABLE))
    for name, rules in (
        (GSV_SCALES_TABLE, features.GSV_SCALE_FIELDS),
        (DECLARED_RATES_TABLE, features.DECLARED_RATE_FIELDS),
    ):
        messages.extend(rule_findings(_year_frame(tables[name], rules[0].name), rules, name))
    if messages:
        return messages
    for frame, name, field in (
        (variants, VARIANTS_TABLE, "variant_id"),
        (regulation, REGULATION_TABLE, "regime_id"),
    ):
        if frame[field].is_duplicated().any():
            messages.append(table_fault(name, f"{name}: {field} must be unique"))
    if not set(variants["regime_id"].to_list()) <= set(regulation["regime_id"].to_list()):
        messages.append(
            table_fault(
                VARIANTS_TABLE, f"{VARIANTS_TABLE}: regime_id must exist in {REGULATION_TABLE}"
            )
        )
    if set(rates["key"]) != set(variants["key"]):
        messages.append(
            table_fault(
                BONUS_RATES_TABLE,
                f"{BONUS_RATES_TABLE}: keys must be exactly the Product Variants "
                f"of {VARIANTS_TABLE}",
            )
        )
    variant_ids = {int(v) for v in variants["variant_id"]}
    regime_ids = {int(v) for v in regulation["regime_id"]}
    for name, table, ids, owner in (
        (BONUS_SCALES_TABLE, bonus_scale(tables, "terminal_in_force"), variant_ids, "variant_id"),
        (BONUS_SCALES_TABLE, bonus_scale(tables, "terminal_paid_up"), variant_ids, "variant_id"),
        (DECLARED_RATES_TABLE, tables[DECLARED_RATES_TABLE], variant_ids, "variant_id"),
        (GSV_SCALES_TABLE, tables[GSV_SCALES_TABLE], regime_ids, "regime_id"),
    ):
        if {int(k) for k in table.axes[1].keys} != ids:
            source = VARIANTS_TABLE if owner == "variant_id" else REGULATION_TABLE
            message = f"{name}: keys must be exactly the {owner}s of {source}"
            if not any(item.message == message for item in messages):
                messages.append(table_fault(name, message))
    if messages:
        return messages
    messages.extend(_variant_findings(tables, variants))
    messages.extend(_regulation_findings(tables, regulation))
    messages.extend(_bonus_rule_findings(rates))
    messages.extend(_lapse_response_findings(tables))
    weights = float(mix["weight"].sum())
    if abs(weights - 1) > WEIGHT_TOLERANCE:
        messages.append(table_fault(FUND_MIX_TABLE, f"{FUND_MIX_TABLE}: weights must sum to 1"))
    for name in ("nh_capital_flat", "nh_capital_ratio", "nf_capital_flat", "nf_capital_ratio"):
        if parameter(tables, name) < 0:
            messages.append(
                _parameter_finding(name, f"product_parameters: {name} must be nonnegative")
            )
    if not 0 <= parameter(tables, "nsp_threshold") <= 1:
        messages.append(
            _parameter_finding(
                "nsp_threshold", "product_parameters: nsp_threshold must be between 0 and 1"
            )
        )
    if parameter(tables, "stress_capital_source") not in (0, 1):
        messages.append(
            _parameter_finding(
                "stress_capital_source", "product_parameters: stress_capital_source must be 0 or 1"
            )
        )
    net = expected_return(mix) - parameter(tables, "investment_expense")
    curves = tables[FUND_CURVES_TABLE]
    column = curves.axes[1].keys.index("par_fund_return")
    if (np.abs(np.asarray(curves.values)[:, column] - net) > RETURN_TOLERANCE).any():
        messages.append(
            table_fault(
                FUND_CURVES_TABLE,
                f"{FUND_CURVES_TABLE}: par_fund_return must equal the expected net return of "
                f"{FUND_MIX_TABLE} (sum of weight x expected_return less investment_expense) "
                "in every year",
            )
        )
    return messages


def _bonus_rule_messages(rates: pl.DataFrame) -> list[str]:
    return [f.message for f in _bonus_rule_findings(rates)]


def _bonus_rule_findings(rates: pl.DataFrame) -> list[Issue]:
    messages = []
    for row in rates.iter_rows(named=True):
        prefix = f"{BONUS_RATES_TABLE}: variant {row['key']}"
        if row["dynamic_bonus"] == 0:
            if row["dynamic_lapses"] == 1:
                messages.append(
                    table_fault(
                        BONUS_RATES_TABLE, f"{prefix}: dynamic_lapses requires dynamic_bonus"
                    )
                )
            continue
        floor, cap = row["rule_rate_floor"], row["rule_rate_cap"]
        if floor > cap:
            messages.append(
                table_fault(
                    BONUS_RATES_TABLE, f"{prefix}: rule_rate_floor must not exceed rule_rate_cap"
                )
            )
            continue
        step = row["rule_rate_step"]
        for field in ("rule_max_cut", "rule_max_rise"):
            # Rounding to the step must not carry a change past its limit.
            steps = row[field] / step if step > 0 else 0.0
            if abs(steps - round(steps)) > STEP_TOLERANCE * max(1.0, abs(steps)):
                messages.append(
                    table_fault(
                        BONUS_RATES_TABLE,
                        f"{prefix}: {field} must be a whole multiple of rule_rate_step",
                    )
                )
        fields = ("rate_be", "rate_be_derived") if row["bonus_mode"] == 1 else ("rate_be",)
        for field in fields:
            if not floor <= row[field] <= cap:
                messages.append(
                    table_fault(
                        BONUS_RATES_TABLE,
                        f"{prefix}: {field} must be between rule_rate_floor and rule_rate_cap",
                    )
                )
    return messages


def _lapse_response_messages(tables: Mapping[str, Table]) -> list[str]:
    return [f.message for f in _lapse_response_findings(tables)]


def _lapse_response_findings(tables: Mapping[str, Table]) -> list[Issue]:
    keys = tables["product_parameters"].axes[0].keys
    missing = [name for name in DYNAMIC_LAPSE_PARAMETERS if name not in keys]
    if missing:
        return [
            _parameter_finding(
                name, f"product_parameters: required variable {name!r} is missing or NA for {CODE}"
            )
            for name in missing
        ]
    cut, rise, floor, cap = (parameter(tables, name) for name in DYNAMIC_LAPSE_PARAMETERS)
    return [
        _parameter_finding(name, f"product_parameters: {name} {message}")
        for name, (valid, message) in zip(
            DYNAMIC_LAPSE_PARAMETERS,
            (
                (cut >= 0, "must be nonnegative"),
                (rise >= 0, "must be nonnegative"),
                (0 < floor <= 1, "must be greater than 0 and at most 1"),
                (cap >= 1, "must be at least 1"),
            ),
            strict=True,
        )
        if not valid
    ]


def _variant_messages(tables: Mapping[str, Table], variants: pl.DataFrame) -> list[str]:
    return [f.message for f in _variant_findings(tables, variants)]


def _variant_findings(tables: Mapping[str, Table], variants: pl.DataFrame) -> list[Issue]:
    messages = []
    in_force = bonus_scale(tables, "terminal_in_force")
    paid_up = bonus_scale(tables, "terminal_paid_up")
    years = in_force.axes[0].size
    for row in variants.iter_rows(named=True):  # over variants, never policies
        name = f"{VARIANTS_TABLE}: variant {row['key']}"
        if row["min_entry_age"] > row["max_entry_age"]:
            messages.append(
                table_fault(VARIANTS_TABLE, f"{name}: min_entry_age must not exceed max_entry_age")
            )
        if row["min_term"] > row["max_term"]:
            messages.append(
                table_fault(VARIANTS_TABLE, f"{name}: min_term must not exceed max_term")
            )
        limited = [row[f"limited_ppt_{k}"] for k in range(1, LIMITED_TERM_SLOTS + 1)]
        if any(term >= row["max_term"] for term in limited if term > 0):
            messages.append(
                table_fault(
                    VARIANTS_TABLE, f"{name}: a limited premium term must be below max_term"
                )
            )
        if years < row["max_term"]:
            messages.append(
                table_fault(
                    BONUS_SCALES_TABLE,
                    f"{BONUS_SCALES_TABLE}: the scales must cover every completed year up to "
                    f"max_term (variant {row['key']})",
                )
            )
        column = in_force.axes[1].keys.index(int(row["variant_id"]))
        early = int(row["terminal_bonus_first_year"]) - 1  # completed years 1 .. first - 1
        if (in_force.values[:early, column] != 0).any() or (
            paid_up.values[:early, column] != 0
        ).any():
            messages.append(
                table_fault(
                    BONUS_SCALES_TABLE,
                    f"{BONUS_SCALES_TABLE}: terminal rates must be nil below "
                    f"terminal_bonus_first_year (variant {row['key']})",
                )
            )
    return messages


def _regulation_messages(tables: Mapping[str, Table], regulation: pl.DataFrame) -> list[str]:
    return [f.message for f in _regulation_findings(tables, regulation)]


def _regulation_findings(tables: Mapping[str, Table], regulation: pl.DataFrame) -> list[Issue]:
    messages = []
    gsv_years = tables[GSV_SCALES_TABLE].axes[0].size
    for row in regulation.iter_rows(named=True):  # over regimes
        name = f"{REGULATION_TABLE}: regime {row['key']}"
        if row["death_multiple_age_2"] > row["death_multiple_age_3"]:
            messages.append(
                table_fault(
                    REGULATION_TABLE,
                    f"{name}: death-multiple band ages must satisfy "
                    "0 < death_multiple_age_2 <= death_multiple_age_3",
                )
            )
        share = row["policyholder_share"]
        if abs(row["shareholder_fraction"] - (1 - share) / share) > FRACTION_TOLERANCE:
            messages.append(
                table_fault(
                    REGULATION_TABLE,
                    f"{name}: shareholder_fraction must equal "
                    "(1 - policyholder_share) / policyholder_share",
                )
            )
        if gsv_years < row["gsv_prescribed_years"]:
            messages.append(
                table_fault(
                    GSV_SCALES_TABLE,
                    f"{GSV_SCALES_TABLE}: the scale must hold at least gsv_prescribed_years "
                    f"policy years (regime {row['key']})",
                )
            )
    return messages


# Policies against tables ----------------------------------------------------------------


def policy_terms(policies: pl.DataFrame, valuation_date: date) -> pl.DataFrame:
    """Numeric policy columns and the derived duration, gap and instalment counts."""
    start = dates("Policy Start Date", policies.schema["Policy Start Date"])
    frequency = numeric("Premium Frequency")
    return policies.select(
        pl.col("Policy Number"),
        pl.col("Product Variant").cast(pl.String).alias("variant"),
        numeric("Age at Policy Start").alias("age"),
        numeric("Policy Term (Years)").alias("term"),
        numeric("Premium Payment Term (Years)").alias("ppt"),
        frequency.alias("frequency"),
        numeric("Annualised Premium").alias("premium"),
        numeric("Sum Assured").alias("sum_assured"),
        numeric("Policy Status").alias("status"),
        numeric("Paid Up Sum Assured").alias("paid_up_sum_assured"),
        numeric("Premiums Paid To Date").alias("paid"),
        numeric("Instalments Paid").alias("instalments"),
        numeric("Vested Reversionary Bonus").alias("vested"),
        numeric("Opening Asset Share").alias("asset_share"),
        whole_months(start, valuation_date).alias("duration"),
        dates("Status Date", policies.schema["Status Date"]).alias("status_date"),
        dates("Revival Date", policies.schema["Revival Date"]).alias("revival_date"),
    ).with_columns(
        (12 / pl.col("frequency")).alias("gap"),
        (pl.col("frequency") * pl.col("ppt")).alias("payable"),
    )


def _close(actual: pl.Expr, expected: pl.Expr) -> pl.Expr:
    return (actual - expected).abs() <= expected.abs() * AMOUNT_RELATIVE + AMOUNT_ABSOLUTE


def check_policies_against_tables(
    policies: pl.DataFrame, tables: Mapping[str, Table], valuation_date: date
) -> list[str]:
    return [f.message for f in policies_against_tables_findings(policies, tables, valuation_date)]


def policies_against_tables_findings(
    policies: pl.DataFrame, tables: Mapping[str, Table], valuation_date: date
) -> list[Issue]:
    """Eligibility and status rules: policy rows joined to their variant and regime."""
    table = POLICY_TABLE
    frames = keyed_frames(tables)
    variants, regulation = frames[VARIANTS_TABLE], frames[REGULATION_TABLE]
    terms = policy_terms(policies, valuation_date)
    r = RowRules(policies, table, Stage.BASIS, named=True)
    lookups = tuple(
        ("Distribution Channel", name, 1, "channel not in")
        for name in ("lapse_rates_par", "commissions_par")
        if name in tables
    )
    r.faults.extend(key_faults(policies, tables, table, lookups))
    r.add(
        ~terms["variant"].is_in(variants["key"].implode()),
        "Product Variant",
        "basis.unknown_key",
        f"Product Variant must exist in {VARIANTS_TABLE} (exact match)",
    )
    if r.faults:
        return r.faults
    r.stage = Stage.BASIS + 1
    joined = terms.join(
        variants.rename({"key": "variant"}), on="variant", how="left", maintain_order="left"
    ).join(regulation.drop("key"), on="regime_id", how="left", maintain_order="left")
    modal = pl.lit(0.0)
    minimum = pl.lit(0.0)
    for frequency, mode in MODES.items():
        modal = (
            pl.when(pl.col("frequency") == frequency)
            .then(pl.col(f"modal_factor_{mode}"))
            .otherwise(modal)
        )
        minimum = (
            pl.when(pl.col("frequency") == frequency)
            .then(pl.col(f"min_premium_{mode}"))
            .otherwise(minimum)
        )
    limited = pl.any_horizontal(
        (pl.col(f"limited_ppt_{k}") == pl.col("ppt")) & (pl.col("ppt") > 0)
        for k in range(1, LIMITED_TERM_SLOTS + 1)
    )
    due = pl.min_horizontal((pl.col("duration") / pl.col("gap")).ceil(), pl.col("payable"))
    instalment = pl.col("premium") * modal / pl.col("frequency")
    paid_up = pl.col("status") == STATUS_PAID_UP
    revived = pl.col("status") == STATUS_REVIVED
    revival_limit = pl.col("status_date").dt.offset_by(
        (pl.col("revival_years").cast(pl.Int64) * 12).cast(pl.String) + "mo"
    )
    rules = (
        (
            "Age at Policy Start",
            "fields.eligibility",
            "Age at Policy Start must lie within the variant's entry ages "
            "(min_entry_age to max_entry_age)",
            (pl.col("age") < pl.col("min_entry_age")) | (pl.col("age") > pl.col("max_entry_age")),
        ),
        (
            "Age at Policy Start",
            "fields.eligibility",
            "Age at Policy Start plus Policy Term (Years) must not exceed the variant's "
            "max_maturity_age",
            pl.col("age") + pl.col("term") > pl.col("max_maturity_age"),
        ),
        (
            "Policy Term (Years)",
            "fields.eligibility",
            "Policy Term (Years) must lie within the variant's terms (min_term to max_term)",
            (pl.col("term") < pl.col("min_term")) | (pl.col("term") > pl.col("max_term")),
        ),
        (
            "Premium Payment Term (Years)",
            "fields.eligibility",
            "Premium Payment Term (Years) must equal the term or a limited term the variant "
            "offers below it",
            ~((pl.col("ppt") == pl.col("term")) | (limited & (pl.col("ppt") < pl.col("term")))),
        ),
        (
            "Sum Assured",
            "fields.eligibility",
            "Sum Assured must be at least the variant's min_sum_assured",
            pl.col("sum_assured") < pl.col("min_sum_assured"),
        ),
        (
            "Annualised Premium",
            "fields.eligibility",
            "Annualised Premium must be at least the variant's minimum for the premium mode",
            pl.col("premium") < minimum,
        ),
        (
            "Premiums Paid To Date",
            "fields.premiums_paid",
            "Premiums Paid To Date must equal Instalments Paid x instalment "
            "(Annualised Premium x modal factor / Premium Frequency)",
            ~_close(pl.col("paid"), pl.col("instalments") * instalment),
        ),
        (
            "Instalments Paid",
            "fields.premiums_paid",
            "Instalments Paid must equal the instalments due to date for Policy Status 0 "
            "and 2, and be fewer for Policy Status 1",
            pl.when(paid_up)
            .then(pl.col("instalments") >= due)
            .otherwise(pl.col("instalments") != due),
        ),
        (
            "Instalments Paid",
            "fields.paid_up",
            "a paid-up policy (Policy Status 1) must have paid the regime's paid_up_years "
            "of premiums",
            paid_up & (pl.col("instalments") < pl.col("paid_up_years") * pl.col("frequency")),
        ),
        (
            "Paid Up Sum Assured",
            "fields.paid_up",
            "Paid Up Sum Assured must equal Sum Assured x Instalments Paid / instalments "
            "payable for Policy Status 1 and be 0 otherwise",
            pl.when(paid_up)
            .then(
                ~_close(
                    pl.col("paid_up_sum_assured"),
                    pl.col("sum_assured") * pl.col("instalments") / pl.col("payable"),
                )
            )
            .otherwise(pl.col("paid_up_sum_assured") != 0),
        ),
        (
            "Revival Date",
            "fields.dates",
            "a revived policy (Policy Status 2) must be revived within the regime's "
            "revival_years of its Status Date",
            revived & (pl.col("revival_date") > revival_limit),
        ),
        (
            "Vested Reversionary Bonus",
            "fields.state",
            "a policy at duration 0 carries no Vested Reversionary Bonus or Opening Asset Share",
            (pl.col("duration") == 0) & (pl.col("vested") != 0),
        ),
        (
            "Opening Asset Share",
            "fields.state",
            "a policy at duration 0 carries no Vested Reversionary Bonus or Opening Asset Share",
            (pl.col("duration") == 0) & (pl.col("asset_share") != 0),
        ),
    )
    failing = joined.select(rule.alias(str(i)) for i, (_, _, _, rule) in enumerate(rules))
    for i, (column, code, text, _) in enumerate(rules):
        r.add(failing[str(i)], column, code, text)
    return r.faults
