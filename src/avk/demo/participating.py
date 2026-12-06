"""Invented participating demo basis: variants, bonus rates and scales, regulation, fund
mix, curves, decrements, commission and product parameters.

Every company value is invented for teaching (see demo/README.md). The IRDAI_2024 regime
holds the prescribed constants as the maintainer read them; the product page records the
verification status of each. Values are built from plain arithmetic only (no `exp`), so
the written files are identical on every platform.
"""

from collections.abc import Callable
from typing import Any

from avk.products.participating.bindings import CODE

YEARS = 40  # completed-year, policy-year and curve rows written for every table
FIRST_DECLARATION, LAST_DECLARATION = 2000, 2025
Put = Callable[[str, list[dict[str, Any]], str], None]

# Invented issue pricing assumes continuance to death or maturity. The 5% net
# rate allows for tax and fund costs and leaves a margin against the central
# return. Modal commissions, acquisition, inflation-linked maintenance and
# death claim expenses reduce premium EPV. Benefits use the demo BE mortality,
# compound reversionary bonus and the terminal rates below.
PRICING_INTEREST = 0.05
PRICING_REVERSIONARY = 0.0375
PRICING_DISPERSION = 0.03

VARIANTS: dict[str, dict[str, float]] = {
    "PAR_ENDOWMENT": {
        "variant_id": 0,
        "regime_id": 0,
        "benefit_form": 1,
        "min_entry_age": 18,
        "max_entry_age": 60,
        "max_maturity_age": 75,
        "min_term": 10,
        "max_term": 30,
        "limited_ppt_1": 5,
        "limited_ppt_2": 7,
        "limited_ppt_3": 10,
        "limited_ppt_4": 12,
        "min_sum_assured": 100000,
        "min_premium_annual": 20000,
        "min_premium_half_yearly": 20000,
        "min_premium_quarterly": 24000,
        "min_premium_monthly": 24000,
        "modal_factor_annual": 1.0,
        "modal_factor_half_yearly": 1.015,
        "modal_factor_quarterly": 1.03,
        "modal_factor_monthly": 1.05,
        "interim_bonus_on": 1,
        "terminal_bonus_first_year": 10,
        "bonus_sv_first_year": 5,
        "bonus_sv_start_rate": 0.25,
        "bonus_sv_maturity_rate": 0.85,
        "ssv_basis": 0,
    },
    "PAR_ENDOWMENT_PLUS": {
        "variant_id": 1,
        "regime_id": 0,
        "benefit_form": 1,
        "min_entry_age": 18,
        "max_entry_age": 55,
        "max_maturity_age": 70,
        "min_term": 12,
        "max_term": 25,
        "limited_ppt_1": 5,
        "limited_ppt_2": 10,
        "limited_ppt_3": 0,
        "limited_ppt_4": 0,
        "min_sum_assured": 250000,
        "min_premium_annual": 30000,
        "min_premium_half_yearly": 30000,
        "min_premium_quarterly": 30000,
        "min_premium_monthly": 30000,
        "modal_factor_annual": 1.0,
        "modal_factor_half_yearly": 1.025,
        "modal_factor_quarterly": 1.04,
        "modal_factor_monthly": 1.055,
        "interim_bonus_on": 1,
        "terminal_bonus_first_year": 8,
        "bonus_sv_first_year": 4,
        "bonus_sv_start_rate": 0.3,
        "bonus_sv_maturity_rate": 0.8,
        "ssv_basis": 2,
    },
}

DYNAMIC_BONUS = {
    "dynamic_bonus": 0.0,
    "rule_sensitivity": 0.5,
    "rule_max_cut": 0.002,
    "rule_max_rise": 0.001,
    "rule_rate_floor": 0.0,
    "rule_rate_cap": 0.0385,
    "rule_rate_step": 0.001,
    "dynamic_lapses": 0.0,
}

BONUS_RATES: dict[str, dict[str, float]] = {
    "PAR_ENDOWMENT": {
        "rate_reserving": 0.0255,
        "rate_be": PRICING_REVERSIONARY,
        "rate_mc": 0.034,
        "payout_target": 1.0,
        "bonus_mode": 0,
        "estate_absorbs": 1,
        "coverage_unit_basis": 0,
        **DYNAMIC_BONUS,
    },
    "PAR_ENDOWMENT_PLUS": {
        "rate_reserving": 0.023,
        "rate_be": PRICING_REVERSIONARY,
        "rate_mc": 0.0305,
        "payout_target": 1.0,
        "bonus_mode": 0,
        "estate_absorbs": 1,
        "coverage_unit_basis": 1,
        **DYNAMIC_BONUS,
    },
}

# Prescribed constants of the regime (see the product page for each citation and status).
REGIMES: dict[str, dict[str, float]] = {
    "IRDAI_2024": {
        "regime_id": 0,
        "death_multiple_1": 7.0,
        "death_multiple_age_2": 50,
        "death_multiple_2": 7.0,
        "death_multiple_age_3": 60,
        "death_multiple_3": 7.0,
        "death_premium_floor": 1.05,
        "paid_up_years": 2,
        "revival_years": 5,
        "policyholder_share": 0.9,
        "shareholder_fraction": 0.1 / 0.9,
        "solvency_factor_reserve": 0.04,
        "solvency_factor_sum_at_risk": 0.003,
        "control_level": 1.5,
        "reserve_floor": 0.0,
        "gsv_prescribed_years": 7,
        "gsv_final_rate": 0.9,
        "gsv_final_years": 2,
    },
}
# Prescribed GSV rates of total premiums paid, policy years 1 to 7.
GSV_PREMIUM_RATES = (0.0, 0.30, 0.35, 0.50, 0.50, 0.50, 0.50)

# Asset class: weight, expected annual return (gross), volatility, equity flag.
FUND_MIX: dict[str, tuple[float, float, float, int]] = {
    "equity": (0.25, 0.105, 0.17, 1),
    "government_bonds": (0.45, 0.068, 0.045, 0),
    "corporate_bonds": (0.25, 0.075, 0.055, 0),
    "money_market": (0.05, 0.058, 0.01, 0),
}
INVESTMENT_EXPENSE = 0.002

# Risk-free spot knots (term in years, annual spot), interpolated linearly at whole years.
SPOT_KNOTS = ((1, 0.062), (5, 0.067), (10, 0.070), (20, 0.0725), (30, 0.073))
IFRS17_ILLIQUIDITY = 0.002

LAPSE_RATES = (0.10, 0.075, 0.06, 0.055, 0.05, 0.045, 0.04, 0.04, 0.035, 0.035, 0.025)
CHANNEL_LAPSE = (1.0, 1.15)
CHANNEL_COMMISSION = (1.0, 0.8)

PARAMETERS = {
    "mortality_experience_pct": 0.9,
    "female_setback_years": 2.0,
    "smoker_loading": 1.25,
    "reserving_margin_mortality": 0.15,
    "paid_up_surrender_rate": 0.025,
    "dyn_lapse_cut_slope": 20.0,
    "dyn_lapse_rise_slope": 5.0,
    "dyn_lapse_mult_floor": 0.8,
    "dyn_lapse_mult_cap": 2.0,
    "cash_take_up": 0.4,
    "reserving_margin_lapse": -0.15,
    "acquisition_expense_fixed": 3000.0,
    "acquisition_expense_pct_ap": 0.12,
    "maintenance_expense_pa": 1000.0,
    "claim_expense": 2000.0,
    "expense_inflation": 0.045,
    "pricing_expense_uplift": 0.10,
    "reserving_margin_expense": 0.10,
    "reserving_margin_inflation": 0.01,
    "valuation_rate": 0.055,
    "investment_expense": INVESTMENT_EXPENSE,
    "tax_rate": 0.15,
    "hurdle_rate": 0.11,
    "ifrs17_coc_rate": 0.06,
    "ifrs17_ra_discount_rate": 0.06,
    "contingency_rate": 0.02,
    "ssv_comparator_rate": 0.06,
    "opening_estate_per_policy": 50000.0,
    "opening_estate_pct_reserve": 0.05,
    "nh_capital_flat": 0.0,
    "nh_capital_ratio": 0.05,
    "nf_capital_flat": 0.0,
    "nf_capital_ratio": 0.05,
    "nsp_threshold": 0.01,
    "stress_capital_source": 0.0,
    "historic_fund_return": 0.06,  # historical asset accumulation net of tax and fund costs
    "stress_mortality_level": 0.15,
    "stress_mortality_catastrophe": 0.0015,
    "stress_lapse_up": 0.5,
    "stress_lapse_down": 0.5,
    "stress_expense_level": 0.1,
    "stress_expense_inflation": 0.01,
    "stress_equity": 0.39,
    "stress_interest_up": 0.01,
    "stress_interest_down": 0.01,
}


def stress_set(parameters: dict[str, float]) -> dict[str, Any]:
    """Nine best-estimate liability stresses and five invented capital modules."""

    def case(
        name: str, target: str, shock: dict[str, float], module: str, rule: str
    ) -> dict[str, Any]:
        return {
            "Name": name,
            "Risk": name,
            "Method": "revaluation",
            "Shocks": {target: shock},
            "Module": module,
            "Module_Rule": rule,
        }

    mortality = "root_sum_square"
    module_names = ["mortality", "discontinuance", "expense", "equity", "interest"]
    return {
        "Cases": [
            case(
                "mortality_level",
                "mortality",
                {"Multiplicative": 1 + parameters["stress_mortality_level"]},
                "mortality",
                mortality,
            ),
            case(
                "mortality_catastrophe",
                "mortality",
                {
                    "Additive": parameters["stress_mortality_catastrophe"],
                    "Start_Month": 1,
                    "End_Month": 12,
                },
                "mortality",
                mortality,
            ),
            case(
                "lapse_up",
                "lapse",
                {"Multiplicative": 1 + parameters["stress_lapse_up"]},
                "discontinuance",
                "max",
            ),
            case(
                "lapse_down",
                "lapse",
                {"Multiplicative": 1 - parameters["stress_lapse_down"]},
                "discontinuance",
                "max",
            ),
            case(
                "expense_level",
                "expense",
                {"Multiplicative": 1 + parameters["stress_expense_level"]},
                "expense",
                "sum",
            ),
            case(
                "expense_inflation",
                "inflation",
                {"Additive": parameters["stress_expense_inflation"]},
                "expense",
                "sum",
            ),
            case("equity", "equity", {"Additive": parameters["stress_equity"]}, "equity", "sum"),
            case(
                "interest_up",
                "interest",
                {"Additive": parameters["stress_interest_up"]},
                "interest",
                "max",
            ),
            case(
                "interest_down",
                "interest",
                {"Additive": -parameters["stress_interest_down"]},
                "interest",
                "max",
            ),
        ],
        "Settings": {
            "Aggregation": "policy",
            "Cost_of_Capital_Rate": parameters["ifrs17_coc_rate"],
            "Discount_Curve": "reference_forward",
        },
        "Scopes": {"nonhedgeable": module_names[:4], "nonfinancial": module_names[:3]},
        "Correlation": {
            a: {b: 1.0 if a == b else 0.25 for b in module_names} for a in module_names
        },
    }


IFRS17_SETTINGS = {
    "Reporting_Months": 1,
    "Current_Curve": "projected",
    "RA_Method": "projected",
    "RI_RA_Ratio": 0,
    "Profitability_Field": "IFRS_Profitability",
    "Portfolio_Field": "Portfolio",
    "Cohort_Field": "Issue Cohort",
}
SCENARIO_PATHS = (
    (1, "Central", "central", None, None, None),
    (2, "Stronger equity", "equity_shift", 0.03, None, None),
    (3, "Weaker equity", "equity_shift", -0.03, None, None),
    (4, "Equity fall", "crash", 0.25, 4, None),
    (5, "Persistent low return", "flat", 0.045, None, None),
    (6, "Higher bond returns", "fixed_income_shift", 0.01, None, None),
    (7, "Lower bond returns", "fixed_income_shift", -0.01, None, None),
    (8, "Higher inflation", "inflation", 0.005, None, 0.02),
)
TABLES = (
    "par_scenario_paths",
    "par_variants",
    "par_bonus_rates",
    "par_regulation",
    "par_fund_mix",
    "par_bonus_scales",
    "par_gsv_scales",
    "par_declared_rates",
    "par_fund_curves",
    "par_spot_rates",
    "lapse_rates_par",
    "commissions_par",
)


def terminal_rates(variant: str, completed: int) -> tuple[float, float]:
    """Terminal bonus on vested bonus (in force, paid-up) by completed policy years."""
    if variant == "PAR_ENDOWMENT":
        start, step, cap, paid_up = 10, 0.025, 0.6, 0.5
        base = 0.08
    else:
        start, step, cap, paid_up = 8, 0.03, 0.7, 0.6
        base = 0.1
    if completed < start:
        return 0.0, 0.0
    rate = min(cap, base + step * (completed - start))
    return rate, rate * paid_up


def declared_rate(variant: str, year: int) -> float:
    """Historic declared reversionary rate: drifting down with a three-year ripple."""
    rate = 0.05 - 0.0005 * (year - FIRST_DECLARATION) + 0.001 * (year % 3 == 0)
    return rate + 0.003 * (variant == "PAR_ENDOWMENT_PLUS")


def gross_fund_return() -> float:
    return sum(weight * expected for weight, expected, _, _ in FUND_MIX.values())


def net_fund_return() -> float:
    return gross_fund_return() - INVESTMENT_EXPENSE


def spot_rate(term: int) -> float:
    """Annual risk-free spot at a whole term, linear between knots, flat outside them."""
    if term <= SPOT_KNOTS[0][0]:
        return SPOT_KNOTS[0][1]
    for (t0, s0), (t1, s1) in zip(SPOT_KNOTS, SPOT_KNOTS[1:], strict=False):
        if term <= t1:
            return s0 + (s1 - s0) * (term - t0) / (t1 - t0)
    return SPOT_KNOTS[-1][1]


def commission_rate(year: int) -> float:
    return 0.20 if year == 1 else 0.06 if year <= 3 else 0.04


def keyed_rows(table: dict[str, dict[str, float]]) -> list[dict[str, Any]]:
    return [
        {"key": key, "field": field, "value": float(value)}
        for key, fields in table.items()
        for field, value in fields.items()
    ]


def par_basis(put: Put, *, years: int = YEARS) -> None:
    """Write the participating tables through `put` (name, rows, short format name)."""
    fields = ("id", "name", "kind", "size", "recovery_years", "expense_inflation_add")
    put(
        "par_scenario_paths",
        [dict(zip(fields, row, strict=True)) for row in SCENARIO_PATHS],
        "par_scenario_paths",
    )
    put("par_variants", keyed_rows(VARIANTS), "ul_keyed")
    put("par_bonus_rates", keyed_rows(BONUS_RATES), "ul_keyed")
    put("par_regulation", keyed_rows(REGIMES), "ul_keyed")
    put(
        "par_fund_mix",
        keyed_rows(
            {
                name: {
                    "weight": weight,
                    "expected_return": expected,
                    "volatility": volatility,
                    "is_equity": equity,
                }
                for name, (weight, expected, volatility, equity) in FUND_MIX.items()
            }
        ),
        "ul_keyed",
    )
    put(
        "par_bonus_scales",
        [
            {"year": y, "key": int(fields["variant_id"]), "field": field, "value": value}
            for y in range(1, YEARS + 1)
            for name, fields in VARIANTS.items()
            for field, value in zip(
                ("terminal_in_force", "terminal_paid_up"), terminal_rates(name, y), strict=True
            )
        ],
        "ul_year_key",
    )
    put(
        "par_gsv_scales",
        [
            {"year": y, "key": 0, "field": "premium_rate", "value": rate}
            for y, rate in enumerate(GSV_PREMIUM_RATES, start=1)
        ],
        "ul_year_key",
    )
    put(
        "par_declared_rates",
        [
            {
                "year": year,
                "key": int(fields["variant_id"]),
                "field": "declared_rate",
                "value": declared_rate(name, year),
            }
            for year in range(FIRST_DECLARATION, LAST_DECLARATION + 1)
            for name, fields in VARIANTS.items()
        ],
        "calendar_key",
    )
    put(
        "par_fund_curves",
        [
            {"year": y, "field": field, "value": value}
            for y in range(1, years + 1)
            for field, value in (
                ("par_fund_return", net_fund_return()),
                ("expense_inflation_add", 0.0),
            )
        ],
        "curves",
    )
    put(
        "par_spot_rates",
        [
            {"year": y, "field": field, "value": value}
            for y in range(1, years + 1)
            for field, value in (
                ("risk_free", spot_rate(y)),
                ("ifrs17", spot_rate(y) + IFRS17_ILLIQUIDITY),
            )
        ],
        "curves",
    )
    put(
        "lapse_rates_par",
        [
            {"year": y, "channel": c, "value": rate * factor}
            for y, rate in enumerate(LAPSE_RATES, start=1)
            for c, factor in enumerate(CHANNEL_LAPSE)
        ],
        "lapse",
    )
    put(
        "commissions_par",
        [
            {"year": y, "channel": c, "value": commission_rate(y) * factor}
            for y in range(1, 5)
            for c, factor in enumerate(CHANNEL_COMMISSION)
        ],
        "commission",
    )


def parameter_rows() -> list[dict[str, Any]]:
    return [
        {"product": CODE, "parameter": key, "value": value} for key, value in PARAMETERS.items()
    ]
