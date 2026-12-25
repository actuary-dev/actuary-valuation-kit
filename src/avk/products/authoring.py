"""Definition-layer helpers for adding a product: the declarations every factory, adapter
and validator repeats, written once.

- Factory: `DefinedProductFactory` serves a product from its definition, adapter and
  validator classes.
- Output: `POLICY_MONTH_KEYS`, `LAYERS`, `layered` and `monthly_schema` spell the standard
  keys and the `<section>_<name>_<layer>` output names; `account_schema` and
  `account_ratios` serve products with a policy account.
- Assumptions: `AssumptionTables` declares the common tables (`declare_age_sex` and
  `declare_interest_curves` declare one alone).
- Preparation: `product_codes` and `months_in_force` derive the standard fields.
- Validation: `PolicyChecks` collects the usual policy-table issues with one message prefix.

See `docs/developer/adding-a-product.md` for the steps that use them.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, ClassVar

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionBinding, ScenarioVariable, declare
from avk.assumptions.models import (
    ExpenseAssumption,
    InterestCurveAssumption,
    LapseAssumption,
    ModalFactorAssumption,
    MortalityAssumption,
    TabularAssumption,
)
from avk.inputs.policies import ModelPointAdapter, dates, numeric
from avk.inputs.validation import Issue, PolicyValidator, Stage, row_finding
from avk.model.data import Table
from avk.model.lang import Binding, Product
from avk.model.manifest import table_bindings
from avk.outputs.names import output_name
from avk.outputs.schema import CALENDAR, POLICY, STEP, Entry, OutputSchema
from avk.products.registry import ProductFactory
from avk.products.term.bindings import IFRS_SCHEDULES, INITIAL, RENEWAL
from avk.runtime.errors import ConfigError, InputError, Severity

# Output layer suffixes are shared across all product families.
LAYERS = {"reserving": "RESERVING", "be": "BE", "mc": "MC"}
# The keys leading every per-policy-month row; `Policy_Month` reads the `policy_month` column.
POLICY_MONTH_KEYS: tuple[Entry, ...] = (
    ("Policy_Number", POLICY, None),
    ("Policy_Month", "policy_month", None),
    ("Calendar_Month", CALENDAR, None),
    ("Projection_Step", STEP, None),
)
MODAL_FACTOR: Entry = ("MODAL_FACTOR", "modal_factor", None)
# Present values per policy at the valuation date, for the seriatim file.
SERIATIM_VALUES = tuple(
    (output_name("MCEV", name, "BE"), name, "be", 0)
    for name in ("pvfp", "pv_premium", "bel", "fcc")
)
SERIATIM_RESERVES = tuple(
    (output_name("CASHFLOWS", name, "RESERVING"), name, "reserving", 0)
    for name in ("gross_reserve_pp", "net_reserve_pp")
)
SERIATIM_PREMIUM = ("ANNUALISED_PREMIUM", "annualised_premium", None, 1)
INTEREST_COLUMNS = ("ROI", "VROI", "Reference Forward Rates")
IFRS17_INTEREST_COLUMNS = (
    "if17_Current_ROI",
    "if17_Locked_in_Rate",
    "if17_Reference Forward Rates",
)
# The expected and valuation rates and the reference curve, read as each month's opening rate.
MARKET_SCENARIOS = (
    ScenarioVariable("roi", "interest_rates", "ROI", "lag", months=1),
    ScenarioVariable("vroi", "interest_rates", "VROI", "lag", months=1),
    ScenarioVariable(
        "reference_forward", "interest_rates", "Reference Forward Rates", "lag", months=1
    ),
)
# Unshifted: policy start offsets are applied by the later kernel.
IFRS_REFERENCE_CURVE = ScenarioVariable(
    "ifrs_reference_forward", "ifrs17_interest_rates", "if17_Reference Forward Rates", "lag"
)
# A product with a policy account binds no IFRS 17 measurement variables, only the reference
# curve that its frictional cost of capital reads, and reports no IFRS 17 liability.
ACCOUNT_SCENARIOS = (*MARKET_SCENARIOS, IFRS_REFERENCE_CURVE)
ACCOUNT_IMPACT_METRICS = tuple(
    name for name in ProductFactory.case_impact_metrics if name != "MCEV_IFRS_BEL_BE"
)
# Comma thousands groups only. "1,5" or "12,00" may be decimals.
GROUPED = r"^\s*[+-]?\d{1,3}(,\d{3})+(\.\d*)?\s*$"
ROW_COUNT = "{count} row(s), first at data row {row}"
DUPLICATE_ID = "duplicate value(s) in identifier column '{column}'"


class DefinedProductFactory(ProductFactory):
    """A factory whose definition, adapter and validator are classes built the usual way."""

    definition_class: type[Product]
    adapter_class: ClassVar[Any]  # called with the code, policy table, tables and fields
    validator_class: ClassVar[Any]  # called with the code

    def definition(self, extensions: tuple[str, ...] = ()) -> type[Product]:
        if extensions:
            raise ConfigError(f"{self.code} extensions are not implemented: {extensions}")
        return self.definition_class

    def model_point_adapter(self, tables: Mapping[str, Table]) -> ModelPointAdapter:
        adapter: ModelPointAdapter = self.adapter_class(
            self.code, self.policy_table, tables, self.definition_class.FIELDS
        )
        return adapter

    def validator(self) -> PolicyValidator:
        validator: PolicyValidator = self.validator_class(self.code)
        return validator


Labels = Iterable[str | tuple[str, str]]  # output names with their columns, or one name for both


def layered(section: str, columns: Labels, bases: Sequence[str]) -> tuple[Entry, ...]:
    """Output entries `<SECTION>_<NAME>_<LAYER>` for each basis, in basis order, reading
    `(name, column)` pairs or columns that keep their own name."""
    pairs = [(item, item) if isinstance(item, str) else item for item in columns]
    return tuple(
        (output_name(section, name, LAYERS[basis]), column, basis)
        for basis in bases
        for name, column in pairs
    )


def monthly_schema(
    entries: Iterable[Entry], *, keys: tuple[Entry, ...] = (), **options: Any
) -> OutputSchema:
    """A per-policy-month schema: the standard keys, `keys`, then `entries`."""
    return OutputSchema(
        entries=tuple(entries),
        keys=(*POLICY_MONTH_KEYS, *keys),
        integer_keys=frozenset({"Policy_Month"}),
        **options,
    )


AccountAverages = Iterable[tuple[str, str, str]]  # (column, numerator, lives)


def account_schema(
    *,
    exits: Iterable[tuple[str, str]],
    cashflows: Iterable[str],
    be_layer: Iterable[tuple[str, str]],
    present_values: Iterable[tuple[str, str]],
    per_policy: AccountAverages,
    in_force: Iterable[str],
    keys: tuple[Entry, ...] = (),
) -> OutputSchema:
    """The labelled outputs of a product with a policy account, in file order.

    Decrements and cashflows on both bases (with the reserves), the best-estimate profit
    chain and capital, the present values, and the policy account per policy in force
    (shared) and for the expected lives in force (both bases). The seriatim file holds each
    policy's opening account, reserves and present values at step 0 and its annualised
    premium at step 1.
    """
    bases = ("reserving", "be")
    return monthly_schema(
        (
            *layered("decrements", exits, bases),
            *layered("cashflows", cashflows, bases[:1]),
            *layered("cashflows", be_layer, bases[1:]),
            ("CASHFLOWS_BE_MATURITY_BENEFITS_BE", "maturity_benefits", "be"),
            # The best-estimate basis's own gross reserve: its cashflows at its own rate.
            ("CASHFLOWS_DISCOUNTED_NET_CF_BE", "discounted_net_cf", "be"),
            ("CASHFLOWS_GROSS_RESERVE_PP_BE", "gross_reserve_pp", "be"),
            *layered("mcev", present_values, bases[1:]),
            *((output_name("LEDGER", name, "PP"), name, None) for name, _, _ in per_policy),
            *layered("ledger", in_force, bases),
        ),
        keys=(MODAL_FACTOR, *keys),
        seriatim=(
            ("LEDGER_OPENING_ACCOUNT", "account_begin", None, 0),
            *SERIATIM_VALUES,
            # The reserve per policy at the valuation date on each basis (the reported gross
            # reserve is zero at step 0; the ceding reserve is the same value unmasked).
            ("CASHFLOWS_OPENING_RESERVE_PP_RESERVING", "ceding_reserve_pp", "reserving", 0),
            ("CASHFLOWS_OPENING_RESERVE_PP_BE", "ceding_reserve_pp", "be", 0),
            SERIATIM_PREMIUM,
        ),
    )


def account_ratios(per_policy: AccountAverages) -> dict[str, tuple[str, str, str, float]]:
    """The per-policy account as averages over the best-estimate lives in force."""
    return {
        output_name("LEDGER", name, "PP"): (numerator, lives, "be", 1.0)
        for name, numerator, lives in per_policy
    }


class AssumptionTables(dict[str, AssumptionBinding]):
    """The assumption tables a definition binds, declared in loading order by bound name."""

    def __init__(self, definition: type[Product]) -> None:
        super().__init__()
        self.declared = table_bindings(definition)

    def add(
        self, name: str, model: type[TabularAssumption], kind: str, units: Any, **rules: Any
    ) -> None:
        self[name] = declare(self.declared, name, model, kind, units, **rules)

    def age_sex(self, name: str, columns: tuple[str, ...], units: Any = "probability") -> None:
        self.add(name, MortalityAssumption, "age_sex", units, columns=columns)

    def year_channel(self, name: str, model: type[TabularAssumption] = LapseAssumption) -> None:
        self.add(name, model, "year_channel", "probability")

    def curve(
        self, name: str = "interest_rates", columns: tuple[str, ...] = INTEREST_COLUMNS
    ) -> None:
        self.add(
            name,
            InterestCurveAssumption,
            "annual_curve",
            "annual_effective",
            columns=columns,
            below="error",
            above="error",
        )

    def ifrs17_curve(self) -> None:
        self.curve("ifrs17_interest_rates", IFRS17_INTEREST_COLUMNS)

    def expenses(self, name: str, *initial: str) -> None:
        """Initial expense knots of `name` and `initial` by sum assured (interpolation clamps
        at both ends), then the renewal categories of `name`."""
        for table in (name, *initial):
            self.add(
                table,
                ExpenseAssumption,
                "knots",
                "mixed",
                columns=INITIAL,
                below="clamp",
                above="clamp",
            )
        self.add(
            f"{name}/renewal",
            ExpenseAssumption,
            "categories",
            "mixed",
            columns=RENEWAL,
            below="error",
            above="error",
            logical_name=name,
            format_name="avk_expenses_v1",
        )

    def ifrs17_renewal(self, logical_name: str) -> None:
        """The IFRS 17 renewal schedules: one value column of the annual table each, read by
        formulas as monthly curves (`IfrsBestEstimate`)."""
        for name, column in IFRS_SCHEDULES.items():
            self.add(
                name,
                ExpenseAssumption,
                "annual_schedule",
                "mixed",
                columns=(column,),
                logical_name=logical_name,
            )

    def modal_factors(self, column: str) -> None:
        self.add(
            "premium_frequency_factors",
            ModalFactorAssumption,
            "frequency",
            "fraction",
            columns=(column,),
            below="error",
            above="error",
        )


def declare_age_sex(
    declared: Mapping[str, Binding],
    name: str,
    columns: tuple[str, ...],
    *,
    units: str = "probability",
) -> AssumptionBinding:
    """An age-by-sex rate table (`avk_mortality_v1`): the formulas declare its age rules."""
    assert units in ("probability", "fraction")
    return declare(
        declared,
        name,
        MortalityAssumption,
        "age_sex",
        "probability" if units == "probability" else "fraction",
        columns=columns,
        format_name="avk_mortality_v1",
    )


def declare_interest_curves(
    declared: Mapping[str, Binding], name: str = "interest_rates"
) -> AssumptionBinding:
    """The annual interest curve the scenario generator reads (`ROI`, `VROI`, reference)."""
    return declare(
        declared,
        name,
        InterestCurveAssumption,
        "annual_curve",
        "annual_effective",
        columns=INTEREST_COLUMNS,
        below="error",
        above="error",
    )


def product_codes(frame: pl.DataFrame, code: str) -> pl.Series:
    """The policy rows' product codes: the `Product_Code` or `Product Code` column, else the
    factory's own code on every row."""
    for name in ("Product_Code", "Product Code"):
        if name in frame.columns:
            return frame[name].cast(pl.String).rename("Product_Code")
    return pl.repeat(code, frame.height, dtype=pl.String, eager=True).alias("Product_Code")


class ProductPolicyValidator(PolicyValidator):
    """A validator whose messages start with the product code."""

    def __init__(self, code: str) -> None:
        self.code = code
        self.prefix = f"[{code}] policy data"

    def duplicate_template(self) -> str:
        return f"{self.prefix}: {DUPLICATE_ID.format(column=self.identifier)}"


class ProductModelPointAdapter(ModelPointAdapter):
    """An adapter built from the run's validated tables; `fields` are the definition's."""

    def __init__(
        self, code: str, table: str, tables: Mapping[str, Table], fields: tuple[str, ...]
    ) -> None:
        self.code = code
        self.table = table
        self.tables = tables
        self.fields = fields

    def product_codes(self, frame: pl.DataFrame) -> pl.Series:
        return product_codes(frame, self.code)


def initial_expense_rates(
    knots: npt.NDArray[np.float64], amounts: npt.NDArray[np.float64], prefix: str = "initial"
) -> list[pl.Series | pl.Expr]:
    """Each policy's initial expense rates, interpolated by its amount between the table's."""
    return [
        pl.Series(
            f"{prefix}_{field}_expense_rate", np.interp(amounts, knots[:, 0], knots[:, index])
        )
        for index, field in ((1, "percent_prem"), (2, "fixed"), (3, "percent_sa"))
    ]


def renewal_expense_rates(
    values: npt.NDArray[np.float64], claims: str
) -> list[pl.Series | pl.Expr]:
    """The renewal expense rates, the same on every policy; `claims` names the claim rate."""
    return [
        pl.lit(float(values[RENEWAL.index(category)]), dtype=pl.Float64).alias(field)
        for category, field in (
            ("Fixed expenses", "renewal_fixed_expense"),
            ("% of Prem", "renewal_percent_prem_expense_rate"),
            ("Claim expenses", claims),
        )
    ]


def months_in_force(start: pl.Expr, valuation_date: date) -> pl.Expr:
    """Inclusive calendar months from the start month to the valuation month: 1 for a policy
    that started in the valuation month (no day adjustment)."""
    return (
        (valuation_date.year - start.dt.year()) * 12 + valuation_date.month - start.dt.month() + 1
    )


@dataclass(frozen=True)
class Number:
    """The bounds and precision of a numeric policy column."""

    integer: bool = False
    minimum: float | None = None
    strict: bool = False  # True: values must exceed `minimum`
    decimals: int | None = None  # at most this many decimal places
    maximum: float | None = None
    maximum_strict: bool = False


def ambiguous(frame: pl.DataFrame, column: str) -> pl.Series | None:
    """Text values whose commas are not thousands groups."""
    if frame.schema[column] not in (pl.String, pl.Categorical, pl.Enum):
        return None
    text = frame[column].cast(pl.String)
    return (text.str.contains(",", literal=True) & ~text.str.contains(GROUPED)).fill_null(False)


def blank_text(values: pl.Series) -> pl.Series:
    return values.cast(pl.String).str.strip_chars().eq("").fill_null(True)


class PolicyChecks:
    """Issues for one policy table, each message led by `prefix`."""

    def __init__(self, prefix: str, *, stage: int = Stage.ROW) -> None:
        self.prefix = prefix
        self.stage = stage
        self.issues: list[Issue] = []

    def error(self, message: str, *, code: str = "unclassified") -> None:
        self.issues.append(Issue("error", f"{self.prefix}: {message}", code, stage=self.stage))

    def warning(self, message: str, *, code: str = "unclassified") -> None:
        self.issues.append(Issue("warning", f"{self.prefix}: {message}", code, stage=self.stage))

    def rows(
        self,
        severity: Severity,
        code: str,
        template: str,
        frame: pl.DataFrame,
        mask: pl.Series,
        *,
        column: str,
        accepted: str,
        action: str,
        stage: int | None = None,
        identifier: str = "Policy Number",
    ) -> None:
        if mask.any():
            self.issues.append(
                row_finding(
                    severity,
                    code,
                    f"{self.prefix}: {template}",
                    frame,
                    mask,
                    column=column,
                    accepted=accepted,
                    action=action,
                    stage=self.stage if stage is None else stage,
                    identifier=identifier,
                )
            )

    def missing_columns(self, frame: pl.DataFrame, missing: list[str], message: str) -> None:
        self.issues.append(
            Issue(
                "error",
                f"{self.prefix}: {message}",
                "policy.missing_column",
                column=", ".join(missing),
                accepted="all required columns",
                action="Add the missing columns to the extract",
                count=frame.height,
                total=frame.height,
                stage=Stage.STRUCTURE,
            )
        )

    def required(
        self,
        frame: pl.DataFrame,
        columns: Sequence[str],
        *,
        identifier: str = "Policy Number",
        missing_message: str | None = None,
        sample: bool = False,
    ) -> bool:
        """False (with an error) when the table is empty or a required column is missing."""
        if frame.is_empty():
            self.issues.append(
                Issue(
                    "error",
                    f"{self.prefix} has no policies",
                    "policy.empty",
                    accepted="at least one policy row",
                    action="Supply a policy extract with rows",
                    count=0,
                    total=0,
                    stage=Stage.STRUCTURE,
                )
            )
            return False
        missing = sorted(set(columns) - set(frame.columns))
        if not missing:
            return True
        if not sample and missing_message is None:
            self.missing_columns(frame, missing, f"missing required column(s): {missing}")
            return False
        template = missing_message or f"{self.prefix}: missing required column(s): {{missing}}"
        self.issues.append(
            row_finding(
                "error",
                "policy.missing_column",
                template.format(missing=missing),
                frame,
                pl.repeat(True, frame.height, dtype=pl.Boolean, eager=True),
                column=", ".join(missing),
                identifier=identifier,
                accepted="all required columns",
                action="Add the missing columns to the extract",
                stage=Stage.STRUCTURE,
            )
        )
        return False

    def identifiers(self, frame: pl.DataFrame, column: str) -> None:
        blank = blank_text(frame[column])
        self.rows(
            "error",
            "policy.duplicate_id",
            DUPLICATE_ID.format(column=column),
            frame,
            ~blank & ~frame[column].is_first_distinct(),
            column=column,
            identifier=column,
            accepted="a policy number used once in the book",
            action="Remove the repeated rows, or correct their policy numbers",
        )
        self.rows(
            "error",
            "policy.missing_id",
            f"missing identifier in '{column}'",
            frame,
            blank,
            column=column,
            identifier=column,
            accepted="a nonblank policy number",
            action="Supply a policy number for each blank identifier",
        )

    def grouping(
        self, frame: pl.DataFrame, column: str, identifier: str = "Policy Number"
    ) -> pl.Series | None:
        """Report the text values whose commas are not thousands groups, and return their mask."""
        grouping = ambiguous(frame, column)
        if grouping is not None:
            self.rows(
                "error",
                "value.ambiguous_grouping",
                f"column '{column}' has ambiguous digit grouping; {ROW_COUNT}. Write numbers "
                "without separators or with comma thousands groups such as 1,200.50",
                frame,
                grouping,
                column=column,
                identifier=identifier,
                accepted="unambiguous thousands groups",
                action="Write numbers without separators or with comma thousands groups",
            )
        return grouping

    def numeric_format(
        self, frame: pl.DataFrame, column: str, values: pl.Series, template: str
    ) -> pl.Series:
        """Report unreadable values and return the mask for domain checks."""
        grouping = self.grouping(frame, column)
        finite = values.is_finite().fill_null(False)
        self.rows(
            "error",
            "value.not_numeric",
            template,
            frame,
            ~finite if grouping is None else ~finite & ~grouping,
            column=column,
            accepted="a finite number",
            action="Supply a finite numeric value in the extract",
        )
        return finite if grouping is None else finite & ~grouping

    def numbers(self, frame: pl.DataFrame, rules: Mapping[str, Number]) -> pl.DataFrame:
        """Check each column's rule; return the converted columns (null where invalid)."""
        converted = frame.select(numeric(column) for column in rules)
        parsed = []
        for column, rule in rules.items():
            series = converted[column]
            readable = self.numeric_format(
                frame, column, series, f"column '{column}' has non-numeric or non-finite value(s)"
            )
            parsed.append(series.zip_with(readable, pl.Series(column, [None], dtype=pl.Float64)))
            if rule.minimum is not None:
                low = series <= rule.minimum if rule.strict else series < rule.minimum
                relation = "above" if rule.strict else "at least"
                self.rows(
                    "error",
                    "value.out_of_range",
                    f"column '{column}' must be {relation} {rule.minimum:g}; {ROW_COUNT}",
                    frame,
                    readable & low,
                    column=column,
                    accepted=f"numbers {relation} {rule.minimum:g}",
                    action=f"Supply a value {relation} {rule.minimum:g}",
                )
                readable = readable & ~low
            if rule.maximum is not None:
                high = series >= rule.maximum if rule.maximum_strict else series > rule.maximum
                relation = "below" if rule.maximum_strict else "at most"
                self.rows(
                    "error",
                    "value.out_of_range",
                    f"column '{column}' must be {relation} {rule.maximum:g}; {ROW_COUNT}",
                    frame,
                    readable & high,
                    column=column,
                    accepted=f"numbers {relation} {rule.maximum:g}",
                    action=f"Supply a value {relation} {rule.maximum:g}",
                )
                readable = readable & ~high
            if rule.integer:
                fractional = series != series.floor()
                self.rows(
                    "error",
                    "value.not_whole",
                    f"column '{column}' must hold whole numbers; {ROW_COUNT}",
                    frame,
                    readable & fractional,
                    column=column,
                    accepted="whole numbers",
                    action="Supply a whole number",
                )
                readable = readable & ~fractional
            if rule.decimals is not None:
                scaled = series * 10**rule.decimals
                fractional = (scaled - scaled.round(0)).abs() > 1e-6 * scaled.abs().clip(1, None)
                self.rows(
                    "error",
                    "value.too_many_decimals",
                    f"column '{column}' has more than {rule.decimals} decimal places; {ROW_COUNT}",
                    frame,
                    readable & fractional,
                    column=column,
                    accepted=f"at most {rule.decimals} decimal places",
                    action=f"Supply an amount with at most {rule.decimals} decimal places",
                )
        return pl.DataFrame(parsed)

    def labels(self, frame: pl.DataFrame, column: str, allowed: Sequence[str]) -> None:
        """Every value is one of `allowed` exactly (no trimming or case folding)."""
        values = frame[column].cast(pl.String)
        self.rows(
            "error",
            "value.not_accepted",
            f"unrecognised {column} value(s); expected {list(allowed)}",
            frame,
            ~values.is_in(list(allowed)).fill_null(False),
            column=column,
            accepted=f"one of {list(allowed)}",
            action="Use one of the accepted labels exactly",
        )

    def dates(self, frame: pl.DataFrame, column: str) -> pl.Series:
        parsed = frame.select(dates(column, frame.schema[column])).to_series()
        self.rows(
            "error",
            "value.unparseable_date",
            f"date column '{column}' has unparseable value(s)",
            frame,
            parsed.is_null(),
            column=column,
            accepted="a readable date",
            action="Supply a valid date, for example YYYY-MM-DD",
        )
        return parsed

    @staticmethod
    def _rows(mask: pl.Series) -> str:
        return f"{mask.sum()} row(s), first at data row {int(mask.arg_max() or 0) + 1}"


def parameter_fault(
    name: str,
    message: str,
    accepted: str,
    *,
    table: str = "product_parameters",
    code: str = "basis.invalid_parameter",
) -> InputError:
    """A setting of the basis that no policy can be prepared with; it is about no policy row."""
    finding = Issue(
        "error",
        message,
        code,
        table=table,
        column=name,
        accepted=accepted,
        action=f"Supply {accepted} in the basis",
        stage=Stage.BASIS,
    )
    return InputError(message, findings=(finding,))


def parameter(tables: Mapping[str, Table], name: str) -> float:
    """Read one product parameter from the loaded table."""
    loaded = tables["product_parameters"]
    keys = loaded.axes[0].keys
    if name not in keys:
        raise parameter_fault(
            name,
            f"product_parameters: missing parameter {name}",
            f"a value for {name} in product_parameters",
        )
    return float(loaded.values[keys.index(name)].ravel()[0])


def product_labels(
    checks: PolicyChecks, frame: pl.DataFrame, code: str, *, identifier: str = "Policy Number"
) -> None:
    for column in ("Product Code", "Product_Code"):
        if column in frame.columns:
            checks.rows(
                "error",
                "policy.product_mismatch",
                f"column '{column}' must be {code}",
                frame,
                (frame[column].cast(pl.String) != code).fill_null(True),
                column=column,
                identifier=identifier,
                accepted=code,
                action=f"Use the product label {code} for these policies",
            )


def ignored_policy_status(
    checks: PolicyChecks, frame: pl.DataFrame, *, identifier: str = "Policy Number"
) -> None:
    for column in ("Policy Status", "Policy_Status"):
        if column not in frame.columns:
            continue
        valid = (frame.select(numeric(column)).to_series() == 1).fill_null(False)
        grouping = ambiguous(frame, column)
        if grouping is not None:
            valid = valid & ~grouping
        checks.rows(
            "warning",
            "fields.ignored",
            f"Policy Status is not read: every row is projected as in force; {ROW_COUNT}",
            frame,
            ~blank_text(frame[column]) & ~valid,
            column=column,
            identifier=identifier,
            accepted="1 or blank",
            action="Confirm the extract should be projected in force, or consult the model owner",
        )


def key_faults(
    frame: pl.DataFrame,
    tables: Mapping[str, Table],
    policy_table: str,
    lookups: tuple[tuple[str, str, int, str], ...],
    *,
    include_table: bool = True,
    prefix: str | None = None,
    identifier: str = "Policy Number",
    action: str = "Use a {column} listed in {name} or correct the assumption table",
) -> list[Issue]:
    """Each row and column is reported for its first missing key."""
    faults = []
    reported: dict[str, pl.Series] = {}
    for column, name, axis, fragment in lookups:
        keys = tables[name].axes[axis].keys
        values = frame.select(numeric(column)).to_series()
        unknown = ~values.is_in(list(keys)).fill_null(False)
        if column in reported:
            unknown = unknown & ~reported[column]
        if unknown.any():
            reported[column] = unknown | reported.get(column, unknown)
            faults.append(
                row_finding(
                    "error",
                    "basis.unknown_key",
                    (prefix if prefix is not None else f"{policy_table}: ") + f"{fragment} {name}",
                    frame,
                    unknown,
                    column=column,
                    identifier=identifier,
                    table=policy_table if include_table else None,
                    accepted=f"a key listed in {name}",
                    action=action.format(column=column, name=name),
                    stage=Stage.BASIS,
                )
            )
    return faults


def age_faults(
    frame: pl.DataFrame,
    tables: Mapping[str, Table],
    names: tuple[str, ...],
    entry: pl.Series,
    attained: pl.Series | None = None,
    *,
    table: str | None = None,
    identifier: str = "Policy Number",
    age_label: str = "entry",
    message: str = "Policy age is below the first age of {name} ({first})",
    action: str = "Correct the entry age or policy dates, or review the assumption table",
) -> list[Issue]:
    faults = []
    reported = pl.repeat(False, frame.height, dtype=pl.Boolean, eager=True)
    for name in names:
        first = tables[name].axes[0].start
        assert first is not None
        below = (entry < first) & ~reported
        if attained is not None:
            below = below | ((attained < first) & ~reported)
        if below.any():
            reported = reported | below
            faults.append(
                row_finding(
                    "error",
                    "basis.age_outside_table",
                    message.format(name=name, first=first),
                    frame,
                    below,
                    table=table,
                    column="Age at Policy Start",
                    identifier=identifier,
                    accepted=(
                        f"entry and attained ages at or above {first}"
                        if attained is not None
                        else f"{age_label} ages at or above {first}"
                    ),
                    action=action,
                    stage=Stage.BASIS,
                )
            )
    return faults
