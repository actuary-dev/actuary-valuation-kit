"""Independent month-end and opening valuation comparisons derived from the oracle."""

import numpy as np

from .parity_map import FLOOR_CODES, MAP, P2B_KEYS


def _future(flows, factors):
    """End-of-month value of flows strictly after that month."""
    flows = np.asarray(flows)
    return np.r_[np.cumsum(flows[:0:-1])[::-1], 0] / factors


def valuation_comparisons(result, policy, basis, parameters, *, dearer=0.0):
    """Monthly P2b oracle values and the step-one risk capital normaliser. `dearer` is the
    share by which a case raises best-estimate expenses, which the engine reports."""
    grids = result.monthly
    mcev = grids["mcev"]
    clocks = grids["bonus"]
    fund = grids["par_fund"]
    reserve = grids["reserve"]
    steps = len(clocks["step"])
    out = {}
    for name, layer in P2B_KEYS:
        sheet, column, tolerance = MAP[name, layer]
        values = grids[sheet][column]
        if name == "reserve_floor_code":
            values = [FLOOR_CODES[value] for value in values]
        elif name == "lives_serviced":
            # The workbook's servicing cell at valuation is empty.
            values = [0, *values[1:]]
        out[name, layer] = (np.asarray(values, dtype=float), tolerance)

    for name, layer, field in (
        ("reserve_pp", None, "reserve"),
        ("res_raw_pp", None, "raw_reserve"),
        ("liability_pp", "be", "liability_be"),
        ("liability_pp", "mc", "liability_mc"),
        ("rsm_pp", None, "solvency_margin"),
        ("capital_pp", None, "capital_held"),
    ):
        out[name, layer][0][0] = result.book[field]

    def put(name, values, *, layer=None, tolerance="value"):
        out[name, layer] = (np.broadcast_to(values, (steps,)).astype(float), tolerance)

    # The workbook opens the estate with a flat amount. The added reserve-based
    # opening balance earns the same return as fund assets and estate.
    opening_extra = basis.estate_reserve_fraction * result.book["reserve"]
    extra = opening_extra * np.cumprod(1 + np.asarray(fund["fund_return"]) * (1 - basis.tax_rate))
    put("estate", np.asarray(fund["estate"]) + extra)
    put("fund_assets", np.asarray(fund["fund_assets"]) + extra)
    held = np.asarray(fund["closing_reserve"])
    put(
        "estate_ratio",
        np.divide(fund["estate"] + extra, held, out=np.zeros_like(held), where=held > 0),
    )

    for layer, share_column in (
        ("reserving", "central_closing"),
        ("be", "closing"),
        ("mc", "mc_closing"),
    ):
        cash = grids[f"cashflows_{layer}"]
        lives = np.asarray(cash["in_force"])
        pop = "be" if layer == "mc" else layer
        dec = (
            grids.get("decrements_static", grids["decrements"])
            if layer == "mc"
            else grids["decrements"]
        )
        opening = np.r_[1, lives[:-1]]
        active = np.asarray(dec[f"{pop}_active"])
        cost = grids["bonus_cost"]
        put("in_force_begin", opening, layer=layer, tolerance="decrement")
        put("vested_bonus_if", active * clocks[f"{layer}_vested"], layer=layer)
        put("bonus_cost_if", active * cost[f"{layer}_policyholder_cost"], layer=layer)
        put("bonus_fund_cost_if", active * cost[f"{layer}_fund_cost"], layer=layer)
        put("asset_share_if", lives * grids["asset_share"][share_column], layer=layer)
        put("acquisition_cost", np.asarray(cash["commission"]) + cash["acquisition"], layer=layer)
        put("expense_outgo", cash["maintenance"], layer=layer)
        put(
            "benefit_outgo",
            np.asarray(cash["death"]) + cash["surrender"] + cash["maturity"],
            layer=layer,
        )
        put(
            "pv_net_from",
            (np.asarray(cash["liability"]) + cash["discountable_outgo"])
            / (1 + np.asarray(cash["monthly_rate"])),
            layer=layer,
        )
        discounted = np.asarray(cash["discountable_outgo"]) * cash["discount_factor"]
        put("pv_net_disc_from", np.cumsum(discounted[::-1])[::-1], layer=layer)
        expense_mult = {"reserving": 1 + basis.expense_margin, "be": 1 + dearer, "mc": 1}[layer]
        put("cf_expense_mult", expense_mult, layer=layer, tolerance="rate")

    sv = np.asarray(grids["asset_share"]["surrender_value"])
    sv[0] = result.book["surrender"]
    put("book_surrender", np.r_[sv[0], np.full(steps - 1, np.nan)], layer="be")
    put(
        "book_asset_share",
        np.r_[result.book["asset_share"], np.full(steps - 1, np.nan)],
        layer="be",
    )
    put("coverage_units", grids["ifrs17"]["coverage_units"])
    put(
        "res_closed",
        np.asarray(clocks["policy_month"]) >= policy.term_years * 12,
        tolerance="identifier",
    )
    put(
        "res_roll",
        (np.asarray(reserve["reserve_in_force"]) + reserve["outgo"])
        / (1 + np.asarray(reserve["monthly_rate"])),
    )
    put("sar_if", np.asarray(reserve["sum_at_risk"]) * reserve["in_force"])
    share = grids["asset_share"]
    put(
        "guarantee_cost_maturity_pp",
        np.asarray(share["maturity_probability"])
        * clocks["maturity"]
        * np.maximum(
            0,
            np.asarray(clocks["be_guarantee"]) - share["claim_point"],
        ),
    )
    put("shareholder_guarantee_cost", 0.0)
    put("mc_guarantee_cost", 0.0)
    put("annualised_premium", result.book["annual_premium"])
    put("sum_assured", result.book["sum_assured"])

    trad = np.asarray(grids["solvency"]["discounted_profit"])
    put("vif_trad_from", np.cumsum(trad[::-1])[::-1])
    traditional = _future(trad, (1 + basis.hurdle_rate) ** (-np.arange(steps) / 12))
    traditional[0] = result.book["traditional_vif"]
    put("vif_traditional", traditional)

    factors = np.asarray(mcev["discount_factor"])
    rf_return = np.asarray(mcev["risk_free_interest"]) * factors
    put("capital_rf_return_disc", rf_return)
    for name, flows, headline in (
        ("pvfp", mcev["profit_pv"], "pvfp"),
        ("frictional_cost", mcev["friction_pv"], "friction"),
        ("pv_capital_movements", mcev["movement_pv"], "capital_movements_pv"),
        ("pv_capital_rf_return", rf_return, "risk_free_interest_pv"),
        ("direct_value", mcev["direct_pv"], "direct_pv"),
    ):
        values = _future(flows, factors)
        values[0] = result.mcev[headline]
        put(name, values)
        put(f"{name}_from", np.cumsum(np.asarray(flows)[::-1])[::-1])

    driver_t1 = mcev["risk_driver"][1]
    put("nh_driver_t1", driver_t1)
    put("nh_capital_t1", parameters["nh_capital_flat"] + parameters["nh_capital_ratio"] * driver_t1)
    risk = result.risk_capital["nonhedgeable"]
    charges = np.asarray(mcev["risk_cost_pv"])
    if risk > 0:
        for name, column in (
            ("nh_requirement", "nonhedgeable_requirement"),
            ("crnhr_flow", "risk_cost"),
            ("crnhr_disc", "risk_cost_pv"),
        ):
            put(name, np.asarray(mcev[column]) / risk)
        put("crnhr_from", np.cumsum(charges[::-1])[::-1] / risk)
        crnhr = _future(charges, factors)
        crnhr[0] = result.mcev["crnhr"]
        put("crnhr", crnhr / risk)

    # Add back CRNHR on both sides to compare the common value before the charge.
    # The oracle headline has already deducted TVOG once.
    vif = out["pvfp", None][0] - out["frictional_cost", None][0]
    vif[0] = result.mcev["vif"] + result.mcev["tvog"] + result.mcev["crnhr"]
    value = vif + mcev["capital_held"]
    value[0] = result.mcev["value"] + result.mcev["tvog"] + result.mcev["crnhr"]
    put("vif_before_tvog", vif)
    put("mcev_before_tvog", value)
    put("vnb_before_tvog", vif - np.asarray(reserve["reserve"]) if policy.duration == 0 else 0)
    return out


RISK_RATIO = frozenset({"nh_requirement", "crnhr_flow", "crnhr_disc", "crnhr_from", "crnhr"})


def valuation_candidate(grids, name, layer, steps, *, path, policy, duration):
    def column(label, basis=None):
        return grids(label, basis, path=path, policy=policy)[:steps]

    source = {"book_surrender": "sv_pp", "book_asset_share": "asset_share"}.get(name, name)
    value = column(source, layer)
    if name in RISK_RATIO:
        cap = column("nh_capital_t1")[0]
        return value / cap if cap > 0 else value
    if name in ("vif_before_tvog", "mcev_before_tvog") or (
        name == "vnb_before_tvog" and duration == 0
    ):
        return value + column("crnhr")
    return value
