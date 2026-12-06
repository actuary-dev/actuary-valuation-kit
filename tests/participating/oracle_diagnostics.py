"""Reconstruct diagnostics for which the scalar result has no standalone column."""

import numpy as np

from .oracle import BASES, monthly_rate


def _previous(values, initial=0):
    return np.r_[initial, values[:-1]]


def _share(numerator, denominator):
    return np.divide(
        numerator, denominator, out=np.zeros_like(numerator, dtype=float), where=denominator > 0
    )


def reconstructed(result, policy, basis, options):
    """Derive intermediate values from the independent oracle's captured calculations."""
    clock = {name: np.asarray(values) for name, values in result["bonus"].items()}
    dec = {name: np.asarray(values) for name, values in result["decrements"].items()}
    assets = {name: np.asarray(values) for name, values in result["asset_share"].items()}
    t, month, year = (clock[key] for key in ("step", "policy_month", "policy_year"))
    final = policy.term_years * 12

    def up(index):
        return basis.stress_sizes[index - 1] if options.stress == index else 0

    founder_active = int(policy.status != "paid_up")
    age = np.clip(
        clock["age"] - (basis.female_setback if policy.female else 0), 1, len(basis.mortality)
    )
    q_table = np.asarray(basis.mortality)[age.astype(int) - 1]
    joined = {}

    def put(values, *, name=None, tolerance="value"):
        joined.update(
            {
                (column, name): (np.broadcast_to(value, t.shape).astype(float), tolerance)
                for column, value in values.items()
            }
        )

    put(
        {
            "term_months": final,
            "ppt_months": policy.payment_years * 12,
            "paid_up_status": not founder_active,
            "mortality_age": age,
            "before_paid_up_years": (month - 1) // 12 < basis.paid_up_years,
            "gsv_prescribed_year": np.minimum(year, 7),
        },
        tolerance="identifier",
    )
    gsv_table = np.asarray((*basis.gsv_premium_rates, *([basis.gsv_middle_rate] * 4)))
    put(
        {
            "q_base": q_table
            * basis.mortality_scale
            * (basis.smoker_loading if policy.smoker else 1)
            * policy.mortality_rating,
            "net_fund_return_annual": basis.expected_return,
            "gsv_prescribed_rate": gsv_table[np.clip(year, 1, 7) - 1],
        },
        tolerance="rate",
    )

    lives = _previous(dec["be_closing_lives"])
    active_share = _share(_previous(dec["be_active"]), lives)
    life_exit = {
        kind: assets[f"{kind}_probability"] for kind in ("death", "surrender", "lapse", "maturity")
    }
    survival = (
        1 - life_exit["death"] - life_exit["surrender"] - life_exit["lapse"] - life_exit["maturity"]
    )
    equity = (t == 1) * up(7) * basis.fund_weights[0]
    expense_inflation = (
        options.inflation_additions[: len(t)] if options.inflation_additions is not None else 0
    )
    prices = (1 + basis.inflation + up(6) + np.asarray(expense_inflation)) ** (t / 12)
    put(
        {
            "as_equity_loss": equity,
            "as_inflation": prices,
            "as_expense_factor": prices * (1 + up(5)),
            "as_open_lives": lives,
            "as_surviving_fraction": survival,
            "as_active_share": active_share,
        }
    )
    put(
        {
            "fund_return": (t > 0) * (monthly_rate(basis.expected_return) - equity),
        },
        name="reserving",
        tolerance="rate",
    )
    gsv = assets["guaranteed_sv"]
    scales = result["surrender"]
    covered = clock["covered"]
    surrender_pv = assets["paid_up_comparator"]
    spots = np.asarray(basis.spot_curve).T
    spot = np.interp(t / 12, spots[0], spots[1])
    rates = (
        basis.valuation_rate,
        basis.expected_return + up(8) - up(9),
        spot + up(8) - up(9),
    )
    bonus_rates = (
        basis.reserving_bonus,
        basis.be_bonus
        if options.bonus_mode
        else (
            basis.declared_rate
            if options.declared_rate_override is None
            else options.declared_rate_override
        ),
        basis.mc_bonus,
    )

    for name, annual, bonus_rate in zip(BASES, rates, bonus_rates, strict=True):
        pop = "reserving" if name == "reserving" else "be"
        d = {
            key.removeprefix(pop + "_"): value
            for key, value in dec.items()
            if key.startswith(pop + "_")
        }
        p = {
            key.removeprefix(pop + "_"): np.asarray(value)
            for key, value in result["paid_up"].items()
            if key.startswith(pop + "_")
        }
        lapse_factor = 1 + (basis.lapse_margin if pop == "reserving" else up(3) - up(4))
        put(
            {
                "rb_rate_basis": bonus_rate,
                "annual_discount_rate": annual,
                "lapse_factor": lapse_factor,
                "pup_retention": (1 - d["mortality_monthly"] * covered)
                * (1 - d["paid_up_lapse_monthly"] * covered),
                "pup_open_fraction": p["opening_sa"] / max(policy.sum_assured, 1e-300),
            },
            name=name,
            tolerance="rate",
        )
        put(
            {
                "active_begin": _previous(d["active"], founder_active),
                "paid_up_begin": _previous(d["paid_up"], 1 - founder_active),
                "active_before_maturity": d["active"] + d["active_maturities"],
                "paid_up_before_maturity": d["paid_up"] + d["paid_up_maturities"],
                "discontinuing": (d["conversion"] + d["active_surrenders"] + d["lapse_nil"])
                * clock["premium_due"],
                "exits": np.diff(np.r_[0, d["cumulative_exits"]]),
                "active_share": _share(_previous(d["active"]), _previous(d["closing_lives"])),
                "unit_pv_flow": d["active_deaths"]
                + d["paid_up_deaths"]
                + d["active_maturities"]
                + d["paid_up_maturities"]
                + (d["active_surrenders"] + d["paid_up_surrenders"]) * scales["gsv_bonus_scale"],
            },
            name=name,
            tolerance="decrement",
        )
        put({"pup_entry_bonus": clock[f"{pop}_vested"]}, name=name)

        if name != "be":
            b = result["bonus_cost"]
            put(
                {
                    "ten_pct_transfer": np.asarray(b[f"{name}_policyholder_cost"]) / 10,
                    "ten_pct_gap": np.asarray(b[f"{name}_shareholder_transfer"])
                    - np.asarray(b[f"{name}_policyholder_cost"]) / 10,
                },
                name=name,
            )

        prefix = {"be": "", "reserving": "central_", "mc": "mc_"}[name]
        claim = assets[prefix + "claim_point"]
        special = (claim, surrender_pv, np.maximum(claim, surrender_pv))[options.surrender_basis]
        binding = np.where(covered, np.where(gsv > special + 0.005, 1, 2), 0)
        steps = np.where(binding == 2, t, len(t))
        next_special = np.minimum.accumulate(steps[::-1])[::-1]
        put(
            {
                "ssv_first_special_step": np.where(next_special == len(t), 0, next_special),
            },
            name=name,
            tolerance="identifier",
        )
        if name == "be":
            put(
                {
                    "as_total_cost": sum(
                        assets[key]
                        for key in (
                            "death_cost",
                            "surrender_cost",
                            "lapse_cost",
                            "claim_expense",
                            "shareholder_transfer",
                            "capital_cost",
                        )
                    )
                },
                name=name,
            )
            continue

        benefit_basis = "be" if name == "reserving" else "mc"
        unit = assets[f"{benefit_basis}_guarantee_unit"]
        declaration = clock[f"{benefit_basis}_newly_vested"] * unit * active_share
        transfer = declaration * basis.shareholder_multiple
        capital = (
            (t > 0)
            * basis.capital_multiple
            * (
                basis.reserve_capital_factor * np.maximum(claim, 0)
                + basis.risk_capital_factor
                * np.maximum(clock[f"{benefit_basis}_guarantee"] - claim, 0)
            )
        )
        cost_capital = basis.hurdle_rate / 12 * capital
        death_payment = clock[f"{benefit_basis}_death_benefit"] * life_exit["death"]
        death_released = claim * life_exit["death"]
        value = np.maximum(gsv, special)
        surrender_payment = life_exit["surrender"] * value
        surrender_released = life_exit["surrender"] * claim
        lapse_released = life_exit["lapse"] * claim

        spread = assets["cost_spread"]
        after_death = claim - (death_payment - death_released) * spread
        after_surrender = after_death - (surrender_payment - surrender_released) * spread
        after_lapse = after_surrender + lapse_released * spread
        after_claim = after_lapse - assets["claim_expense"] * spread
        after_transfer = after_claim - transfer * spread
        before_return = np.where(clock["maturity"], 0, after_transfer - cost_capital * spread)
        fund_return = (
            joined["fund_return", "reserving"][0]
            if name == "reserving"
            else np.asarray(result["cashflows_mc"]["monthly_rate"])
        )
        earnings = before_return * fund_return
        maturity_benefit = clock[f"{benefit_basis}_maturity_benefit"]
        maturity_cost = clock["maturity"] * life_exit["maturity"] * (maturity_benefit - claim)
        opening = assets[prefix + "opening"]
        put(
            {
                "as_bonus_cost": declaration,
                "as_sh_transfer": transfer,
                "as_fund_cost": declaration / basis.policyholder_fraction,
                "as_after_premium": opening + assets["premium"],
                "as_after_commission": opening + assets["premium"] - assets["commission"],
                "as_after_acquisition": claim + assets["maintenance"],
                "ssv_pp": special,
                "as_death_paid": death_payment,
                "as_released_death": death_released,
                "as_cost_death": death_payment - death_released,
                "as_surrender_paid": surrender_payment,
                "as_released_surrender": surrender_released,
                "as_cost_surrender": surrender_payment - surrender_released,
                "as_released_lapse": lapse_released,
                "as_cost_lapse": -lapse_released,
                "as_capital_proxy": capital,
                "as_cost_of_capital": cost_capital,
                "as_after_death": after_death,
                "as_after_surrender": after_surrender,
                "as_after_lapse": after_lapse,
                "as_after_claim_expense": after_claim,
                "as_after_transfer": after_transfer,
                "as_before_return": before_return,
                "as_investment_income": earnings,
                "as_tax": basis.tax_rate * earnings,
                "as_after_return": before_return + earnings,
                "as_recon": 0,
                "as_maturity_payment": clock["maturity"] * life_exit["maturity"] * maturity_benefit,
                "as_cost_maturity": maturity_cost,
                "as_estate_absorbs": clock["maturity"] * (assets[prefix + "cost"] + maturity_cost),
            },
            name=name,
        )
        put(
            {
                "sv_binding": binding,
                "ssv_below_paid_up_pv": covered
                & (options.surrender_basis != 0)
                & (value < surrender_pv - 0.005),
            },
            name=name,
            tolerance="identifier",
        )
        if name == "mc":
            put(
                {
                    "pup_sv_payable": np.maximum(
                        np.asarray(scales["gsv_premium_scale"]) * p["opening_premiums"]
                        + np.asarray(scales["gsv_bonus_scale"]) * p["opening_vested"],
                        claim * p["opening_sa"] / max(policy.sum_assured, 1e-300),
                    ),
                },
                name=name,
            )

    return joined
