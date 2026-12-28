"""Read the P1 input files independently of preparation and projection formulas."""

from datetime import date
from functools import cache
from pathlib import Path

import polars as pl

from .oracle import Basis, Policy, RunOptions

MODES = {1: "annual", 2: "half_yearly", 4: "quarterly", 12: "monthly"}
STRESSES = (
    "mortality_level",
    "mortality_catastrophe",
    "lapse_up",
    "lapse_down",
    "expense_level",
    "expense_inflation",
    "equity",
    "interest_up",
    "interest_down",
)


@cache
def _read(path, written):
    return pl.read_csv(path)


def _csv(folder, name):
    """The table, read once. A later test can write another one at the same path."""
    path = Path(folder) / f"{name}.csv"
    return _read(path, path.stat().st_mtime_ns)


def _fields(folder, name, key):
    frame = _csv(folder, name).filter(pl.col("key") == key)
    return dict(frame.select("field", "value").iter_rows())


def _rates(folder, name, *, key, selected, index="year"):
    table = _csv(folder, name).filter(pl.col(key) == selected)
    return tuple(table.sort(index)["value"].to_list())


def oracle_policy(row, valuation_date, *, reference=1):
    start = date.fromisoformat(str(row["Policy Start Date"]))
    duration = (valuation_date.year - start.year) * 12 + valuation_date.month - start.month
    duration -= valuation_date.day < start.day
    mode = int(row["Premium Frequency"])
    payment = int(row["Premium Payment Term (Years)"])
    paid = int(row["Instalments Paid"])
    status = ("active", "paid_up", "revived")[int(row["Policy Status"])]
    return Policy(
        reference=reference,
        entry_age=int(row["Age at Policy Start"]),
        term_years=int(row["Policy Term (Years)"]),
        payment_years=payment,
        premium_mode=mode,
        annual_premium=float(row["Annualised Premium"]),
        sum_assured=float(row["Sum Assured"]),
        duration=duration,
        premiums_paid=float(row["Premiums Paid To Date"]),
        opening_bonus=float(row["Vested Reversionary Bonus"]),
        opening_asset_share=float(row["Opening Asset Share"]),
        status=status,
        female=row["Gender"] == "F",
        smoker=row["Smoking Status"] == "S",
        mortality_rating=float(row["EMR"]),
        flat_extra=float(row["Flat Extra"]),
        flat_extra_years=int(row["Flat Extra Term (Years)"]),
        count=1,
        purpose="",
        underwriting_class=str(row["Underwriting Class"]),
        instalments_paid=paid,
        asset_share_scale=float(row["Asset Share Scaling"]),
        opening_paid_up_fraction=paid / (payment * mode),
    )


def oracle_parameters(folder):
    return dict(
        _csv(folder, "product_parameters")
        .filter(pl.col("product") == "PARTICIPATING")
        .select("parameter", "value")
        .iter_rows()
    )


def oracle_basis_fields(folder, row, valuation_date):
    """Explicit Basis arguments with channel, regime and variant selected from the raw row."""
    variant_name = row["Product Variant"]
    variant = _fields(folder, "par_variants", variant_name)
    bonus = _fields(folder, "par_bonus_rates", variant_name)
    regimes = _csv(folder, "par_regulation")
    regime_key = regimes.filter(
        (pl.col("field") == "regime_id") & (pl.col("value") == variant["regime_id"])
    )["key"].item()
    regime = _fields(folder, "par_regulation", regime_key)
    params = oracle_parameters(folder)
    mortality = (
        _csv(folder, "mortality")
        .filter((pl.col("field") == "male") & pl.col("age").is_between(1, 115))
        .sort("age")
    )
    scales = _csv(folder, "par_bonus_scales").filter(pl.col("key") == variant["variant_id"])
    gsv = _rates(folder, "par_gsv_scales", key="key", selected=variant["regime_id"])
    spots = _csv(folder, "par_spot_rates").filter(pl.col("field") == "risk_free").sort("year")
    lapses = _rates(folder, "lapse_rates_par", key="channel", selected=row["Distribution Channel"])
    commissions = _rates(
        folder, "commissions_par", key="channel", selected=row["Distribution Channel"]
    )
    mix = _csv(folder, "par_fund_mix").pivot(on="field", index="key", values="value")
    mix = mix.sort(["is_equity", "key"], descending=[True, False])
    age = row["Age at Policy Start"]
    band = 1 + sum(age >= regime[f"death_multiple_age_{tier}"] for tier in (2, 3))
    mode = int(row["Premium Frequency"])
    return dict(
        mortality=tuple(mortality["value"]),
        terminal_rates=(
            0,
            *scales.filter(pl.col("field") == "terminal_in_force").sort("year")["value"],
        ),
        paid_up_terminal_rates=(
            0,
            *scales.filter(pl.col("field") == "terminal_paid_up").sort("year")["value"],
        ),
        spot_curve=tuple(spots.select("year", "value").iter_rows()),
        mortality_scale=params["mortality_experience_pct"],
        female_setback=int(params["female_setback_years"]),
        smoker_loading=params["smoker_loading"],
        mortality_margin=params["reserving_margin_mortality"],
        lapse_rates=lapses,
        ultimate_lapse=lapses[-1],
        paid_up_lapse=params["paid_up_surrender_rate"],
        cash_surrender_fraction=params["cash_take_up"],
        lapse_margin=params["reserving_margin_lapse"],
        acquisition_fixed=params["acquisition_expense_fixed"],
        acquisition_premium_fraction=params["acquisition_expense_pct_ap"],
        maintenance_annual=params["maintenance_expense_pa"],
        claim_expense=params["claim_expense"],
        inflation=params["expense_inflation"],
        pricing_uplift=params["pricing_expense_uplift"],
        expense_margin=params["reserving_margin_expense"],
        inflation_margin=params["reserving_margin_inflation"],
        commission_rates=(
            commissions[0],
            commissions[min(1, len(commissions) - 1)],
            commissions[min(3, len(commissions) - 1)],
        ),
        valuation_rate=params["valuation_rate"],
        tax_rate=params["tax_rate"],
        hurdle_rate=params["hurdle_rate"],
        risk_cost_rate=params["ifrs17_coc_rate"],
        risk_unwind_rate=params["ifrs17_ra_discount_rate"],
        contingency_rate=params["contingency_rate"],
        comparator_rate=params["ssv_comparator_rate"],
        opening_estate=params["opening_estate_per_policy"],
        estate_reserve_fraction=params["opening_estate_pct_reserve"],
        historical_return=params["historic_fund_return"],
        declared_rate=bonus["rate_be"],
        reserving_bonus=bonus["rate_reserving"],
        be_bonus=bonus.get("rate_be_derived", bonus["rate_be"]),
        mc_bonus=bonus["rate_mc"],
        death_premium_multiple=regime[f"death_multiple_{band}"],
        death_paid_fraction=regime["death_premium_floor"],
        paid_up_years=int(regime["paid_up_years"]),
        revival_years=int(regime["revival_years"]),
        policyholder_fraction=regime["policyholder_share"],
        shareholder_multiple=regime["shareholder_fraction"],
        reserve_capital_factor=regime["solvency_factor_reserve"],
        risk_capital_factor=regime["solvency_factor_sum_at_risk"],
        capital_multiple=regime["control_level"],
        reserve_floor=regime["reserve_floor"],
        modal_factors={m: variant[f"modal_factor_{name}"] for m, name in MODES.items()},
        gsv_premium_rates=gsv[:3],
        gsv_middle_rate=gsv[int(regime["gsv_prescribed_years"]) - 1],
        gsv_final_rate=regime["gsv_final_rate"],
        gsv_bonus_start=variant["bonus_sv_start_rate"],
        gsv_bonus_end=variant["bonus_sv_maturity_rate"],
        gsv_bonus_first_year=int(variant["bonus_sv_first_year"]),
        fund_weights=tuple(mix["weight"]),
        asset_returns=tuple(mix["expected_return"]),
        investment_expense=params["investment_expense"],
        stress_sizes=tuple(params[f"stress_{name}"] for name in STRESSES),
        # Invented scenario-fixture inputs and correlation matrix for the oracle's
        # P3/P4 outputs. The P1 file contract does not supply these fields.
        correlations=tuple(tuple(float(i == j) for j in range(5)) for i in range(5)),
        equity_path_change=0.03,
        crash_equity_fall=0.29,
        crash_recovery_years=5,
        low_path_return=0.033,
        fixed_income_path_change=0.011,
        inflation_path_return_change=-0.002,
        high_inflation_addition=0.02,
        entry_age_bounds=(int(variant["min_entry_age"]), int(variant["max_entry_age"])),
        maximum_maturity_age=int(variant["max_maturity_age"]),
        term_bounds=(int(variant["min_term"]), int(variant["max_term"])),
        minimum_sum_assured=variant["min_sum_assured"],
        minimum_annual_mode_premium=variant[f"min_premium_{MODES[mode if mode <= 2 else 1]}"],
        minimum_other_mode_premium=variant[f"min_premium_{MODES[mode if mode > 2 else 4]}"],
        valuation_year=valuation_date.year,
    )


def oracle_basis(folder, row, valuation_date):
    return Basis(**oracle_basis_fields(folder, row, valuation_date))


def oracle_switches(folder, row):
    name = row["Product Variant"]
    variant = _fields(folder, "par_variants", name)
    bonus = _fields(folder, "par_bonus_rates", name)
    switches = dict(
        bonus_mode=int(bonus["bonus_mode"]),
        surrender_basis=int(variant["ssv_basis"]),
        estate_on=bool(bonus["estate_absorbs"]),
        coverage_basis=int(bonus["coverage_unit_basis"]),
        payout_target=bonus["payout_target"],
    )
    if bonus.get("dynamic_bonus"):
        from .oracle import BonusRule, LapseResponse

        switches["bonus_rule"] = BonusRule(
            *(
                bonus[f"rule_{key}"]
                for key in (
                    "sensitivity",
                    "max_cut",
                    "max_rise",
                    "rate_floor",
                    "rate_cap",
                    "rate_step",
                )
            )
        )
        if bonus["dynamic_lapses"]:
            params = oracle_parameters(folder)
            switches["lapse_response"] = LapseResponse(
                *(
                    params[f"dyn_lapse_{key}"]
                    for key in ("cut_slope", "rise_slope", "mult_floor", "mult_cap")
                )
            )
    return switches


def oracle_options(scenarios, path_index, stress=0, **switches):
    variables = scenarios.variables
    return RunOptions(
        fund_returns=tuple(variables["par_fund_return"][path_index].tolist()),
        inflation_additions=tuple(
            (1 + rate) ** 12 - 1 for rate in variables["expense_inflation_add"][path_index].tolist()
        ),
        stress=stress,
        **switches,
    )
