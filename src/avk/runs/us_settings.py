"""The `US_Reserves` settings of a run file: docs/united-states.md explains each one."""

from pathlib import Path
from typing import Annotated

from pydantic import Field

from avk.inputs.registry import FrozenSpec

AssetTerm = Annotated[int, Field(ge=1, le=30, strict=True)]
Rate = Annotated[float, Field(gt=-1, lt=1, allow_inf_nan=False)]
Amount = Annotated[float, Field(allow_inf_nan=False)]


class UsReserveSettings(FrozenSpec):
    exclusion_scenarios: Path = Field(alias="Exclusion_Scenario_File")
    scenarios: Path | None = Field(None, alias="Scenario_File")
    starting_yield: Rate = Field(alias="Starting_Yield")
    asset_term: AssetTerm = Field(alias="Asset_Term_Years")
    spread: Rate = Field(alias="Reinvestment_Spread")
    alternative_spread: Rate | None = Field(None, alias="Alternative_Spread")
    starting_assets: dict[str, Annotated[Amount, Field(ge=0)]] = Field({}, alias="Starting_Assets")
    interest_maintenance_reserve: dict[str, Amount] = Field(
        {}, alias="Interest_Maintenance_Reserve"
    )
    additional_amount: dict[str, Amount] = Field({}, alias="Additional_Amount")
    exclude_deterministic: bool = Field(False, alias="Exclude_Deterministic_Reserve", strict=True)

    def unknown_products(self, codes: tuple[str, ...]) -> list[str]:
        """Products that an amount names and the run does not value."""
        named = (self.starting_assets, self.interest_maintenance_reserve, self.additional_amount)
        return sorted({code for amounts in named for code in amounts} - set(codes))
