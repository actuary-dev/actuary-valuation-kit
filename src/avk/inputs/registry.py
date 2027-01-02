"""Frozen, strictly parsed per-run input locations."""

from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class FrozenSpec(BaseModel):
    # A rejected value may be a secret in the wrong field, so errors name the field, never
    # the value.
    model_config = ConfigDict(
        frozen=True, extra="forbid", populate_by_name=True, hide_input_in_errors=True
    )


class Location(FrozenSpec):
    source: Literal["csv", "parquet", "sql", "generator"] = Field("csv", alias="Source")
    path: str | None = Field(None, alias="Path")
    format: str | None = Field(None, alias="Format")
    connection: str | None = Field(None, alias="Connection")
    table: str | None = Field(None, alias="Table")
    query: str | None = Field(None, alias="Query")
    generator: str | None = Field(None, alias="Generator")
    settings: dict[str, Any] = Field(default_factory=dict, alias="Settings")

    @model_validator(mode="after")
    def location_required(self) -> Self:
        if self.source in ("csv", "parquet") and not self.path:
            raise ValueError("Path is required for a file input")
        if self.source == "sql" and (not self.connection or bool(self.table) == bool(self.query)):
            raise ValueError("SQL needs Connection and exactly one of Table or Query")
        if self.source == "generator" and not self.generator:
            raise ValueError("Generator is required")
        return self


class Connection(FrozenSpec):
    kind: str = Field(alias="Kind")
    host: str = Field(alias="Host")
    database: str = Field(alias="Database")
    port: int | None = Field(None, alias="Port")


class InputSpec(FrozenSpec):
    tables: str | None = Field(None, alias="Tables")
    replace: dict[str, str | Location] = Field(default_factory=dict, alias="Replace")
    scenarios: Location | None = Field(None, alias="Scenarios")
    connections: dict[str, Connection] = Field(default_factory=dict, alias="Connections")


BUILTIN_FORMATS = {
    "mortality": "avk_mortality_v1",
    "reinsurance_mortality": "avk_mortality_v1",
    "reinsurance_mortality_credit_life": "avk_mortality_v1",
    "mortality_loadings_term": "avk_bands_v1",
    "mortality_loadings_credit_life": "avk_mortality_v1",
    "reinsurance_mortality_loadings_term": "avk_bands_v1",
    "morbidity": "avk_morbidity_v1",
    "reinsurance_morbidity": "avk_morbidity_v1",
    "lapse_rates_term": "avk_lapse_v1",
    "lapse_rates_credit_life": "avk_lapse_v1",
    "commissions_term": "avk_commission_v1",
    "commissions_credit_life": "avk_commission_v1",
    "interest_rates": "avk_curves_v1",
    "ifrs17_interest_rates": "avk_curves_v1",
    "premium_frequency_factors": "avk_frequencies_v1",
    "product_parameters": "avk_parameters_v1",
    **{f"expenses_{f}": "avk_expenses_v1" for f in ("term", "rider", "credit_life")},
    **{f"ifrs17_initial_expenses_{f}": "avk_expenses_v1" for f in ("term", "rider", "credit_life")},
    **{f"ifrs17_renewal_expenses_{f}": "avk_expenses_v1" for f in ("term", "rider", "credit_life")},
    **{name: "avk_ul_keyed_v1" for name in ("ul_funds", "ul_variants", "ul_regulatory_caps")},
    **{
        name: "avk_ul_year_key_v1"
        for name in ("ul_charge_scales", "ul_disc_charge_caps", "ul_riy_caps", "ul_strategies")
    },
    "mortality_charges_ul": "avk_mortality_v1",
    "lapse_rates_ul": "avk_lapse_v1",
    "partial_withdrawals_ul": "avk_lapse_v1",
    "commissions_ul": "avk_commission_v1",
    "ul_asset_returns": "avk_curves_v1",
    **{
        name: "avk_ul_keyed_v1"
        for name in ("par_variants", "par_bonus_rates", "par_regulation", "par_fund_mix")
    },
    **{name: "avk_ul_year_key_v1" for name in ("par_bonus_scales", "par_gsv_scales")},
    "par_scenario_paths": "avk_par_scenario_paths_v1",
    "par_declared_rates": "avk_calendar_key_v1",
    "par_fund_curves": "avk_curves_v1",
    "par_spot_rates": "avk_curves_v1",
    "lapse_rates_par": "avk_lapse_v1",
    "commissions_par": "avk_commission_v1",
    "surrender_rates_nonpar_savings": "avk_lapse_v1",
    "commissions_nonpar_savings": "avk_commission_v1",
    "surrender_values_nonpar_savings": "avk_ul_year_key_v1",
    "expenses_nonpar_savings": "avk_expenses_v1",
    "surrender_rates_deferred_annuity": "avk_lapse_v1",
    "surrender_charges_deferred_annuity": "avk_lapse_v1",
    "commissions_deferred_annuity": "avk_commission_v1",
    "annuity_factors_deferred_annuity": "avk_ul_year_key_v1",
    "coi_rates_us_universal_life": "avk_mortality_v1",
    "maximum_coi_rates_us_universal_life": "avk_mortality_v1",
    "guarantee_coi_rates_us_universal_life": "avk_mortality_v1",
    "guarantee_lapses_us_universal_life": "avk_lapse_v1",
    "surrender_rates_us_universal_life": "avk_lapse_v1",
    "surrender_charges_us_universal_life": "avk_lapse_v1",
    "commissions_us_universal_life": "avk_commission_v1",
    "premium_patterns_us_universal_life": "avk_ul_year_key_v1",
    "expenses_us_universal_life": "avk_expenses_v1",
    "coi_rates_universal_life": "avk_mortality_v1",
    "surrender_rates_universal_life": "avk_lapse_v1",
    "surrender_charges_universal_life": "avk_lapse_v1",
    "commissions_universal_life": "avk_commission_v1",
    "premium_patterns_universal_life": "avk_ul_year_key_v1",
    "expenses_universal_life": "avk_expenses_v1",
    **{
        name: "avk_mortality_v1"
        for name in ("us_mortality", "us_valuation_mortality", "renewal_premiums_us_term")
    },
    "us_valuation_rates": "avk_calendar_key_v1",
    "level_end_lapses_us_term": "avk_ul_year_key_v1",
    "level_end_mortality_us_term": "avk_ul_year_key_v1",
    **{name: "avk_lapse_v1" for name in ("lapse_rates_us_term", "surrender_rates_us_whole_life")},
    **{f"commissions_us_{name}": "avk_commission_v1" for name in ("term", "whole_life")},
    **{f"expenses_us_{name}": "avk_expenses_v1" for name in ("term", "whole_life")},
    **{
        f"us_annuity_{name}": "avk_mortality_v1"
        for name in ("valuation_mortality", "mortality_improvement")
    },
    **{f"surrender_{name}_us_fixed_annuity": "avk_lapse_v1" for name in ("rates", "charges")},
    "guarantee_end_surrenders_us_fixed_annuity": "avk_ul_year_key_v1",
    **{f"us_{name}_annuity_valuation_rates": "avk_calendar_key_v1" for name in ("fixed", "income")},
}
