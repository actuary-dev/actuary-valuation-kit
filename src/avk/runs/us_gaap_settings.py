"""US GAAP run file and table headings."""

from datetime import date
from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, model_validator

from avk.inputs.registry import FrozenSpec
from avk.runs.us_settings import Amount

type Rate = Annotated[Amount, Field(gt=-1)]
KEY = ("Product", "Issue_Year", "Group")
CLOSING = "us_gaap_closing"
MOVEMENT = "us_gaap_movement"
BALANCES = ("LFPB_Locked", "DPL", "DAC")
STEPS = (
    "Opening",
    "Assumptions",
    "Experience",
    "New_Business",
    "Interest",
    "Net_Premiums",
    "Benefits",
    "Release",
    "Deferrable",
    "Amortisation",
    "Closing_Locked",
    "Discount_Rate",
    "Closing_Current",
)
OUTPUTS = (
    CLOSING,
    MOVEMENT,
    *KEY,
    "Date",
    "Policies",
    "Locked_Rate",
    "AccB",
    "AccP",
    "AccLP",
    "AccU",
    "PVB_Locked",
    "PVP_Locked",
    "PVB_Current",
    "PVP_Current",
    "Net_Premium_Ratio",
    *BALANCES,
    "LFPB_Current",
    "AOCI",
    "PVLP",
    "PVU",
    "Release_Rate",
    "Note",
    "Balance",
    *STEPS,
)


class GaapSettings(FrozenSpec):
    locked_rates: dict[int, Rate] = Field(alias="Locked_Rates")
    current_curve: tuple[Rate, ...] = Field(alias="Current_Curve")
    group_field: str | None = Field(None, alias="Group_Field")
    opening_table: Path | None = Field(None, alias="Opening_Table")
    opening_folder: Path | None = Field(None, alias="Opening_Folder")
    opening_date: date | None = Field(None, alias="Opening_Date")
    actuals: Path | None = Field(None, alias="Actuals")

    @model_validator(mode="after")
    def one_opening(self) -> Self:
        if (
            sum(x is not None for x in (self.opening_table, self.opening_folder, self.opening_date))
            > 1
        ):
            raise ValueError("Choose one of Opening_Table, Opening_Folder and Opening_Date")
        return self
