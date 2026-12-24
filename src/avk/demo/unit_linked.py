"""Invented unit-linked demo basis: fund universe, variants, regulatory caps and scales.

Every value is invented for teaching (see demo/README.md). The IRDAI_2024 regime holds
the published caps as read by the maintainer; re-verify before relying on them.
"""

from avk.demo.common import (
    MORTALITY_BY_SEX,
    Put,
    Rows,
    by_column,
    channel_rows,
    curve_rows,
    keyed_rows,
    records,
    step,
    year_key_rows,
)
from avk.products.unit_linked.features import STRATEGY_FIELDS

YEARS = 40
DPF_CODE = "DPF"
FUNDS = {row.pop("key"): row for row in records("ul_funds")}
VARIANTS = by_column("ul_variants")
REGIMES = by_column("ul_regimes")

# Discontinuance scale by policy year 1-4 (nil after): low and high annualised premium.
DISCONTINUANCE = {
    1: (0.20, 3000.0, 0.06, 6000.0),
    2: (0.15, 2000.0, 0.04, 5000.0),
    3: (0.10, 1500.0, 0.03, 4000.0),
    4: (0.05, 1000.0, 0.02, 2000.0),
}
DISCONTINUANCE_FIELDS = ("disc_pct_low", "disc_cap_low", "disc_pct_high", "disc_cap_high")
# Maximum reduction in yield by completed years, from the year it starts in.
RIY = {
    1: 0.04,
    6: 0.0375,
    7: 0.035,
    8: 0.033,
    9: 0.0315,
    10: 0.03,
    11: 0.0275,
    13: 0.025,
    15: 0.0225,
}
# Each variant's premium allocation rate, monthly administration charge and loyalty addition
# rate, by the policy year they start in.
_GUARANTEED = ({1: 0.07, 2: 0.05, 4: 0.04, 6: 0.02, 11: 0.01}, {1: 220.0}, {1: 0.0})
CHARGES: dict[str, tuple[dict[int, float], dict[int, float], dict[int, float]]] = {
    "ULIP_CLASSIC": (
        {1: 0.06, 2: 0.04, 4: 0.03, 6: 0.02, 11: 0.0},
        {1: 200.0, 6: 150.0, 11: 100.0},
        {1: 0.0, 10: 0.0025, 11: 0.003, 16: 0.004, 21: 0.005},
    ),
    "ULIP_WEALTH_T2": (
        {1: 0.05, 2: 0.04, 4: 0.03, 6: 0.015, 11: 0.0},
        {1: 250.0, 6: 200.0},
        {1: 0.0, 6: 0.002},
    ),
    "ULIP_MATURITY_GUARANTEE": _GUARANTEED,
    "ULIP_SINGLE": ({1: 0.03}, {1: 150.0}, {1: 0.0}),
    "ULIP_LIMITED_PAY_ROC": (
        {1: 0.08, 2: 0.06, 4: 0.04, 6: 0.0},
        {1: 300.0, 11: 250.0},
        {1: 0.0},
    ),
    "UL_INVESTMENT_BOND": ({1: 0.01}, {1: 100.0}, {1: 0.0}),
    "ULIP_CHILD_PFB": _GUARANTEED,
    "ULIP_SETTLEMENT": _GUARANTEED,
    "ULIP_PENSION": _GUARANTEED,
}
COMMISSION = {1: 0.075, 2: 0.025, 6: 0.015}


def discontinuance(year: int) -> dict[str, float]:
    values = DISCONTINUANCE.get(year, (0.0, 0.0, 0.0, 0.0))
    return dict(zip(DISCONTINUANCE_FIELDS, values, strict=True))


def scale(variant: str, year: int) -> dict[str, float]:
    """One policy year of a variant's charge scale."""
    allocation, admin, loyalty = CHARGES[variant]
    booster = variant == "ULIP_WEALTH_T2" and year % 5 == 0 and year >= 10
    return {
        "premium_allocation_rate": step(allocation, year),
        "topup_allocation_rate": 0.0,
        "admin_charge_monthly": step(admin, year),
        "loyalty_rate": step(loyalty, year),
        "booster_rate": 0.01 * booster,
        **discontinuance(YEARS if variant == "UL_INVESTMENT_BOND" else year),
    }


def lapse_rate(year: int) -> float:
    if year == 1:
        return 0.08
    if year <= 4:
        return 0.07 - 0.01 * (year - 2)
    if year == 5:
        return 0.12
    if year <= 10:
        return 0.09 - 0.0075 * (year - 6)
    return 0.04


ASSET_RETURNS = {
    "eq_large": 0.111,
    "eq_mid": 0.120,
    "eq_small": 0.128,
    "eq_global": 0.095,
    "gov_long": 0.072,
    "gov_short": 0.068,
    "corp_bond": 0.078,
    "money_market": 0.060,
    "gold": 0.080,
    "real_assets": 0.090,
}

PARAMETERS = {
    "Inflation": 0.05,
    "Tax Rate": 0.1456,
    "profit_transfer_rate": 0.02,
    "prudent_margin_mortality": 0.2,
    "prudent_margin_lapse": 0.2,
    "prudent_margin_partial_withdrawal": 0.25,
    "prudent_margin_expense": 0.10,
    "fund_return_margin": -0.005,
    "experience_mortality_pct": 0.8,
    "smoker_mortality_loading": 1.35,
    "surrender_share": 0.7,
    "initial_fixed_expense": 3000.0,
    "initial_percent_premium_expense": 0.15,
    "initial_percent_sa_expense": 0.001,
    "renewal_fixed_expense": 900.0,
    "claim_expense": 2500.0,
    "fund_expense_rate": 0.0015,
    "reserve_floor_days": 15.0,
    "revival_strain_dpf": 0.02,
    "revival_strain_rpu": 0.01,
    "reserve_capital_factor_no_guarantee": 0.008,
    "sar_capital_factor_no_guarantee": 0.002,
    "reserve_capital_factor_guarantee": 0.018,
    "sar_capital_factor_guarantee": 0.002,
    "target_capital_ratio": 1.5,
    "cost_of_capital_rate": 0.025,
    "mc_fund_return_source": 0.0,
    "ifrs_coverage_units_basis": 0.0,
}
TABLES = (
    "ul_funds",
    "ul_variants",
    "ul_regulatory_caps",
    "ul_charge_scales",
    "ul_disc_charge_caps",
    "ul_riy_caps",
    "ul_strategies",
    "mortality_charges_ul",
    "lapse_rates_ul",
    "partial_withdrawals_ul",
    "commissions_ul",
    "ul_asset_returns",
)


def ul_basis(put: Put, mortality: Rows) -> None:
    """Write the unit-linked tables through `put` (name, rows, short format name)."""
    years = range(1, YEARS + 1)
    variants = {int(fields["variant_id"]): name for name, fields in VARIANTS.items()}
    uncapped = dict(zip(DISCONTINUANCE_FIELDS, (1.0, 1e12, 1.0, 1e12), strict=True))
    put("ul_funds", keyed_rows(FUNDS), "ul_keyed")
    no_switching = {rule.name: 0.0 for rule in STRATEGY_FIELDS}
    put("ul_strategies", year_key_rows((1, 2), (0,), lambda y, k: no_switching), "ul_year_key")
    put("ul_variants", keyed_rows(VARIANTS), "ul_keyed")
    put("ul_regulatory_caps", keyed_rows(REGIMES), "ul_keyed")
    charges = year_key_rows(years, variants, lambda y, k: scale(variants[k], y))
    put("ul_charge_scales", charges, "ul_year_key")
    # Regime 0 is capped and regime 1 is not.
    caps = year_key_rows(years, (0, 1), lambda y, k: uncapped if k else discontinuance(y))
    put("ul_disc_charge_caps", caps, "ul_year_key")
    riy = year_key_rows(years, (0, 1), lambda y, k: {"riy_max": 1.0 if k else step(RIY, y)})
    put("ul_riy_caps", riy, "ul_year_key")
    rates = {(row["age"], row["field"]): row["value"] for row in mortality}
    insurance = [
        {
            "age": age,
            "field": f"{sex}_{smoker}",
            "value": 1.75 * rates[(age, sex)] * 1000.0 * loading,
        }
        for age in sorted({row["age"] for row in mortality})
        for sex, _ in MORTALITY_BY_SEX
        for smoker, loading in (("non_smoker", 1.0), ("smoker", 1.35))
    ]
    put("mortality_charges_ul", insurance, "mortality")
    lapses = channel_rows(YEARS, lambda y, c: lapse_rate(y) * (1.2 if c else 1.0))
    put("lapse_rates_ul", lapses, "lapse")
    put("partial_withdrawals_ul", channel_rows(YEARS, lambda y, c: 0.006 * (y >= 6)), "lapse")
    commissions = channel_rows(YEARS, lambda y, c: step(COMMISSION, y) * (0.8 if c else 1.0))
    put("commissions_ul", commissions, "commission")
    put("ul_asset_returns", curve_rows(YEARS, ASSET_RETURNS), "curves")
