"""US GAAP run file and table headings."""

from datetime import date
from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, model_validator

from avk.inputs.registry import FrozenSpec
from avk.products.us_annuity.bindings import FIXED, INCOME
from avk.products.us_life.bindings import LEVEL_TERM, WHOLE_LIFE
from avk.products.us_universal_life.bindings import CODE
from avk.runs.us_settings import Amount

type Rate = Annotated[Amount, Field(gt=-1)]
KEY = ("Product", "Issue_Year", "Group")
CLOSING = "us_gaap_closing"
MOVEMENT = "us_gaap_movement"
BALANCES = ("LFPB_Locked", "DPL", "DAC")
UL = CODE
ACCOUNTS = (FIXED, UL)
ELIGIBLE = (LEVEL_TERM, WHOLE_LIFE, INCOME, *ACCOUNTS)
ACCOUNT_STEPS = ("Deposits", "Charges", "Account_Exits", "Assessments")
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
    "Exit_Write_Off",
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


def account_balances(code: str) -> tuple[str, ...]:
    if code == UL:
        return ("Account_Balance", "Additional_Liability", "DAC")
    return ("Account_Balance", "DAC")


class GaapSettings(FrozenSpec):
    no_lapse_only: bool = Field(
        False, alias="No_Lapse_Only", strict=True, exclude_if=lambda v: not v
    )
    locked_rates: dict[int, Rate] = Field(default_factory=dict, alias="Locked_Rates")
    current_curve: tuple[Rate, ...] = Field((), alias="Current_Curve")
    earned_rate: Rate | None = Field(None, alias="Earned_Rate", exclude_if=lambda v: v is None)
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
