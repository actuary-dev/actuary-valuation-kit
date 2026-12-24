"""Unit-linked definition-layer factory: loading specification, preparation, validation."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from typing import Literal

import polars as pl

from avk.assumptions.context import AssumptionSpec, ScenarioVariable
from avk.assumptions.models import (
    CommissionAssumption,
    TabularAssumption,
)
from avk.inputs.policies import ModelPointAdapter
from avk.model.data import Table
from avk.outputs.names import output_name
from avk.outputs.schema import OutputSchema
from avk.products.authoring import AssumptionTables, DefinedProductFactory, layered, monthly_schema
from avk.products.registry import ProductFactory
from avk.products.term.bindings import SEX
from avk.products.unit_linked import features
from avk.products.unit_linked.bindings import (
    ASSET_CLASSES,
    ASSET_RETURNS_TABLE,
    CAPS_TABLE,
    CHARGE_COLUMNS,
    CODE,
    COMMISSIONS_TABLE,
    DISC_CAPS_TABLE,
    FUNDS_TABLE,
    HOLDINGS_TABLE,
    LAPSE_TABLE,
    MAX_FUND_SLOTS,
    MORTALITY_CHARGES_TABLE,
    POLICY_TABLE,
    RIY_CAPS_TABLE,
    SCALES_TABLE,
    STRATEGIES_TABLE,
    VARIANTS_TABLE,
    WITHDRAWALS_TABLE,
)
from avk.products.unit_linked.formulas import UnitLinked
from avk.products.unit_linked.ifrs17 import IfrsUnitLinked
from avk.products.unit_linked.output_columns import (
    BE_ONLY,
    CASHFLOWS,
    DECREMENTS,
    FEATURE_CASHFLOWS,
    FEATURE_DECREMENTS,
    HIGHEST_NAV,
    LAYERS,
    MCEV,
    RATIOS,
    SERIATIM,
)
from avk.products.unit_linked.preparation import (
    UnitLinkedModelPointAdapter,
    recognition_rows,
    require_run_type,
)
from avk.products.unit_linked.validation import UnitLinkedPolicyValidator

SCENARIOS = (
    ScenarioVariable("roi", "interest_rates", "ROI", "lag", months=1),
    ScenarioVariable("vroi", "interest_rates", "VROI", "lag", months=1),
    ScenarioVariable(
        "reference_forward", "interest_rates", "Reference Forward Rates", "lag", months=1
    ),
    *(ScenarioVariable(f"ret_{a}", ASSET_RETURNS_TABLE, a, "lag", months=1) for a in ASSET_CLASSES),
)


class UnitLinkedTableAssumption(TabularAssumption):
    """The unit-linked keyed and year-key tables; field rules live in `features.py`."""

    kind: Literal["ul_keyed", "ul_year_key"]


def _names(rules: tuple[features.FieldRule, ...]) -> tuple[str, ...]:
    return tuple(rule.name for rule in rules)


class UnitLinkedFactory(DefinedProductFactory):
    code = CODE
    policy_table = POLICY_TABLE
    companion_tables = (HOLDINGS_TABLE,)
    definition_class = UnitLinked
    # Without holdings the adapter only reads product codes (`companion_adapter`).
    adapter_class = UnitLinkedModelPointAdapter
    validator_class = UnitLinkedPolicyValidator
    parameter_column = CODE
    measurement_model = "VFA"
    supported_shocks = ProductFactory.supported_shocks | {"equity"}

    def capital_sources(self) -> dict[str, tuple[str, str | None]]:
        return {
            "bel_pp": ("gf_bel_pp", "mc"),
            "lives_end": ("lives_end", "mc"),
            "lives_begin": ("lives_begin", "mc"),
            "maturities": ("maturities", "mc"),
            "sum_assured": ("death_strain_pp", "mc"),
            "reins_sum_assured": ("no_reinsurance", "mc"),
            "sv": ("sv_non_unit_pp", "mc"),
            "bel": ("capital_bel_total", "mc"),
            "premium_income": ("premium_income", "mc"),
        }

    def assumption_spec(self) -> AssumptionSpec:
        tables = AssumptionTables(self.definition_class)
        for name, rules in (
            (FUNDS_TABLE, features.FUND_FIELDS),
            (VARIANTS_TABLE, features.VARIANT_FIELDS),
            (CAPS_TABLE, features.CAP_FIELDS),
        ):
            tables.add(
                name,
                UnitLinkedTableAssumption,
                "ul_keyed",
                "mixed",
                columns=_names(rules),
                below="error",
                above="error",
            )
        for logical, rules in (
            (SCALES_TABLE, features.SCALE_FIELDS),
            (DISC_CAPS_TABLE, features.DISC_CAP_FIELDS),
            (STRATEGIES_TABLE, features.STRATEGY_FIELDS),
        ):
            for rule in rules:
                preparation_only = logical == STRATEGIES_TABLE and rule.name != "share"
                tables.add(
                    f"{logical}/{rule.name}",
                    UnitLinkedTableAssumption,
                    "ul_year_key",
                    "mixed",
                    columns=(rule.name,),
                    logical_name=logical,
                    below="error" if preparation_only else None,
                    above="clamp" if preparation_only else None,
                )
        riy = _names(features.RIY_FIELDS)
        tables.add(RIY_CAPS_TABLE, UnitLinkedTableAssumption, "ul_year_key", "mixed", columns=riy)
        tables.age_sex("mortality", SEX)
        # Contractual charges per 1,000 of sum at risk: nonnegative amounts.
        tables.age_sex(MORTALITY_CHARGES_TABLE, CHARGE_COLUMNS, "amount")
        tables.year_channel(LAPSE_TABLE)
        tables.year_channel(WITHDRAWALS_TABLE)
        tables.year_channel(COMMISSIONS_TABLE, CommissionAssumption)
        tables.curve()
        tables.curve(ASSET_RETURNS_TABLE, ASSET_CLASSES)
        return AssumptionSpec(self.code, tables, SCENARIOS, parameter_column=self.parameter_column)

    def companion_adapter(
        self, tables: Mapping[str, Table], companions: Mapping[str, pl.DataFrame]
    ) -> ModelPointAdapter:
        return UnitLinkedModelPointAdapter(
            self.code,
            self.policy_table,
            tables,
            self.definition_class.FIELDS,
            companions[HOLDINGS_TABLE],
        )

    def output_schema(self, run_type: str) -> OutputSchema:
        """Decrements on every basis, cashflows and reserves on the reserving and
        best-estimate bases (the latter with the profit chain, segments and capital), and
        MCEV values on the market-consistent basis. The seriatim file holds step-0 reserves,
        values, the sum at risk and the annualised premium."""
        require_run_type(run_type)
        bases = tuple(LAYERS)
        return monthly_schema(
            (
                *layered("decrements", DECREMENTS, bases),
                *layered("cashflows", CASHFLOWS, ("reserving", "be")),
                *layered("cashflows", BE_ONLY, ("be",)),
                *layered("mcev", MCEV, ("mc",)),
                *layered("decrements", FEATURE_DECREMENTS, bases),
                *layered("cashflows", FEATURE_CASHFLOWS, bases),
            ),
            seriatim=tuple((name, column, basis, 0) for name, column, basis in SERIATIM),
        )

    def valuation_output_schema(self, run_type: str, points: pl.DataFrame) -> OutputSchema:
        schema = self.output_schema(run_type)
        enabled = points.select(
            (
                (pl.col("V_highest_nav_start_month") > 0)
                & pl.any_horizontal(
                    pl.col(f"Fund_{k}_Guarantee_Type") == 1 for k in range(1, MAX_FUND_SLOTS + 1)
                )
            ).any()
        ).item()
        if not enabled:
            return schema
        name, column = HIGHEST_NAV
        return replace(
            schema,
            entries=(
                *schema.entries,
                *((output_name(name, suffix), column, basis) for basis, suffix in LAYERS.items()),
            ),
        )

    def aggregate_ratios(self, schema: OutputSchema) -> dict[str, tuple[str, str, str, float]]:
        """Per-policy reserves and the BEL per policy: held amount over eligible lives."""
        return {
            output: (RATIOS[column][0], "eligible_reserve_lives", basis or "be", RATIOS[column][1])
            for output, column, basis in schema.entries
            if column in RATIOS
        }

    def table_rules(self) -> Mapping[str, tuple[features.FieldRule, ...]]:
        return {
            VARIANTS_TABLE: features.VARIANT_FIELDS,
            FUNDS_TABLE: features.FUND_FIELDS,
            STRATEGIES_TABLE: features.STRATEGY_FIELDS,
            CAPS_TABLE: features.CAP_FIELDS,
            SCALES_TABLE: features.SCALE_FIELDS,
            DISC_CAPS_TABLE: features.DISC_CAP_FIELDS,
            RIY_CAPS_TABLE: features.RIY_FIELDS,
        }


class IfrsUnitLinkedFactory(UnitLinkedFactory):
    definition_class = IfrsUnitLinked
    recognition_issue_month_only = True

    def recognition_tables(
        self,
        policies: pl.DataFrame,
        companions: Mapping[str, pl.DataFrame],
        snapshot_date: date,
    ) -> tuple[pl.DataFrame, Mapping[str, pl.DataFrame]]:
        rows, holdings = recognition_rows(policies, companions[HOLDINGS_TABLE], snapshot_date)
        return rows, {HOLDINGS_TABLE: holdings}

    def recognition_validator(self) -> UnitLinkedPolicyValidator:
        return UnitLinkedPolicyValidator(self.code, recognition=True)

    def output_schema(self, run_type: str) -> OutputSchema:
        if run_type != "IFRS17":
            return super().output_schema(run_type)
        return monthly_schema(())
