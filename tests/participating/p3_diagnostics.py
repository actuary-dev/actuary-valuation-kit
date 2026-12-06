"""Supportability references shared by the public and private comparisons."""

from dataclasses import replace

from .oracle_inputs import oracle_parameters
from .p2b_diagnostics import valuation_comparisons


def demo_path_basis(basis):
    return replace(
        basis,
        equity_path_change=0.03,
        crash_equity_fall=0.25,
        crash_recovery_years=4,
        low_path_return=0.045,
        fixed_income_path_change=0.01,
        inflation_path_return_change=0.005,
        high_inflation_addition=0.02,
    )


def discounted_oracle_cost(result, maturity, cost):
    decrements = result.monthly["decrements"]
    maturity_lives = (
        decrements["be_active_maturities"][maturity] + decrements["be_paid_up_maturities"][maturity]
    )
    discount = result.monthly["mcev"]["discount_factor"][maturity]
    return cost * maturity_lives / decrements["be_closing_lives"][0] * discount


def supportability_comparisons(result):
    fields = {
        ("as_claim_at_maturity", "be"): ("asset_share", "value"),
        ("payout_at_maturity", "be"): ("payout", "value"),
        ("guarantee_at_maturity", "be"): ("guarantee", "value"),
        ("payout_ratio", "be"): ("payout_ratio", "rate"),
        ("payout_ratio", "mc"): ("mc_payout_ratio", "rate"),
        ("cost_of_guarantee", "be"): ("guarantee_cost", "value"),
        ("cost_of_smoothing", "be"): ("smoothing_cost", "value"),
        ("cost_of_guarantee_pct", "be"): ("guarantee_ratio", "rate"),
        ("supportable_rate_closed_form", "be"): ("supportable_rate", "rate"),
    }
    return {
        (name, basis): (float(result.bonus[reference] or 0), kind)
        for (name, basis), (reference, kind) in fields.items()
    }


def ratio_basis_value(result, policy, basis, folder):
    """Apply P2b's normalised CRNHR to the oracle's VIF after one TVOG deduction."""
    parameters = oracle_parameters(folder)
    comparisons = valuation_comparisons(result, policy, basis, parameters)
    start_capital = comparisons["nh_capital_t1", None][0][0]
    crnhr_ratio = comparisons["crnhr", None][0][0]
    return result.mcev["vif"] + result.mcev["crnhr"] - start_capital * crnhr_ratio
