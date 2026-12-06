"""Participating endowment: composition and model-point contract."""

from avk.model.lang import (
    ParticipatingProduct,
    at_basis,
    curve,
    int_axis,
    keymap,
    override,
    param,
    scen,
    table,
)
from avk.products.participating.asset_share import AssetShare
from avk.products.participating.bonus import Bonus
from avk.products.participating.capital import Capital
from avk.products.participating.cashflows import Cashflows
from avk.products.participating.decrements import Decrements
from avk.products.participating.guarantee import UnitGuarantee
from avk.products.participating.ifrs17 import IfrsMeasurement
from avk.products.participating.mcev import MarketConsistentValue
from avk.products.participating.paid_up import PaidUp
from avk.products.participating.par_fund import ParFund
from avk.products.participating.reserves import Reserves
from avk.products.participating.supportability import Supportability
from avk.products.participating.surrender import SurrenderAtClaim, SurrenderScales
from avk.products.participating.time import PolicyClock, PolicyFlags

# Formula modules import only the authoring API, so the model-point contract is spelled
# here; tests tie VARIANT_FEATURES, BONUS_FEATURES and REGIME_FIELDS to `features`.
MODES = ("annual", "half_yearly", "quarterly", "monthly")
VARIANT_FEATURES = (
    "benefit_form",
    "min_entry_age",
    "max_entry_age",
    "max_maturity_age",
    "min_term",
    "max_term",
    "limited_ppt_1",
    "limited_ppt_2",
    "limited_ppt_3",
    "limited_ppt_4",
    "min_sum_assured",
    *(f"min_premium_{mode}" for mode in MODES),
    *(f"modal_factor_{mode}" for mode in MODES),
    "interim_bonus_on",
    "terminal_bonus_first_year",
    "bonus_sv_first_year",
    "bonus_sv_start_rate",
    "bonus_sv_maturity_rate",
    "ssv_basis",
)
BONUS_FEATURES = (
    "rate_reserving",
    "rate_be",
    "rate_mc",
    "payout_target",
    "bonus_mode",
    "estate_absorbs",
    "coverage_unit_basis",
    "dynamic_bonus",
    "rule_sensitivity",
    "rule_max_cut",
    "rule_max_rise",
    "rule_rate_floor",
    "rule_rate_cap",
    "rule_rate_step",
    "dynamic_lapses",
)
REGIME_FIELDS = (
    "death_premium_floor",
    "paid_up_years",
    "revival_years",
    "policyholder_share",
    "shareholder_fraction",
    "solvency_factor_reserve",
    "solvency_factor_sum_at_risk",
    "control_level",
    "reserve_floor",
    "gsv_prescribed_years",
    "gsv_final_rate",
    "gsv_final_years",
)
FUND_FIELDS = ("equity_weight", "expected_return")
POLICY_FIELDS = (
    "Variant_Id",
    "Regime_Id",
    "Duration_in_Months",
    "Age_at_Entry",
    "Gender_Code",
    "Smoker_Code",
    "Mortality_Column",
    "Distribution_Channel",
    "Policy_Term",
    "Premium_Payment_Term",
    "Policy_Term_Months",
    "Premium_Term_Months",
    "Premium_Frequency",
    "Instalment_Gap",
    "Modal_Factor",
    "Annualised_Premium",
    "Instalment_Premium",
    "Instalments_Payable",
    "Sum_Assured",
    "EMR",
    "Flat_Extra",
    "Flat_Extra_Term_Months",
    "Policy_Status",
    "Is_Paid_Up",
    "Is_Revived",
    "Paid_Up_Sum_Assured",
    "Paid_Up_Proportion",
    "Premiums_Paid_To_Date",
    "Instalments_Paid",
    "Vested_Bonus",
    "Opening_Asset_Share",
    "Asset_Share_Scaling",
    "Death_Benefit_Multiple",
    "Nonfinancial_Capital",
    "Nonhedgeable_Capital",
)
INTEGER_FIELDS = (
    "Variant_Id",
    "Regime_Id",
    "Duration_in_Months",
    "Age_at_Entry",
    "Gender_Code",
    "Smoker_Code",
    "Mortality_Column",
    "Distribution_Channel",
    "Policy_Term",
    "Premium_Payment_Term",
    "Policy_Term_Months",
    "Premium_Term_Months",
    "Premium_Frequency",
    "Instalment_Gap",
    "Instalments_Payable",
    "Flat_Extra_Term_Months",
    "Is_Paid_Up",
    "Is_Revived",
    "Instalments_Paid",
)
FIELDS = (
    *POLICY_FIELDS,
    *(f"V_{name}" for name in VARIANT_FEATURES),
    *(f"B_{name}" for name in BONUS_FEATURES),
    "B_rate_be_derived",
    *(f"R_{name}" for name in REGIME_FIELDS),
    *(f"F_{name}" for name in FUND_FIELDS),
)
# Product parameters (column PARTICIPATING of `product_parameters`); tests tie this tuple to
# `bindings.PARAMETERS`.
PARAMETERS = (
    "mortality_experience_pct",
    "female_setback_years",
    "smoker_loading",
    "reserving_margin_mortality",
    "paid_up_surrender_rate",
    "dyn_lapse_cut_slope",
    "dyn_lapse_rise_slope",
    "dyn_lapse_mult_floor",
    "dyn_lapse_mult_cap",
    "cash_take_up",
    "reserving_margin_lapse",
    "acquisition_expense_fixed",
    "acquisition_expense_pct_ap",
    "maintenance_expense_pa",
    "claim_expense",
    "expense_inflation",
    "pricing_expense_uplift",
    "reserving_margin_expense",
    "reserving_margin_inflation",
    "valuation_rate",
    "investment_expense",
    "tax_rate",
    "hurdle_rate",
    "ifrs17_coc_rate",
    "ifrs17_ra_discount_rate",
    "contingency_rate",
    "ssv_comparator_rate",
    "opening_estate_per_policy",
    "opening_estate_pct_reserve",
    "nh_capital_flat",
    "nh_capital_ratio",
    "nf_capital_flat",
    "nf_capital_ratio",
    "nsp_threshold",
    "stress_capital_source",
    "historic_fund_return",
    "stress_mortality_level",
    "stress_mortality_catastrophe",
    "stress_lapse_up",
    "stress_lapse_down",
    "stress_expense_level",
    "stress_expense_inflation",
    "stress_equity",
    "stress_interest_up",
    "stress_interest_down",
)


def year_table(name: str, axis: str, key: str) -> object:
    """A year-keyed scale: an integer year axis clamped at both ends, then an integer key."""
    return table(
        name,
        axes=(
            int_axis(axis, below="clamp", above="clamp"),
            keymap(key, unknown="error", above="error"),
        ),
    )


class Participating(
    PolicyClock,
    PolicyFlags,
    Bonus,
    Decrements,
    PaidUp,
    SurrenderScales,
    UnitGuarantee,
    SurrenderAtClaim,
    AssetShare,
    Cashflows,
    Reserves,
    ParFund,
    Capital,
    MarketConsistentValue,
    Supportability,
    IfrsMeasurement,
    ParticipatingProduct,
):
    """Participating endowment valuation on three bases."""

    CODE, LABEL, BASES = "PARTICIPATING", "Participating endowment", ("reserving", "be", "mc")
    FIELDS = FIELDS

    variants = table("par_variants", axes=())
    bonus_rates = table("par_bonus_rates", axes=())
    regulation = table("par_regulation", axes=())
    fund_mix = table("par_fund_mix", axes=())
    declared_rate = year_table("par_declared_rates", "calendar_year", "Variant_Id")
    interest_curve = curve("interest_rates")
    fund_curves = curve("par_fund_curves")
    roi = scen("roi")
    vroi = scen("vroi")
    reference_forward = scen("reference_forward")
    pricing_expense_uplift = param("pricing_expense_uplift")
    reserving_margin_expense = param("reserving_margin_expense")
    reserving_margin_inflation = param("reserving_margin_inflation")
    ifrs17_coc_rate = param("ifrs17_coc_rate")
    ifrs17_ra_discount_rate = param("ifrs17_ra_discount_rate")
    stress_capital_source = param("stress_capital_source")
    contingency_rate = param("contingency_rate")
    opening_estate_per_policy = param("opening_estate_per_policy")
    opening_estate_pct_reserve = param("opening_estate_pct_reserve")
    historic_fund_return = param("historic_fund_return")
    stress_mortality_level = param("stress_mortality_level")
    stress_mortality_catastrophe = param("stress_mortality_catastrophe")
    stress_lapse_up = param("stress_lapse_up")
    stress_lapse_down = param("stress_lapse_down")
    stress_expense_level = param("stress_expense_level")
    stress_expense_inflation = param("stress_expense_inflation")
    stress_equity = param("stress_equity")
    stress_interest_up = param("stress_interest_up")
    stress_interest_down = param("stress_interest_down")

    @override
    def coverage_units(self, t):
        """Quantity of service weighted by the serviced lives."""
        return self.benefit_measure(t) * at_basis("be", self.lives_serviced)(t)

    def annualised_premium(self, t):
        """Annualised contractual premium."""
        return self.policy.Annualised_Premium

    def sum_assured(self, t):
        """Contractual sum assured."""
        return self.policy.Sum_Assured
