"""Run settings for the United States annuity reserve."""

from datetime import date
from pathlib import Path
from typing import Self

from pydantic import Field, model_validator

from avk.inputs.registry import FrozenSpec
from avk.products.us_annuity.bindings import INCOME
from avk.runs.us_settings import Amount, AssetTerm, Rate


class AnnuitySettings(FrozenSpec):
    principle_based_from: date | None = Field(
        None, alias="Principle_Based_From", ge=date(2026, 1, 1), le=date(2029, 1, 1)
    )
    scenarios: Path | None = Field(None, alias="Scenario_File")
    exclusion_scenarios: Path | None = Field(None, alias="Exclusion_Scenario_File")
    starting_yield: Rate = Field(alias="Starting_Yield")
    asset_term: AssetTerm = Field(alias="Asset_Term_Years")
    spread: Rate = Field(alias="Reinvestment_Spread")
    alternative_spread: Rate | None = Field(None, alias="Alternative_Spread")
    interest_maintenance_reserve: dict[str, Amount] = Field(
        {}, alias="Interest_Maintenance_Reserve"
    )
    exclusion_test: bool = Field(False, alias="Exclusion_Test", strict=True)
    exclusion_limit: Amount | None = Field(None, alias="Exclusion_Limit")
    improvement_change: Amount | None = Field(None, alias="Improvement_Change")
    single_scenario_products: tuple[str, ...] = Field((), alias="Single_Scenario_Products")
    aggregate: bool = Field(False, alias="Aggregate", strict=True)

    @model_validator(mode="after")
    def tests(self) -> Self:
        if set(self.single_scenario_products) - {INCOME}:
            raise ValueError(
                "Only US_INCOME_ANNUITY can be in Single_Scenario_Products. "
                "Fixed annuity surrenders depend on interest rates."
            )
        if self.exclusion_limit is not None and not 0 <= self.exclusion_limit <= 0.06:
            raise ValueError("Set Exclusion_Limit between 0 and 0.06")
        if self.improvement_change is not None and self.improvement_change < 0.01:
            raise ValueError("Set Improvement_Change to at least 0.01")
        if self.exclusion_test or self.single_scenario_products:
            if self.exclusion_limit is None:
                raise ValueError("Set Exclusion_Limit to 0.06 or your smaller materiality limit")
            if self.exclusion_test and self.improvement_change is None:
                raise ValueError(
                    "Set Improvement_Change to 0.01 or your larger mortality improvement margin"
                )
            if self.exclusion_scenarios is None:
                raise ValueError("Set Exclusion_Scenario_File to the file of 16 test scenarios")
        return self
