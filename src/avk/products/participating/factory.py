"""Participating definition-layer factory: loading specification, preparation, validation."""

from collections.abc import Mapping
from typing import Literal

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionSpec, ScenarioVariable, declare
from avk.assumptions.models import (
    CommissionAssumption,
    ExpenseAssumption,
    InterestCurveAssumption,
    LapseAssumption,
    MortalityAssumption,
    TabularAssumption,
)
from avk.inputs.policies import ModelPointAdapter
from avk.model.data import ScenarioSet, Table
from avk.model.manifest import table_bindings
from avk.outputs.grid_report import GridReport
from avk.outputs.names import output_name
from avk.outputs.schema import CALENDAR, POLICY, SCENARIO, STEP, OutputSchema
from avk.products.participating import features
from avk.products.participating.actions_report import ActionsReport
from avk.products.participating.bindings import (
    BONUS_RATES_TABLE,
    BONUS_SCALES_TABLE,
    CODE,
    COMMISSIONS_TABLE,
    DECLARED_RATES_TABLE,
    FUND_CURVE_FIELDS,
    FUND_CURVES_TABLE,
    FUND_MIX_TABLE,
    GSV_SCALES_TABLE,
    LAPSE_TABLE,
    PARAMETER_DEFAULTS,
    POLICY_CAPITAL_TABLE,
    POLICY_TABLE,
    REGULATION_TABLE,
    SPOT_FIELDS,
    SPOT_RATES_TABLE,
    VARIANTS_TABLE,
)
from avk.products.participating.formulas import Participating
from avk.products.participating.output_columns import (
    BE,
    CASHFLOWS,
    DECREMENTS,
    FLAGS,
    IFRS17,
    LAYERS,
    MCEV,
    RATIOS,
    RESERVING,
    SERIATIM,
)
from avk.products.participating.preparation import (
    ParticipatingModelPointAdapter,
    require_run_type,
)
from avk.products.participating.scenario_report import SLICES, par_supportability
from avk.products.participating.validation import (
    ParticipatingPolicyValidator,
    keyed_frame,
    parameter,
)
from avk.products.registry import ProductFactory
from avk.products.term.bindings import SEX
from avk.runtime.errors import ConfigError

SCENARIOS = (
    ScenarioVariable("roi", "interest_rates", "ROI", "lag", months=1),
    ScenarioVariable("vroi", "interest_rates", "VROI", "lag", months=1),
    ScenarioVariable(
        "reference_forward", "interest_rates", "Reference Forward Rates", "lag", months=1
    ),
    *(
        ScenarioVariable(name, FUND_CURVES_TABLE, name, "lag", months=1)
        for name in FUND_CURVE_FIELDS
    ),
)


class ParticipatingTableAssumption(TabularAssumption):
    """The participating keyed, year-key and calendar-key tables; field rules live in
    `features.py` and are checked by the adapter."""

    kind: Literal["par_keyed", "par_year_key", "par_calendar_key"]


class RiskFreeSpotSchedule(ExpenseAssumption):
    """Annual spot rates interpolated at each month from the valuation date."""

    def schedule(self, horizon: int) -> npt.NDArray[np.float64]:
        column = self.table.axes[1].keys.index("risk_free")
        terms = np.arange(1, len(self.table.values) + 1)
        return np.interp(np.arange(horizon) / 12, terms, self.table.values[:, column])


def _names(rules: tuple[features.FieldRule, ...]) -> tuple[str, ...]:
    return tuple(rule.name for rule in rules)


def _has_path_summary(scenarios: ScenarioSet) -> bool:
    return len(scenarios.ids) > 1 and scenarios.provenance.get("central_id") is not None


class ParticipatingFactory(ProductFactory):
    code = CODE
    policy_table = POLICY_TABLE
    definition_class = Participating
    parameter_column = CODE
    measurement_model = "VFA"
    supported_shocks = frozenset(
        {"mortality", "lapse", "expense", "inflation", "interest", "equity"}
    )
    capital_step = 0
    capital_bel_sign = -1.0
    policy_capital_output = POLICY_CAPITAL_TABLE
    optional_companion_tables = (POLICY_CAPITAL_TABLE,)
    case_impact_step = 0
    case_impact_metrics = (
        "CASHFLOWS_RESERVE_PP_RESERVING",
        "CASHFLOWS_LIABILITY_PP_BE",
        "CASHFLOWS_RSM_PP_BE",
        "MCEV_VIF_BEFORE_TVOG_MC",
    )

    def valuation_extra_slices(
        self, scenarios: ScenarioSet
    ) -> dict[str, tuple[str, str | None, int]]:
        slices: dict[str, tuple[str, str | None, int]] = {
            "payout_within_target": ("payout_within_target", "be", 0),
        }
        if _has_path_summary(scenarios):
            slices["discounted_guarantee_cost"] = ("discounted_guarantee_cost", None, 0)
        return slices

    def valuation_supplements(
        self,
        scenarios: ScenarioSet,
        policy_numbers: pl.Series,
        slices: Mapping[str, npt.NDArray[np.float64]],
    ) -> tuple[dict[str, pl.DataFrame], tuple[str, ...]]:
        # The schema names its slices in capitals; the reports read the formulas' columns.
        slices = {name.lower(): values for name, values in slices.items()}
        counts = slices["payout_within_target"].sum(axis=1).astype(np.int64)
        notes = tuple(
            f"P10: {count}/{len(policy_numbers)} within the payout target band on path {label}"
            for label, count in zip(scenarios.ids, counts, strict=True)
        )
        if not _has_path_summary(scenarios):
            return {}, notes
        source = pl.DataFrame(
            {
                SCENARIO: np.repeat(scenarios.ids, len(policy_numbers)),
                "Policy_Number": np.tile(policy_numbers.to_numpy(), len(scenarios.ids)),
                **{label: slices[label].ravel() for label in SLICES},
            }
        )
        return {f"{self.code}_supportability": par_supportability(scenarios, source)}, notes

    def valuation_grid_report(
        self, run_type: str, scenarios: ScenarioSet, tables: Mapping[str, Table], months: int
    ) -> GridReport | None:
        if run_type != "Valuation" or len(scenarios.ids) <= 1:
            return None
        rates = keyed_frame(tables[BONUS_RATES_TABLE])
        if (rates["dynamic_bonus"] == 1).any():
            return ActionsReport(scenarios.ids, months)
        return None

    def capital_sources(self) -> dict[str, tuple[str, str | None]]:
        return {
            "bel_pp": ("liability_pp", "be"),
            "bel": ("liability_if", "be"),
            "sv": ("sv_pp", "be"),
            "lives_end": ("in_force_end", "be"),
            "lives_begin": ("in_force_begin", "be"),
            "premium_income": ("premium_income", "be"),
            "sum_assured": ("sum_assured", None),
            "reins_sum_assured": ("i17_reinsurance", None),
        }

    def required_companions(self, tables: Mapping[str, Table]) -> tuple[str, ...]:
        return (POLICY_CAPITAL_TABLE,) if parameter(tables, "stress_capital_source") == 1 else ()

    def companion_adapter(
        self, tables: Mapping[str, Table], companions: Mapping[str, pl.DataFrame]
    ) -> ModelPointAdapter:
        return ParticipatingModelPointAdapter(
            self.code,
            self.policy_table,
            tables,
            self.definition_class.FIELDS,
            capital=companions[POLICY_CAPITAL_TABLE],
        )

    def measurement_keys(self) -> dict[str, tuple[str, str | None]]:
        return {
            "premiums": ("premium_income", "be"),
            "claims": ("benefit_outgo", "be"),
            "acquisition": ("acquisition_cost", "be"),
            "maintenance": ("maintenance_expense", "be"),
            "claim_expense": ("claim_expense_outgo", "be"),
            "commissions": ("commission", "be"),
            "inforce": ("in_force_end", "be"),
            "coverage": ("coverage_units", None),
            "ri_premiums": ("i17_reinsurance", None),
            "ri_recoveries": ("i17_reinsurance", None),
            "fcf_end": ("i17_outgo", None),
            "fcf_rate": ("i17_rf", None),
            "risk_adjustment": ("risk_adjustment", None),
            "csm_accretion_rate": ("fund_return", "be"),
            "underlying_items": ("asset_share_if", "be"),
            "charges_start": ("i17_reinsurance", None),
            "charges_end": ("sh_transfer_if", "be"),
        }

    def nsp_threshold(self, parameters: Mapping[str, float]) -> tuple[str, float]:
        return "Sum_Assured", parameters["nsp_threshold"]

    def definition(self, extensions: tuple[str, ...] = ()) -> type[Participating]:
        if extensions:
            raise ConfigError(f"{CODE} extensions are not implemented: {extensions}")
        return self.definition_class

    def assumption_spec(self) -> AssumptionSpec:
        declared = table_bindings(self.definition_class)
        tables = {}
        for name, rules in (
            (VARIANTS_TABLE, features.VARIANT_FIELDS),
            (BONUS_RATES_TABLE, features.BONUS_RATE_FIELDS),
            (REGULATION_TABLE, features.REGULATION_FIELDS),
            (FUND_MIX_TABLE, features.FUND_MIX_FIELDS),
        ):
            tables[name] = declare(
                declared,
                name,
                ParticipatingTableAssumption,
                "par_keyed",
                "mixed",
                columns=_names(rules),
                optional_columns=(features.DERIVED_BONUS_RATE.name,)
                if name == BONUS_RATES_TABLE
                else (),
                below="error",
                above="error",
            )
        for rule in features.BONUS_SCALE_FIELDS:
            name = f"{BONUS_SCALES_TABLE}/{rule.name}"
            tables[name] = declare(
                declared,
                name,
                ParticipatingTableAssumption,
                "par_year_key",
                "mixed",
                columns=(rule.name,),
                logical_name=BONUS_SCALES_TABLE,
            )
        tables[GSV_SCALES_TABLE] = declare(
            declared,
            GSV_SCALES_TABLE,
            ParticipatingTableAssumption,
            "par_year_key",
            "mixed",
            columns=_names(features.GSV_SCALE_FIELDS),
        )
        tables[DECLARED_RATES_TABLE] = declare(
            declared,
            DECLARED_RATES_TABLE,
            ParticipatingTableAssumption,
            "par_calendar_key",
            "mixed",
            columns=_names(features.DECLARED_RATE_FIELDS),
        )
        tables["mortality"] = declare(
            declared, "mortality", MortalityAssumption, "age_sex", "probability", columns=SEX
        )
        tables[LAPSE_TABLE] = declare(
            declared, LAPSE_TABLE, LapseAssumption, "year_channel", "probability"
        )
        tables[COMMISSIONS_TABLE] = declare(
            declared, COMMISSIONS_TABLE, CommissionAssumption, "year_channel", "probability"
        )
        for name, columns in (
            ("interest_rates", ("ROI", "VROI", "Reference Forward Rates")),
            (FUND_CURVES_TABLE, FUND_CURVE_FIELDS),
        ):
            tables[name] = declare(
                declared,
                name,
                InterestCurveAssumption,
                "annual_curve",
                "annual_effective",
                columns=columns,
                below="error",
                above="error",
            )
        tables[SPOT_RATES_TABLE] = declare(
            declared,
            SPOT_RATES_TABLE,
            RiskFreeSpotSchedule,
            "annual_schedule",
            "annual_effective",
            columns=SPOT_FIELDS,
        )
        return AssumptionSpec(
            self.code,
            tables,
            SCENARIOS,
            parameter_column=self.parameter_column,
            parameter_defaults=PARAMETER_DEFAULTS,
        )

    def model_point_adapter(self, tables: Mapping[str, Table]) -> ModelPointAdapter:
        return ParticipatingModelPointAdapter(
            self.code, self.policy_table, tables, self.definition_class.FIELDS
        )

    def output_schema(self, run_type: str) -> OutputSchema:
        """Monthly valuation layers and step-zero policy amounts."""
        require_run_type(run_type)
        ifrs17 = IFRS17 if run_type == "IFRS17" else ()
        return OutputSchema(
            entries=(
                *((name, column, None) for name, column in FLAGS),
                *(
                    (output_name("DECREMENTS", column, layer), column, basis)
                    for basis, layer in LAYERS.items()
                    for column in DECREMENTS
                ),
                *(
                    (output_name("CASHFLOWS", column, layer), column, basis)
                    for basis, layer in LAYERS.items()
                    for column in CASHFLOWS
                ),
                *(
                    (output_name("CASHFLOWS", column, "RESERVING"), column, "reserving")
                    for column in RESERVING
                ),
                *((output_name("CASHFLOWS", column, "BE"), column, "be") for column in BE),
                *((output_name("MCEV", column, "MC"), column, "mc") for column in MCEV),
                *((output_name("IFRS17", column), column, None) for column in ifrs17),
            ),
            keys=(
                ("Policy_Number", POLICY, None),
                ("Policy_Month", "policy_month", None),
                ("Calendar_Month", CALENDAR, None),
                ("Projection_Step", STEP, None),
            ),
            integer_keys=frozenset({"Policy_Month"}),
            seriatim=tuple((name, column, basis, 0) for name, column, basis in SERIATIM),
            integer_slices=frozenset(
                {"POLICY_MONTH", "RESERVE_FLOOR_CODE", "SV_BINDING", "IFRS17_PROFITABILITY_CODE"}
            ),
            blank_slices=(("VNB_BEFORE_TVOG", "POLICY_MONTH"),),
        )

    def aggregate_ratios(self, schema: OutputSchema) -> dict[str, tuple[str, str, str, float]]:
        return {
            name: (*RATIOS[column], basis or "be", 1.0)
            for name, column, basis in schema.entries
            if column in RATIOS
        }

    def table_rules(self) -> Mapping[str, tuple[features.FieldRule, ...]]:
        return {
            VARIANTS_TABLE: features.VARIANT_FIELDS,
            BONUS_RATES_TABLE: features.BONUS_RATE_FIELDS,
            REGULATION_TABLE: features.REGULATION_FIELDS,
            FUND_MIX_TABLE: features.FUND_MIX_FIELDS,
            BONUS_SCALES_TABLE: features.BONUS_SCALE_FIELDS,
            GSV_SCALES_TABLE: features.GSV_SCALE_FIELDS,
            DECLARED_RATES_TABLE: features.DECLARED_RATE_FIELDS,
        }

    def validator(self) -> ParticipatingPolicyValidator:
        return ParticipatingPolicyValidator(self.code)
