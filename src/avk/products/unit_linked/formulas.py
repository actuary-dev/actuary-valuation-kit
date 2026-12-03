"""Unit-linked insurance: composition and model-point contract."""

from avk.model.lang import Component, UnitLinkedProduct, curve, table
from avk.products.unit_linked.capital import UnitLinkedCapital
from avk.products.unit_linked.decrements import UnitLinkedDecrements, year_table
from avk.products.unit_linked.dpf import DiscontinuedFund
from avk.products.unit_linked.expenses import FeatureExpenses
from avk.products.unit_linked.fund_slots import SLOTS, FundedSlots, FundSlots, SettlementSlots
from avk.products.unit_linked.general_fund import FeatureGeneralFundCashflows
from avk.products.unit_linked.mcev import UnitLinkedMarketConsistentValue
from avk.products.unit_linked.paid_up import PaidUpCashflows
from avk.products.unit_linked.pension import Pension
from avk.products.unit_linked.profit import FeatureUnitSegmentProfit, UnitLinkedProfit
from avk.products.unit_linked.reserves import GeneralFundReserves
from avk.products.unit_linked.settlement import Settlement
from avk.products.unit_linked.stress_sources import UnitLinkedStressSources

# Formula modules import only the authoring API, so the model-point contract is spelled
# here; tests tie ASSETS, VARIANT_FEATURES and SLOTS to `bindings` and `features`.
ASSETS = (
    "eq_large",
    "eq_mid",
    "eq_small",
    "eq_global",
    "gov_long",
    "gov_short",
    "corp_bond",
    "money_market",
    "gold",
    "real_assets",
)
VARIANT_FEATURES = (
    "single_premium",
    "death_benefit_type",
    "min_db_premium_multiple",
    "lock_in_months",
    "dpf_enabled",
    "rpu_mode",
    "revival_period_months",
    "pw_allowed",
    "pw_start_year",
    "pw_reduces_sa",
    "loyalty_on",
    "loyalty_basis",
    "loyalty_start_year",
    "loyalty_requires_full_premiums",
    "guaranteed_addition_rate",
    "romc_fraction",
    "ropac_fraction",
    "roadmin_fraction",
    "gmmb_on",
    "gmmb_premium_multiple",
    "guarantee_charge",
    "admin_escalation",
    "mortality_charge_multiplier",
    "disc_ap_threshold",
    "auto_rebalance",
    "riy_additions_on",
    "topup_on",
    "topup_sa_multiple",
    "topup_lock_in_months",
    "switch_charge",
    "highest_nav_start_month",
    "pfb_on",
    "pfb_sar_rate",
    "settlement_on",
    "settlement_instalments",
    "settlement_frequency",
    "settlement_take_up",
    "pension_on",
    "pension_commutation_fraction",
)
REGIME_FIELDS = ("dpf_min_rate", "dpf_fmc_max", "caps_apply")
SLOT_FIELDS = (
    "Present",
    "Fund_Index",
    "Allocation",
    "Value",
    "FMC",
    "Alpha",
    *(f"W_{a}" for a in ASSETS),
    "Premiums_Allocated",
    "Guaranteed_Price",
    "Topup_Value",
    "Selectable",
    "Unit_Price",
    "Guarantee_Type",
)
POLICY_FIELDS = (
    "Variant_Id",
    "Regime_Id",
    "Duration_in_Months",
    "Age_at_Entry",
    "Gender_Code",
    "Smoker_Code",
    "Charge_Column",
    "Distribution_Channel",
    "Policy_Term",
    "Premium_Payment_Term",
    "Premium_Frequency",
    "Annualised_Premium",
    "Instalment_Premium",
    "Instalments_Payable",
    "Sum_Assured",
    "EMR",
    "Flat_Extra",
    "Flat_Extra_Term_Months",
    "Policy_Status",
    "Paid_Up_Sum_Assured",
    "Premiums_Paid_To_Date",
    "Instalments_Paid",
    "PAC_To_Date",
    "Admin_To_Date",
    "MC_To_Date",
    "GC_To_Date",
    "Loyalty_To_Date",
    "PW_To_Date",
    "PW_Current_Year",
    "PW_Previous_Year",
    "FV_Sum_Current_Year",
    "Disc_Charge_Paid",
    "Single_Top_Up_Premium",
    "Single_Top_Up_Policy_Month",
    "Regular_Top_Up_Premium",
    "Top_Up_Premiums_Paid_To_Date",
    "Last_Top_Up_Policy_Month",
    "Strategy_Id",
    "Strategy_Mode",
    "Strategy_Source_Slot",
    "Strategy_Amount",
    *(f"Strategy_Target_{k}" for k in range(1, SLOTS + 1)),
)
FIELDS = (
    *POLICY_FIELDS,
    *(f"V_{name}" for name in VARIANT_FEATURES),
    *(f"R_{name}" for name in REGIME_FIELDS),
    "DPF_Value",
    "DPF_FMC",
    "DPF_Alpha",
    *(f"DPF_W_{a}" for a in ASSETS),
    *(f"Fund_{k}_{name}" for k in range(1, SLOTS + 1) for name in SLOT_FIELDS),
)


class PolicyTime(Component):
    """Policy month, policy year and attained age."""

    def policy_month(self, t):
        """Months since the policy started: those already elapsed plus the projection month."""
        return self.policy.Duration_in_Months + t

    def policy_year(self, t):
        """Policy year, from 1."""
        return (self.policy_month(t) - 1) // 12 + 1

    def age(self, t):
        """Age: entry age plus completed policy years."""
        return self.policy.Age_at_Entry + (self.policy_month(t) - 1) // 12


class OpeningFunds(Component):
    """The funds held at the valuation date (projection step 0 only)."""

    def opening_dpf_fund(self, t):
        """The value held in the Discontinued Policy Fund at the valuation instant."""
        return self.policy.DPF_Value * (t == 0)

    def annualised_premium(self, t):
        """The policy's annualised premium (the single premium for single-premium policies)."""
        return self.policy.Annualised_Premium


class UnitLinked(
    PolicyTime,
    OpeningFunds,
    UnitLinkedDecrements,
    Pension,
    Settlement,
    FundSlots,
    FundedSlots,
    SettlementSlots,
    DiscontinuedFund,
    PaidUpCashflows,
    FeatureExpenses,
    FeatureGeneralFundCashflows,
    GeneralFundReserves,
    FeatureUnitSegmentProfit,
    UnitLinkedProfit,
    UnitLinkedCapital,
    UnitLinkedMarketConsistentValue,
    UnitLinkedStressSources,
    UnitLinkedProduct,
):
    CODE, LABEL, BASES = "UNIT_LINKED", "Unit-linked insurance", ("reserving", "be", "mc")
    FIELDS = FIELDS

    # Tables used in preparation and bindings for later phases.
    funds = table("ul_funds", axes=())
    variants = table("ul_variants", axes=())
    regulatory_caps = table("ul_regulatory_caps", axes=())
    cap_disc_pct_low = year_table("ul_disc_charge_caps/disc_pct_low", "Regime_Id")
    cap_disc_cap_low = year_table("ul_disc_charge_caps/disc_cap_low", "Regime_Id")
    cap_disc_pct_high = year_table("ul_disc_charge_caps/disc_pct_high", "Regime_Id")
    cap_disc_cap_high = year_table("ul_disc_charge_caps/disc_cap_high", "Regime_Id")
    riy_max = year_table("ul_riy_caps", "Regime_Id")
    interest_curve = curve("interest_rates")
    asset_returns = curve("ul_asset_returns")
