"""The run file's `Solvency_II` block and the rule version of a valuation date."""

from datetime import date
from typing import Annotated, Literal

from pydantic import Field, model_validator

from avk.inputs.registry import FrozenSpec

type RuleVersion = Literal["before_2027", "from_2027"]

# Directive (EU) 2025/2 and Delegated Regulation (EU) 2026/269 apply from this date.
NEW_RULES = date(2027, 1, 30)

Rate = Annotated[float, Field(gt=-1, lt=1, allow_inf_nan=False)]
Amount = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Share = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class CurveFile(FrozenSpec):
    """Where the published rates are: EIOPA's workbook, or a CSV of maturities and rates."""

    path: str = Field(alias="Path", min_length=1)
    column: str | None = Field(None, alias="Column", min_length=1)
    phasing_in: bool = Field(False, alias="Phasing_In")


class VolatilityAdjustment(FrozenSpec):
    """The insurer's own adjustment, from 2027. What the curve file states can be left out."""

    sensitivity_ratio: Share = Field(alias="Sensitivity_Ratio")
    risk_corrected_spread: Rate | None = Field(None, alias="Risk_Corrected_Spread")
    macro_adjustment: Share = Field(0.0, alias="Macro_Adjustment")
    first_smoothing_point: int | None = Field(None, alias="First_Smoothing_Point", ge=1)
    ultimate_forward_rate: Rate | None = Field(None, alias="Ultimate_Forward_Rate")
    last_liquid_forward_rate: Rate | None = Field(None, alias="Last_Liquid_Forward_Rate")
    last_forward_weight: Share | None = Field(None, alias="Last_Forward_Weight")
    convergence_speed: float | None = Field(None, alias="Convergence_Speed", gt=0, le=1)


class PastYears(FrozenSpec):
    """What operational risk needs of the 12 months before the valuation date and of the 12 before
    those, gross of reinsurance (DR 204)."""

    premiums: Amount = Field(alias="Premiums")
    premiums_before: Amount = Field(alias="Premiums_Year_Before")
    linked_premiums: Amount = Field(0.0, alias="Unit_Linked_Premiums")
    linked_premiums_before: Amount = Field(0.0, alias="Unit_Linked_Premiums_Year_Before")
    linked_expenses: Amount = Field(0.0, alias="Unit_Linked_Expenses")


class HealthSettings(FrozenSpec):
    """The riders that are health business, and the accident ratio of the insured persons' country
    in Annex XVI."""

    products: tuple[str, ...] = Field(alias="Products", min_length=1)
    mass_accident: float = Field(alias="Mass_Accident_Ratio", gt=0, le=0.1)


class CapitalSettings(FrozenSpec):
    """What the standard formula needs to know beyond the policies. An empty block will do."""

    # The annuities that law or the insured's health can raise (DR 141).
    revision: tuple[str, ...] = Field((), alias="Annuities_Open_To_Revision")
    # The products sold to groups of the kind in DR 142(6)(a).
    group_business: tuple[str, ...] = Field((), alias="Group_Business")
    health: HealthSettings | None = Field(None, alias="Health", exclude_if=lambda v: v is None)
    assets: str | None = Field(None, alias="Assets", min_length=1)
    symmetric_adjustment: Rate | None = Field(None, alias="Symmetric_Adjustment")
    past: PastYears | None = Field(None, alias="Past_Years")
    # The share of a loss on participating business that lower future bonuses would absorb.
    bonus_cut: Share = Field(0.0, alias="Bonus_Cut")
    tax_rate: Share = Field(0.0, alias="Tax_Rate")
    net_deferred_tax_liability: Amount = Field(0.0, alias="Net_Deferred_Tax_Liability")
    supported_tax_relief: Amount = Field(0.0, alias="Supported_Future_Tax_Relief")
    # In the run's currency. The law states it in euro.
    mcr_floor: Amount | None = Field(None, alias="Minimum_Capital_Floor")


class BalanceSettings(FrozenSpec):
    """What the balance sheet needs that no policy tells. An empty block will do."""

    other_assets: Amount = Field(0.0, alias="Other_Assets")
    other_liabilities: Amount = Field(0.0, alias="Other_Liabilities")
    net_deferred_tax_asset: Amount = Field(0.0, alias="Net_Deferred_Tax_Asset")
    subordinated_tier_1: Amount = Field(0.0, alias="Subordinated_Tier_1")
    subordinated_tier_2: Amount = Field(0.0, alias="Subordinated_Tier_2")
    subordinated_tier_3: Amount = Field(0.0, alias="Subordinated_Tier_3")
    own_shares: Amount = Field(0.0, alias="Own_Shares")
    foreseeable_dividends: Amount = Field(0.0, alias="Foreseeable_Dividends")
    # The Solvency II run file of an earlier date, for the movement since then.
    opening_run: str | None = Field(None, alias="Opening_Run", min_length=1)


# Two pairs at least: one pair cannot tell its own sampling error.
PathCount = Annotated[int, Field(strict=True, ge=4, multiple_of=2)]
NonNegative = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]


class Guarantees(FrozenSpec):
    """Paths of rates and fund returns for the time value of guarantees."""

    paths: PathCount = Field(alias="Paths")
    paths_for_capital: PathCount | None = Field(None, alias="Paths_For_Capital")
    file: str | None = Field(None, alias="File", min_length=1)
    seed: int | None = Field(None, alias="Seed", ge=0, strict=True)
    interest_volatility: NonNegative | None = Field(None, alias="Interest_Volatility")
    assets: str | None = Field(None, alias="Assets", min_length=1)
    correlations: str | None = Field(None, alias="Correlations", min_length=1)
    participating_shares: str | None = Field(
        None, alias="Participating_Shares", pattern=r"^ret_\w+$", exclude_if=lambda v: v is None
    )
    mean_reversion: NonNegative | None = Field(None, alias="Mean_Reversion")

    @model_validator(mode="after")
    def _source(self) -> "Guarantees":
        if self.paths_for_capital and self.paths_for_capital > self.paths:
            raise ValueError("Paths_For_Capital cannot exceed Paths")
        if bool(self.assets) != bool(self.correlations):
            raise ValueError("Supply Assets and Correlations together")
        if self.assets and self.interest_volatility is not None:
            raise ValueError("Leave out Interest_Volatility when supplying Assets")
        for value in (self.seed, self.mean_reversion, self.assets or self.interest_volatility):
            if (value is None) != (self.file is not None):
                raise ValueError(
                    "Supply File alone, or Seed and Mean_Reversion with either "
                    "Interest_Volatility or Assets and Correlations"
                )
        return self


class SolvencySettings(FrozenSpec):
    guarantees: Guarantees | None = Field(
        None, alias="Guarantees", exclude_if=lambda value: value is None
    )
    currency: str = Field(alias="Currency", pattern=r"^[A-Z]{3}$")
    curve: CurveFile = Field(alias="Curve")
    rule_version: RuleVersion | None = Field(None, alias="Rule_Version")
    volatility_adjustment: Literal["published"] | VolatilityAdjustment | None = Field(
        None, alias="Volatility_Adjustment"
    )
    reinsurer_default_probability: float | None = Field(
        None, alias="Reinsurer_Default_Probability", ge=0, lt=1, allow_inf_nan=False
    )
    # A CSV of year and capital: the capital of DR 38 at the end of each future year.
    risk_margin_capital: str | None = Field(None, alias="Risk_Margin_Capital", min_length=1)
    capital: CapitalSettings | None = Field(None, alias="Capital")
    balance: BalanceSettings | None = Field(
        None, alias="Balance_Sheet", exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def _balance_needs_capital(self) -> "SolvencySettings":
        if self.balance is not None and self.capital is None:
            raise ValueError("Balance_Sheet is set and Capital is missing. Supply a Capital block")
        if (
            self.balance
            and self.capital
            and self.balance.net_deferred_tax_asset
            and self.capital.net_deferred_tax_liability
        ):
            raise ValueError(
                f"Balance_Sheet.Net_Deferred_Tax_Asset is {self.balance.net_deferred_tax_asset} "
                f"and Capital.Net_Deferred_Tax_Liability is "
                f"{self.capital.net_deferred_tax_liability}. "
                "Set one to zero"
            )
        return self

    def version(self, valuation_date: date) -> RuleVersion:
        """The version the run file names, else the one in force on the valuation date."""
        if self.rule_version is not None:
            return self.rule_version
        return "from_2027" if valuation_date >= NEW_RULES else "before_2027"
