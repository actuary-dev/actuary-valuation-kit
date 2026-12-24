"""Unit-linked validation: policy rows, fund holdings, product tables and regulatory caps.

`UnitLinkedPolicyValidator` checks the raw policy and holdings rows (no tables needed).
`check_tables` and `check_policies_against_tables` need the run's loaded tables and are
called by the model-point adapter; both return messages that the caller raises together.
"""

from collections.abc import Callable, Mapping
from dataclasses import replace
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
    row_finding,
)
from avk.model.data import Table
from avk.products.authoring import age_faults, ambiguous, blank_text, key_faults
from avk.products.horizon import maturity
from avk.products.unit_linked import features
from avk.products.unit_linked.bindings import (
    ASSET_CLASSES,
    CAPS_TABLE,
    CODE,
    DISC_CAPS_TABLE,
    FUNDS_TABLE,
    GENDER_CODES,
    HOLDINGS_TABLE,
    MAX_FUND_SLOTS,
    POLICY_TABLE,
    PREMIUM_FREQUENCIES,
    RIY_CAPS_TABLE,
    SCALES_TABLE,
    SMOKER_CODES,
    STATUS_ACTIVE,
    STATUS_DPF,
    STATUS_RPU,
    STRATEGIES_TABLE,
    STRATEGY_COLUMN,
    TOPUP_POLICY_FIELDS,
    TOPUP_UNITS,
    VARIANTS_TABLE,
)
from avk.products.unit_linked.features import rule_findings, table_fault
from avk.products.unit_linked.strategies import strategy_findings
from avk.runtime.errors import keep_first_stage

ALLOCATION_TOLERANCE = 1e-9
WEIGHT_TOLERANCE = 1e-12

POLICY_DATES = ("Policy Start Date", "Valuation Date", "Date of Birth", "Status Date")
POLICY_LAST_PREMIUM = "Date Of Last Premium Paid"
POLICY_HISTORY = (
    "Paid Up Sum Assured",
    "Premiums Paid To Date",
    "Instalments Paid",
    "Premium Allocation Charges To Date",
    "Policy Administration Charges To Date",
    "Mortality Charges To Date",
    "Guarantee Charges To Date",
    "Loyalty Additions To Date",
    "Partial Withdrawals To Date",
    "Withdrawals Current Policy Year",
    "Withdrawals Previous Policy Year",
    "Fund Value Sum Current Policy Year",
    "Discontinuance Charge Paid",
)
POLICY_NUMBERS = (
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
    *POLICY_HISTORY,
    "Issue Cohort",
    "Profitability Group",
    "Transition Approach",
)
POLICY_TEXT = (
    "Policy Number",
    "Product Code",
    "Product Variant",
    "Currency",
    "Gender",
    "Smoking Status",
    "Portfolio",
    "Measurement Model",
    "Legal Entity",
)
POLICY_COLUMNS = (
    "Policy Number",
    "Product Code",
    "Product Variant",
    "Valuation Date",
    "Policy Start Date",
    "Policy Term (Years)",
    "Premium Payment Term (Years)",
    "Premium Frequency",
    "Annualised Premium",
    "Sum Assured",
    "Distribution Channel",
    "Currency",
    "Date of Birth",
    "Age at Policy Start",
    "Gender",
    "Smoking Status",
    "Underwriting Class",
    "EMR",
    "Flat Extra",
    "Flat Extra Term (Years)",
    "Policy Status",
    "Status Date",
    "Paid Up Sum Assured",
    "Date Of Last Premium Paid",
    *POLICY_HISTORY[1:],
    "Portfolio",
    "Issue Cohort",
    "Profitability Group",
    "Transition Approach",
    "Measurement Model",
    "Legal Entity",
)
# Integers among the numeric policy columns, and the code columns with their values.
POLICY_INTEGERS = (
    "Policy Term (Years)",
    "Premium Payment Term (Years)",
    "Distribution Channel",
    "Age at Policy Start",
    "Underwriting Class",
    "Flat Extra Term (Years)",
    "Instalments Paid",
    "Issue Cohort",
)
POLICY_CODES = {
    "Premium Frequency": PREMIUM_FREQUENCIES,
    "Policy Status": (STATUS_ACTIVE, STATUS_DPF, STATUS_RPU),
    "Profitability Group": (0, 1, 2),
    "Transition Approach": (0, 1, 2),
}
MEASUREMENT_MODELS = ("VFA", "GMM")

HOLDING_NUMBERS = (
    "Units",
    "Premium Allocation",
    "Premiums Allocated To Fund",
    "Units Allocated To Date",
    "Units Cancelled To Date",
    "Switches In To Date",
    "Switches Out To Date",
    "Guaranteed Unit Price",
)
HOLDING_COLUMNS = (
    "Policy Number",
    "Product Code",
    "Fund Code",
    "Valuation Date",
    "Units",
    "Premium Allocation",
    "Fund Entry Date",
    *HOLDING_NUMBERS[2:],
)

# One Currency per run, checked over the whole book (`SingleValueRule`), never per batch.
CURRENCY_REMEDY = "Split the book by Currency and value each currency in its own run"


class RowRules:
    """Collect failures on the original rows, even after a companion has been filtered."""

    def __init__(
        self,
        frame: pl.DataFrame,
        table: str,
        stage: int,
        *,
        named: bool = False,
        identifier: str = "Policy Number",
    ) -> None:
        self.frame = frame
        self.table = table
        self.stage = stage
        self.named = named
        self.identifier = identifier
        self.faults: list[Issue] = []

    def add(
        self,
        mask: pl.Series | pl.Expr,
        column: str,
        code: str,
        rule: str,
        accepted: str | None = None,
        *,
        message: str | None = None,
    ) -> None:
        if isinstance(mask, pl.Expr):
            mask = self.frame.select(mask).to_series()
        if not mask.any():
            return
        template = message or f"{self.table}: {rule}"
        if self.named and message is None:
            template += " ({count} policy(ies): {ids})"
        item = row_finding(
            "error",
            code,
            template,
            self.frame,
            mask,
            table=self.table,
            column=column,
            identifier=self.identifier,
            accepted=accepted or rule,
            action=f"Correct {column} to satisfy the rule",
            stage=self.stage,
        )
        # Match row_finding's rendering of integral floats in a CSV extract.
        if column in POLICY_NUMBERS and self.frame.schema.get(column) == pl.String:
            item = replace(
                item,
                sample=tuple(
                    replace(place, observed=place.observed.removesuffix(".0"))
                    if place.observed and place.observed.removesuffix(".0").lstrip("-").isdigit()
                    else place
                    for place in item.sample
                ),
            )
        if self.table == HOLDINGS_TABLE and SOURCE_ROW in self.frame.columns:
            item = replace(
                item,
                sample=tuple(
                    replace(place, row=int(self.frame[SOURCE_ROW][int(place.row or 1) - 1]))
                    for place in item.sample
                ),
            )
        self.faults.append(item)

    def blanks(self, columns: tuple[str, ...]) -> None:
        for c in columns:
            missing = (
                blank_text(self.frame[c])
                if c
                in (
                    "Policy Number",
                    "Fund Code",
                    "Product Variant",
                    "Currency",
                )
                else self.frame[c].is_null()
            )
            self.add(
                missing,
                c,
                "policy.missing_id" if c == "Policy Number" else "value.missing",
                f"missing value(s) in {[c]}",
                "a nonblank value",
            )

    def group_warnings(self) -> list[Issue]:
        warnings = []
        for column in ("Portfolio", "Legal Entity"):
            cells = self.frame[column]
            empty = cells.is_not_null() & blank_text(cells)
            if empty.any():
                warnings.append(
                    row_finding(
                        "warning",
                        "value.missing",
                        f"{self.table}: {column} is blank in {{count}} row(s)",
                        self.frame,
                        empty,
                        table=self.table,
                        column=column,
                        accepted="a group label or a confirmed blank",
                        action="Confirm the blank label or supply the grouping field",
                        stage=Stage.BLANK,
                    )
                )
        return warnings

    def formats(
        self,
        numbers: tuple[str, ...],
        date_columns: tuple[str, ...],
        optional: tuple[tuple[str, bool], ...] = (),
    ) -> pl.DataFrame:
        frame = self.frame
        extras = {c: i for c, i in optional if c in frame.columns}
        grouped: dict[str, pl.Series] = {}
        columns = (*numbers, *extras)
        for c in columns:
            grouping = ambiguous(frame, c)
            if grouping is not None and grouping.any():
                grouped[c] = grouping
                self.add(
                    grouping,
                    c,
                    "value.ambiguous_grouping",
                    f"column '{c}' has ambiguous digit grouping",
                    "digits without separators or comma thousands groups",
                )
        # Never turn an ambiguous amount into a contribution to a holding total.
        readable = frame
        if grouped:
            readable = frame.with_columns(
                pl.when(mask).then(None).otherwise(pl.col(c)).alias(c)
                for c, mask in grouped.items()
            )
        parsed = readable.select(
            *(numeric(c) for c in columns), *(dates(c, frame.schema[c]) for c in date_columns)
        )
        for c in numbers:
            self.add(
                ~parsed[c].is_finite().fill_null(False) & readable[c].is_not_null(),
                c,
                "value.not_numeric",
                f"non-numeric or non-finite value(s) in {[c]}",
                "a finite number",
            )
        for c, integer in extras.items():
            values = parsed[c]
            bad = (
                ~values.is_finite().fill_null(False)
                | (values < 0)
                | (frame.schema[c] == pl.Boolean)
            )
            if integer:
                bad = bad | (values != values.floor()) | (values > 2**53 - 1)
            kind = "integer" if integer else "number"
            self.add(
                bad & ~grouped[c] if c in grouped else bad,
                c,
                "value.not_whole" if integer else "value.out_of_range",
                f"{c} must be a finite nonnegative {kind}",
            )
        for c in date_columns:
            self.add(
                parsed[c].is_null() & frame[c].is_not_null(),
                c,
                "value.unparseable_date",
                f"unparseable date(s) in {[c]}",
                "a date such as YYYY-MM-DD",
            )
        return parsed

    def domains(
        self,
        values: pl.DataFrame,
        code: str,
        labels: Mapping[str, tuple[str, ...]],
        integers: tuple[str, ...],
        codes: Mapping[str, tuple[int, ...]],
        amounts: tuple[str, ...],
        duplicate: str,
        *,
        named: bool = False,
    ) -> None:
        self.stage = Stage.ROW
        self.add(
            ~self.frame["Policy Number"].is_first_distinct(),
            "Policy Number",
            "policy.duplicate_id",
            duplicate,
            "a unique policy number",
        )
        self.add(
            self.frame["Product Code"].cast(pl.String) != code,
            "Product Code",
            "policy.product_mismatch",
            f"Product Code must be {code}",
            code,
        )
        self.named = named
        for c, allowed in labels.items():
            self.add(
                ~self.frame[c].cast(pl.String).is_in(allowed),
                c,
                "value.not_accepted",
                f"{c} must be one of {list(allowed)}",
            )
        for c in integers:
            x = values[c]
            self.add(
                (x != x.floor()) | (x < 0),
                c,
                "value.not_whole",
                f"{c} must be a nonnegative integer",
                "a nonnegative whole number",
            )
            if c in ("Underwriting Class", "Issue Cohort"):
                continue
            # Term fields also supply months and at most twelve instalments a year.
            scaled = x * 12 if c.endswith("(Years)") else x
            self.add(
                scaled >= 2**63,
                c,
                "value.out_of_range",
                f"{c} exceeds the model point integer range",
                "a value whose derived fields fit signed 64-bit integers",
            )
        for c, options in codes.items():
            self.add(
                ~values[c].is_in([float(a) for a in options]),
                c,
                "value.not_accepted",
                f"{c} must be one of {list(options)}",
            )
        for c in amounts:
            self.add(
                values[c] < 0,
                c,
                "value.out_of_range",
                "a nonnegative amount",
                message=f"{self.table}: amounts must be nonnegative: {[c]}",
            )


SOURCE_ROW = "__holding_data_row"


def structure(frame: pl.DataFrame, columns: tuple[str, ...], table: str) -> list[Issue]:
    if frame.is_empty() and table != HOLDINGS_TABLE:
        return [
            Issue(
                "error",
                f"{table}: has no policies",
                "policy.empty",
                table=table,
                count=0,
                total=0,
                accepted="at least one policy",
                action="Supply policies",
                stage=Stage.STRUCTURE,
            )
        ]
    return [
        row_finding(
            "error",
            "policy.missing_column",
            f"{table}: missing required column(s) {[c]}",
            frame,
            pl.repeat(True, frame.height, eager=True),
            table=table,
            column=c,
            accepted="a required column",
            action=f"Add {c}",
            stage=Stage.STRUCTURE,
        )
        for c in columns
        if c not in frame.columns
    ]


def optional_numbers(
    frame: pl.DataFrame, columns: tuple[tuple[str, bool], ...], table: str
) -> list[str]:
    rules = RowRules(frame, table, Stage.FORMAT)
    rules.formats((), (), columns)
    return [f.message for f in rules.faults]


DATE_ORDER = "dates must satisfy Policy Start Date <= Status Date <= valuation date"


def months_elapsed(start: pl.Expr, valuation: date) -> pl.Expr:
    """Policy month at the valuation date, as Term's `Duration_in_Months`."""
    return ((valuation.year - start.dt.year()) * 12 + valuation.month - start.dt.month() + 1).cast(
        pl.Int64
    )


class UnitLinkedPolicyValidator(PolicyValidator):
    def final_steps(self, points: pl.DataFrame, tables: Mapping[str, Table]) -> pl.Series:
        # lockin_due releases DPF by maturity. Revival exits run only while live.
        term = maturity(points).clip(lower_bound=1)
        release = (points["V_lock_in_months"] - points["Duration_in_Months"]).clip(lower_bound=1)
        return points.select(
            pl.when(pl.col("Policy_Status") == 1)
            .then(pl.min_horizontal(term.alias("term"), release.alias("release")))
            .when(pl.col("V_settlement_on") == 1)
            .then(_settlement_end())
            .otherwise(term)
            .cast(pl.Int64)
        ).to_series()

    maturity_stage = Stage.AFTER_DATES
    maturity_rule = MaturityRule("Policy Start Date", "Policy Term (Years)")

    def __init__(self, code: str = CODE, *, recognition: bool = False) -> None:
        self.code = code
        self.recognition = recognition

    def book_rules(self) -> tuple[BookRule, ...]:
        """One Currency per run, over the whole book rather than one validated batch."""
        return (SingleValueRule(POLICY_TABLE, "Currency", CURRENCY_REMEDY),)

    day_first_dates = (*POLICY_DATES, POLICY_LAST_PREMIUM)

    def duplicate_template(self) -> str:
        return f"{POLICY_TABLE}: duplicate Policy Number"

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        return self.policy_findings(frame)

    def validate_at(self, frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
        issues = super().validate_at(frame, valuation_date)
        if any(i.severity == "error" and i.stage < Stage.DATED for i in issues):
            return issues
        r = RowRules(frame, POLICY_TABLE, Stage.DATED)
        valuation = dates("Valuation Date", frame.schema["Valuation Date"])
        start = dates("Policy Start Date", frame.schema["Policy Start Date"])
        status = dates("Status Date", frame.schema["Status Date"])
        r.add(
            valuation != valuation_date,
            "Valuation Date",
            "fields.dates",
            f"Valuation Date must equal the run's valuation date {valuation_date.isoformat()}",
        )
        if self.recognition:
            r.add(
                (months_elapsed(start, valuation_date) != 0) | (status != start),
                "Policy Start Date",
                "fields.dates",
                "invalid recognition snapshot dates",
                "start in the next month and status on the start date",
            )
        else:
            r.add(status > valuation_date, "Status Date", "fields.dates", DATE_ORDER)
        return keep_first_stage(issues + r.faults)

    def _policy_messages(self, frame: pl.DataFrame) -> list[str]:
        return [f.message for f in self.policy_findings(frame)]

    def policy_findings(self, frame: pl.DataFrame) -> list[Issue]:
        if missing := structure(frame, POLICY_COLUMNS, POLICY_TABLE):
            return missing
        r = RowRules(frame, POLICY_TABLE, Stage.BLANK)
        r.blanks(POLICY_COLUMNS)
        if r.faults:
            return r.faults + r.group_warnings()
        r.stage = Stage.FORMAT
        optional = tuple((c, i) for _, c, i in TOPUP_POLICY_FIELDS) + ((STRATEGY_COLUMN, True),)
        values = r.formats(POLICY_NUMBERS, self.day_first_dates, optional)
        if r.faults:
            return r.faults + r.group_warnings()
        amounts = tuple(
            c for c in POLICY_NUMBERS if c not in POLICY_INTEGERS and c not in POLICY_CODES
        )
        r.domains(
            values,
            self.code,
            {
                "Gender": tuple(GENDER_CODES),
                "Smoking Status": tuple(SMOKER_CODES),
                "Measurement Model": MEASUREMENT_MODELS,
            },
            POLICY_INTEGERS,
            POLICY_CODES,
            amounts,
            "duplicate Policy Number",
        )
        if r.faults:
            return r.faults + r.group_warnings()
        r.stage = Stage.CROSS
        term = values["Policy Term (Years)"]
        ppt = values["Premium Payment Term (Years)"]
        r.add(
            term <= 0,
            "Policy Term (Years)",
            "value.out_of_range",
            "Policy Term (Years) must be positive",
        )
        r.add(
            (values["Premium Frequency"] == 0) != (ppt == 0),
            "Premium Frequency",
            "fields.single_premium",
            "Premium Frequency 0 (single premium) if and only if Premium Payment Term (Years) is 0",
        )
        r.add(
            ppt > term,
            "Premium Payment Term (Years)",
            "fields.payment_term",
            "Premium Payment Term (Years) cannot exceed the term",
        )
        r.add(values["EMR"] <= 0, "EMR", "value.out_of_range", "EMR must be positive")
        r.add(
            (values["Paid Up Sum Assured"] > 0) != (values["Policy Status"] == STATUS_RPU),
            "Paid Up Sum Assured",
            "fields.paid_up",
            "Paid Up Sum Assured > 0 if and only if Policy Status is 2",
        )
        start, birth = values["Policy Start Date"], values["Date of Birth"]
        r.add(values["Status Date"] < start, "Status Date", "fields.dates", DATE_ORDER)
        completed = (
            start.dt.year()
            - birth.dt.year()
            - (
                (start.dt.month() < birth.dt.month())
                | ((start.dt.month() == birth.dt.month()) & (start.dt.day() < birth.dt.day()))
            ).cast(pl.Int32)
        )
        r.add(
            completed.cast(pl.Float64) != values["Age at Policy Start"],
            "Age at Policy Start",
            "fields.age",
            "Age at Policy Start must equal completed years from Date of Birth "
            "to Policy Start Date",
        )
        return r.faults + r.group_warnings()

    def validate_companions(
        self, policies: pl.DataFrame, companions: Mapping[str, pl.DataFrame], valuation_date: date
    ) -> list[Issue]:
        holdings = companions[HOLDINGS_TABLE]
        if any(c not in holdings.columns for c in HOLDING_COLUMNS):
            # Block preparation. companion_orphans supplies the whole table's count and sample.
            return [
                replace(f, stage=Stage.COMPANION, count=None, total=None, sample=())
                for f in structure(holdings, HOLDING_COLUMNS, HOLDINGS_TABLE)
            ]
        return holding_findings(
            policies, companions[HOLDINGS_TABLE], valuation_date, recognition=self.recognition
        )

    def companion_orphans(
        self, known: Callable[[pl.Series], pl.Series], companions: Mapping[str, pl.DataFrame]
    ) -> list[Issue]:
        holdings = companions[HOLDINGS_TABLE]
        # The companion is read once but seen by every batch. Count its columns once.
        if missing := structure(holdings, HOLDING_COLUMNS, HOLDINGS_TABLE):
            return [replace(f, stage=Stage.COMPANION) for f in missing]
        ids = holdings["Policy Number"]
        orphan = ~known(ids) & ~blank_text(ids)
        count = ids.filter(orphan).n_unique()
        r = RowRules(holdings, HOLDINGS_TABLE, Stage.COMPANION)
        r.add(
            blank_text(ids),
            "Policy Number",
            "policy.missing_id",
            "missing value(s) in ['Policy Number']",
            "a policy number in the book",
        )
        r.add(
            orphan,
            "Policy Number",
            "companion.orphan",
            f"{{count}} holding row(s) for {count} Policy Number(s) absent from {POLICY_TABLE}",
            "a policy number in the book",
        )
        return r.faults


def holding_messages(
    policies: pl.DataFrame,
    holdings: pl.DataFrame,
    valuation_date: date,
    *,
    recognition: bool = False,
) -> list[str]:
    return [
        f.message
        for f in holding_findings(policies, holdings, valuation_date, recognition=recognition)
    ]


def holding_findings(
    policies: pl.DataFrame,
    holdings: pl.DataFrame,
    valuation_date: date,
    *,
    recognition: bool = False,
) -> list[Issue]:
    table = HOLDINGS_TABLE
    if missing := structure(holdings, HOLDING_COLUMNS, table):
        return [replace(f, stage=Stage.COMPANION) for f in missing]
    ids = policies["Policy Number"].cast(pl.String)
    if SOURCE_ROW not in holdings.columns:
        holdings = holdings.with_row_index(SOURCE_ROW, offset=1)
    rows = holdings.with_columns(pl.col("Policy Number").cast(pl.String)).filter(
        pl.col("Policy Number").is_in(ids.implode())
    )
    r = RowRules(rows, table, Stage.COMPANION_BLANK)
    r.blanks(HOLDING_COLUMNS)
    if r.faults:
        return [replace(f, total=holdings.height) for f in r.faults]
    r.stage = Stage.COMPANION_FORMAT
    parsed = r.formats(
        HOLDING_NUMBERS, ("Valuation Date", "Fund Entry Date"), ((TOPUP_UNITS, False),)
    )
    if r.faults:
        return [replace(f, total=holdings.height) for f in r.faults]
    r.stage = Stage.COMPANION_DOMAIN
    values = rows.with_columns(parsed.get_columns())
    r.add(
        values.select("Policy Number", "Fund Code").is_duplicated(),
        "Fund Code",
        "companion.duplicate",
        "Policy Number + Fund Code must be unique",
    )
    for c in HOLDING_NUMBERS:
        r.add(
            values[c] < 0,
            c,
            "value.out_of_range",
            f"values must be nonnegative: {[c]}",
            "a nonnegative number",
        )
    if TOPUP_UNITS in rows.columns:
        r.add(
            values[TOPUP_UNITS] > values["Units"],
            TOPUP_UNITS,
            "companion.mismatch",
            f"{TOPUP_UNITS} cannot exceed Units",
        )
    r.add(
        values["Premium Allocation"] > 1,
        "Premium Allocation",
        "value.out_of_range",
        "Premium Allocation must lie in [0, 1]",
    )
    if not recognition:
        r.add(
            values["Fund Entry Date"] > valuation_date,
            "Fund Entry Date",
            "fields.dates",
            "Fund Entry Date cannot follow the valuation date",
        )
    keys = policies.select(
        pl.col("Policy Number").cast(pl.String),
        pl.col("Product Code").cast(pl.String).alias("policy_code"),
        dates("Valuation Date", policies.schema["Valuation Date"]).alias("policy_date"),
        dates("Policy Start Date", policies.schema["Policy Start Date"]).alias("start"),
        numeric("Policy Status").alias("status"),
        numeric("Premium Payment Term (Years)").alias("ppt"),
        months_elapsed(
            dates("Policy Start Date", policies.schema["Policy Start Date"]), valuation_date
        ).alias("month"),
        numeric("Premiums Paid To Date").alias("paid"),
    )
    joined = values.join(
        keys.unique("Policy Number"), on="Policy Number", how="left", maintain_order="left"
    )
    if recognition:
        r.add(
            joined["Fund Entry Date"] != joined["start"],
            "Fund Entry Date",
            "companion.mismatch",
            "Fund Entry Date must equal Policy Start Date at recognition",
        )
    for c, k in (("Product Code", "policy_code"), ("Valuation Date", "policy_date")):
        r.add(
            joined[c].cast(pl.String) != joined[k].cast(pl.String),
            c,
            "companion.mismatch",
            f"Product Code and Valuation Date must equal the policy's in {POLICY_TABLE}",
        )
    if TOPUP_UNITS in rows.columns:
        r.add(
            (joined["status"] == STATUS_DPF) & (joined[TOPUP_UNITS] != 0),
            TOPUP_UNITS,
            "companion.mismatch",
            f"DPF holdings must have zero {TOPUP_UNITS}",
        )
    totals = joined.group_by("Policy Number").agg(
        *(
            pl.when(pl.col(column).is_finite().fill_null(False).all())
            .then(pl.col(column).sum())
            .alias(name)
            for column, name in (
                ("Premium Allocation", "allocation"),
                ("Premiums Allocated To Fund", "allocated"),
            )
        ),
        pl.len().alias("holdings"),
    )
    summary = keys.join(totals, on="Policy Number", how="left", maintain_order="left")
    p = RowRules(policies, POLICY_TABLE, Stage.COMPANION_DOMAIN)
    p.add(
        summary["holdings"].is_null(),
        "Policy Number",
        "companion.missing_row",
        "at least one holding per policy",
        message=f"{table}: {{count}} policy(ies) hold no fund",
    )
    p.add(
        summary["allocated"] > summary["paid"] * (1 + 1e-12) + 1e-9,
        "Premiums Paid To Date",
        "companion.mismatch",
        f"Premiums Paid To Date must be at least the sum of Premiums Allocated To Fund in {table}",
    )
    paying = (summary["status"] == STATUS_ACTIVE) & (
        recognition | ((summary["ppt"] > 0) & (summary["month"] <= summary["ppt"] * 12))
    )
    p.add(
        paying & ((summary["allocation"] - 1).abs() > ALLOCATION_TOLERANCE),
        "Policy Number",
        "companion.mismatch",
        "allocations summing to one",
        message=f"{table}: allocations of a premium-paying policy must sum to 1",
    )
    return [replace(f, total=holdings.height) for f in r.faults] + p.faults


def _keyed(table: Table) -> pl.DataFrame:
    return pl.DataFrame(
        {"key": list(table.axes[0].keys)}
        | {str(f): table.values[:, i] for i, f in enumerate(table.axes[1].keys)}
    )


def keyed_frames(tables: Mapping[str, Table]) -> dict[str, pl.DataFrame]:
    """The three keyed tables as frames: a key column then one column per field."""
    return {name: _keyed(tables[name]) for name in (FUNDS_TABLE, VARIANTS_TABLE, CAPS_TABLE)}


def year_table(tables: Mapping[str, Table], logical: str, field: str) -> Table:
    return tables[f"{logical}/{field}"]


def _year_columns(table: Table, key: int) -> np.ndarray:
    return table.values[:, table.axes[1].keys.index(key)]


def check_tables(tables: Mapping[str, Table]) -> list[str]:
    return [f.message for f in table_findings(tables)]


def table_findings(tables: Mapping[str, Table]) -> list[Issue]:
    """Rules of the product and regulation tables, before any policy uses them."""
    frames = keyed_frames(tables)
    funds, variants, caps = frames[FUNDS_TABLE], frames[VARIANTS_TABLE], frames[CAPS_TABLE]
    messages = [
        *rule_findings(funds, features.FUND_FIELDS, FUNDS_TABLE),
        *rule_findings(variants, features.VARIANT_FIELDS, VARIANTS_TABLE),
        *rule_findings(caps, features.CAP_FIELDS, CAPS_TABLE),
        *strategy_findings(tables),
    ]
    for logical, rules in (
        (SCALES_TABLE, features.SCALE_FIELDS),
        (DISC_CAPS_TABLE, features.DISC_CAP_FIELDS),
    ):
        frame = pl.DataFrame(
            {r.name: year_table(tables, logical, r.name).values.ravel() for r in rules}
        )
        messages.extend(rule_findings(frame, rules, logical))
    riy = pl.DataFrame({"riy_max": tables[RIY_CAPS_TABLE].values.ravel()})
    messages.extend(rule_findings(riy, features.RIY_FIELDS, RIY_CAPS_TABLE))
    if messages:
        return messages
    weights = funds.select(f"w_{a}" for a in ASSET_CLASSES).to_numpy().sum(axis=1)
    if (np.abs(weights - 1) > WEIGHT_TOLERANCE).any():
        messages.append(
            table_fault(FUNDS_TABLE, f"{FUNDS_TABLE}: asset weights of a fund must sum to 1")
        )
    dpf = funds.filter(pl.col("is_dpf") == 1)
    if dpf.height != 1 or (dpf["selectable"] != 0).any():
        messages.append(
            table_fault(
                FUNDS_TABLE, f"{FUNDS_TABLE}: exactly one fund has is_dpf 1 and it has selectable 0"
            )
        )
    for frame, name, field in (
        (variants, VARIANTS_TABLE, "variant_id"),
        (caps, CAPS_TABLE, "regime_id"),
    ):
        if frame[field].is_duplicated().any():
            messages.append(table_fault(name, f"{name}: {field} must be unique"))
    regimes = set(caps["regime_id"].to_list())
    if not set(variants["regime_id"].to_list()) <= regimes:
        messages.append(
            table_fault(VARIANTS_TABLE, f"{VARIANTS_TABLE}: regime_id must exist in {CAPS_TABLE}")
        )
    variant_ids = set(variants["variant_id"].to_list())
    for field in (r.name for r in features.SCALE_FIELDS):
        keys = set(year_table(tables, SCALES_TABLE, field).axes[1].keys)
        if keys != variant_ids:
            messages.append(
                table_fault(
                    SCALES_TABLE,
                    f"{SCALES_TABLE}: keys of {field} must be exactly the variant_ids of "
                    f"{VARIANTS_TABLE}",
                )
            )
            break
    year_tables = [
        (DISC_CAPS_TABLE, year_table(tables, DISC_CAPS_TABLE, r.name))
        for r in features.DISC_CAP_FIELDS
    ] + [(RIY_CAPS_TABLE, tables[RIY_CAPS_TABLE])]
    for name, table in year_tables:
        if set(table.axes[1].keys) != regimes:
            messages.append(
                table_fault(name, f"{name}: keys must be exactly the regime_ids of {CAPS_TABLE}")
            )
            break
    if messages:
        return messages
    return _feature_findings(variants) + _cap_findings(tables, variants, caps, dpf["fmc"].item())


def _feature_messages(variants: pl.DataFrame) -> list[str]:
    return [f.message for f in _feature_findings(variants)]


def _feature_findings(variants: pl.DataFrame) -> list[Issue]:
    messages: list[Issue] = []
    checks = (
        ("pfb_on", "single_premium", 0, "pfb_on requires single_premium 0"),
        ("pfb_on", "death_benefit_type", 1, "pfb_on requires death_benefit_type 1"),
        ("pfb_on", "pension_on", 0, "pfb_on is incompatible with pension_on"),
        ("settlement_on", "pension_on", 0, "settlement_on is incompatible with pension_on"),
        ("pension_on", "rpu_mode", 1, "pension_on requires rpu_mode 1"),
        ("pension_on", "gmmb_on", 1, "pension_on requires gmmb_on 1"),
        ("pension_on", "pw_allowed", 0, "pension_on requires pw_allowed 0"),
    )
    for row in variants.iter_rows(named=True):
        prefix = f"{VARIANTS_TABLE}: variant {row['key']}: "
        messages.extend(
            table_fault(VARIANTS_TABLE, prefix + message)
            for flag, field, required, message in checks
            if row[flag] and row[field] != required
        )
        if row["settlement_on"] and row["settlement_instalments"] < 2:
            messages.append(
                table_fault(
                    VARIANTS_TABLE, prefix + "settlement_on requires at least 2 instalments"
                )
            )
    return messages


def _settlement_end() -> pl.Expr:
    # settle_elapsed starts at maturity, when the first instalment is paid.
    term = pl.max_horizontal(1, pl.col("Policy_Term") * 12 - pl.col("Duration_in_Months"))
    interval = 12 / pl.col("V_settlement_frequency").clip(lower_bound=1)
    return term + (pl.col("V_settlement_instalments") - 1) * interval


def settlement_horizon_messages(prepared: pl.DataFrame, projection_years: int) -> list[str]:
    return [f.message for f in settlement_horizon_findings(prepared, projection_years)]


def settlement_horizon_findings(prepared: pl.DataFrame, projection_years: int) -> list[Issue]:
    """Ensure the horizon includes the last instalment, including a delayed maturity."""
    last = _settlement_end()
    r = RowRules(prepared, POLICY_TABLE, Stage.BASIS + 3)
    r.add(
        (pl.col("V_settlement_on") == 1) & (last >= projection_years * 12),
        "Policy Term (Years)",
        "horizon.short",
        "settlement period extends beyond Projection_Term",
        "a projection through the last settlement instalment",
    )
    return r.faults


def _cap_messages(
    tables: Mapping[str, Table], variants: pl.DataFrame, caps: pl.DataFrame, dpf_fmc: float
) -> list[str]:
    return [f.message for f in _cap_findings(tables, variants, caps, dpf_fmc)]


def _cap_findings(
    tables: Mapping[str, Table], variants: pl.DataFrame, caps: pl.DataFrame, dpf_fmc: float
) -> list[Issue]:
    messages = []
    capped = caps.filter(pl.col("caps_apply") == 1)
    for cap in capped.iter_rows(named=True):  # over regimes and variants, never policies
        regime = int(cap["regime_id"])
        for row in variants.filter(pl.col("regime_id") == regime).iter_rows(named=True):
            name = f"{VARIANTS_TABLE}: variant {row['key']} breaches {cap['key']}"
            if row["dpf_enabled"] and row["lock_in_months"] > 0 and dpf_fmc > cap["dpf_fmc_max"]:
                messages.append(table_fault(VARIANTS_TABLE, f"{name}: DPF fmc above dpf_fmc_max"))
            variant = int(row["variant_id"])
            pac = _year_columns(
                year_table(tables, SCALES_TABLE, "premium_allocation_rate"), variant
            )
            if (pac > cap["pac_max"]).any():
                messages.append(
                    table_fault(VARIANTS_TABLE, f"{name}: premium_allocation_rate above pac_max")
                )
            topup = _year_columns(
                year_table(tables, SCALES_TABLE, "topup_allocation_rate"), variant
            )
            if (topup > cap["pac_max"]).any():
                messages.append(
                    table_fault(VARIANTS_TABLE, f"{name}: topup_allocation_rate above pac_max")
                )
            first = pac[:5]
            if (first > 0).any() and (
                first.min() <= 0 or first.max() / first.min() > cap["pac_ratio_max_first5"]
            ):
                messages.append(
                    table_fault(
                        VARIANTS_TABLE,
                        f"{name}: first-five-year allocation ratio above pac_ratio_max_first5",
                    )
                )
            admin = _year_columns(year_table(tables, SCALES_TABLE, "admin_charge_monthly"), variant)
            if (admin > cap["admin_max_monthly"]).any():
                messages.append(
                    table_fault(
                        VARIANTS_TABLE, f"{name}: admin_charge_monthly above admin_max_monthly"
                    )
                )
            for field, limit, above in (
                ("admin_escalation", "admin_escalation_max", True),
                ("guarantee_charge", "guarantee_charge_max", True),
                ("switch_charge", "switch_charge_max", True),
                ("min_db_premium_multiple", "min_db_premium_multiple", False),
                ("lock_in_months", "lock_in_months_min", False),
            ):
                if (row[field] > cap[limit]) if above else (row[field] < cap[limit]):
                    side = "above" if above else "below"
                    messages.append(table_fault(VARIANTS_TABLE, f"{name}: {field} {side} {limit}"))
            for field in (r.name for r in features.DISC_CAP_FIELDS):
                charged = _year_columns(year_table(tables, SCALES_TABLE, field), variant)
                limit_values = _year_columns(year_table(tables, DISC_CAPS_TABLE, field), regime)
                years = min(len(charged), len(limit_values))
                if (
                    len(charged) > len(limit_values)
                    or (charged[:years] > limit_values[:years]).any()
                ):
                    messages.append(
                        table_fault(VARIANTS_TABLE, f"{name}: {field} above {DISC_CAPS_TABLE}")
                    )
    return messages


def check_policies_against_tables(
    policies: pl.DataFrame, holdings: pl.DataFrame, tables: Mapping[str, Table]
) -> list[str]:
    return [f.message for f in policies_against_tables_findings(policies, holdings, tables)]


def policies_against_tables_findings(
    policies: pl.DataFrame,
    holdings: pl.DataFrame,
    tables: Mapping[str, Table],
    valuation_date: date | None = None,
) -> list[Issue]:
    frames = keyed_frames(tables)
    funds, variants, caps = frames[FUNDS_TABLE], frames[VARIANTS_TABLE], frames[CAPS_TABLE]
    p = RowRules(policies, POLICY_TABLE, Stage.BASIS)
    h = RowRules(holdings, HOLDINGS_TABLE, Stage.BASIS)
    lookups = tuple(
        ("Distribution Channel", name, 1, "channel not in")
        for name in ("lapse_rates_ul", "partial_withdrawals_ul", "commissions_ul")
        if name in tables
    )
    p.faults.extend(key_faults(policies, tables, POLICY_TABLE, lookups))
    if valuation_date is not None:
        start = dates("Policy Start Date", policies.schema["Policy Start Date"])
        age = policies.select(numeric("Age at Policy Start")).to_series()
        # Lookups start at month 0, even before the policy starts.
        months = policies.select(months_elapsed(start, valuation_date)).to_series()
        p.faults.extend(
            age_faults(
                policies,
                tables,
                tuple(name for name in ("mortality", "mortality_charges_ul") if name in tables),
                age + (months - 1) // 12,
                table=POLICY_TABLE,
                age_label="attained",
                message="Attained age at projection month 0 is below the first age of "
                "{name} ({first})",
            )
        )
    p.add(
        ~pl.col("Product Variant").cast(pl.String).is_in(variants["key"].implode()),
        "Product Variant",
        "basis.unknown_key",
        f"Product Variant must exist in {VARIANTS_TABLE} ({{count}} policy(ies))",
        f"a key in {VARIANTS_TABLE}",
    )
    if STRATEGY_COLUMN in policies.columns:
        strategy = tables[f"{STRATEGIES_TABLE}/mode"]
        p.add(
            ~numeric(STRATEGY_COLUMN).is_in(list(strategy.axes[1].keys)),
            STRATEGY_COLUMN,
            "basis.unknown_key",
            f"Fund Strategy must exist in {STRATEGIES_TABLE}",
        )
    unknown = ~pl.col("Fund Code").cast(pl.String).is_in(funds["key"].implode())
    h.add(
        unknown,
        "Fund Code",
        "basis.unknown_key",
        f"Fund Code must exist in {FUNDS_TABLE} (exact match)",
        f"a key in {FUNDS_TABLE}",
    )
    if p.faults or h.faults:
        return p.faults + h.faults
    p.stage = h.stage = Stage.BASIS + 1
    held = holdings.select(
        pl.col("Policy Number"),
        pl.col("Fund Code").cast(pl.String).alias("key"),
        numeric("Premium Allocation").alias("allocation"),
    ).join(
        funds.select("key", "fmc", "is_dpf", "selectable", "guarantee_type"),
        on="key",
        how="left",
        maintain_order="left",
    )
    policy = (
        policies.select(
            pl.col("Policy Number"),
            pl.col("Product Variant").cast(pl.String).alias("variant"),
            numeric("Policy Status").alias("status"),
            numeric("Premium Frequency").alias("frequency"),
            numeric("Annualised Premium").alias("premium"),
            numeric("Sum Assured").alias("sum_assured"),
            numeric("Age at Policy Start").alias("age"),
        )
        .join(
            variants.select(
                pl.col("key").alias("variant"),
                "regime_id",
                "single_premium",
                "pension_on",
                "pfb_on",
            ),
            on="variant",
            how="left",
            maintain_order="left",
        )
        .join(caps.rename({"key": "regime"}), on="regime_id", how="left", maintain_order="left")
    )
    counts = held.group_by("Policy Number").agg(
        (pl.col("is_dpf") == 0).sum().alias("funds"),
        (pl.col("is_dpf") == 1).sum().alias("dpf"),
        pl.len().alias("rows"),
    )
    status = policy.join(counts, on="Policy Number", how="left", maintain_order="left")
    p.add(
        status["funds"] > MAX_FUND_SLOTS,
        "Policy Number",
        "fields.eligibility",
        f"at most {MAX_FUND_SLOTS} funds outside the DPF",
        message=f"{HOLDINGS_TABLE}: a policy holds more than MAX_FUND_SLOTS ({MAX_FUND_SLOTS}) "
        "funds outside the DPF",
    )
    dpf = status["status"] == STATUS_DPF
    p.add(
        dpf & ((status["rows"] != 1) | (status["dpf"] != 1)),
        "Policy Status",
        "fields.state",
        "exactly one DPF holding",
        message=f"{HOLDINGS_TABLE}: a Policy Status 1 policy holds exactly one row, in the DPF",
    )
    p.add(
        ~dpf & (status["dpf"] > 0),
        "Policy Status",
        "fields.state",
        "no DPF holding",
        message=f"{HOLDINGS_TABLE}: only Policy Status 1 policies hold the DPF",
    )
    h.add(
        (held["selectable"] == 0) & (held["allocation"] != 0),
        "Premium Allocation",
        "fields.eligibility",
        "Premium Allocation must be 0 for non-selectable funds",
    )
    capped = held.join(
        policy.select("Policy Number", "pfb_on", "caps_apply", "fmc_max", "dpf_fmc_max").unique(
            "Policy Number"
        ),
        on="Policy Number",
        how="left",
        maintain_order="left",
    )
    h.add(
        (capped["guarantee_type"] == 1) & (capped["pfb_on"] == 1),
        "Fund Code",
        "fields.eligibility",
        "pfb_on is incompatible with a highest-NAV fund",
    )
    limit = pl.when(pl.col("is_dpf") == 1).then(pl.col("dpf_fmc_max")).otherwise(pl.col("fmc_max"))
    h.add(
        capped.select((pl.col("caps_apply") == 1) & (pl.col("fmc") > limit)).to_series(),
        "Fund Code",
        "fields.eligibility",
        "a fund within the applicable cap",
        message=f"{FUNDS_TABLE}: fmc of a fund held under a capped regime above its cap",
    )
    regular = policy["single_premium"] == 0
    young = pl.Series(
        np.where(
            regular.to_numpy(),
            policy["age"].to_numpy() < policy["regular_age_threshold"].to_numpy(),
            policy["age"].to_numpy() < policy["single_age_threshold"].to_numpy(),
        )
    )
    minimum = np.select(
        [regular.to_numpy() & young.to_numpy(), regular.to_numpy(), young.to_numpy()],
        [
            policy["min_sa_multiple_regular_young"].to_numpy(),
            policy["min_sa_multiple_regular_old"].to_numpy(),
            policy["min_sa_multiple_single_young"].to_numpy(),
        ],
        policy["min_sa_multiple_single_old"].to_numpy(),
    )
    short = (
        (policy["caps_apply"].to_numpy() == 1)
        & (policy["pension_on"].to_numpy() == 0)
        & (policy["sum_assured"].to_numpy() < minimum * policy["premium"].to_numpy() * (1 - 1e-12))
    )
    p.add(
        pl.Series(short),
        "Sum Assured",
        "fields.eligibility",
        "Sum Assured below the regime's minimum multiple of the premium for the "
        "entry age ({count} policy(ies))",
        "at least the minimum multiple for the entry age",
    )
    p.add(
        (policy["single_premium"] == 1) != (policy["frequency"] == 0),
        "Premium Frequency",
        "fields.single_premium",
        "Premium Frequency 0 if and only if the variant is single premium",
    )
    return p.faults + h.faults
