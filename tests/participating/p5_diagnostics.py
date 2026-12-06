"""P5 diagnostics derived from the oracle's staged projection and rate schedule."""

import numpy as np

from .oracle import BASES, monthly_rate
from .parity_map import ACTION_MAP, STATIC_BONUS_MAP


def _previous(values, initial=0.0):
    return np.r_[initial, values[:-1]]


def action_comparisons(result, policy, basis, options):
    sheets = result.monthly
    clocks = sheets["bonus"]
    size = len(clocks["step"])
    values = {}

    def put(name, layer, column, kind="value"):
        values[name, layer] = (np.broadcast_to(column, (size,)).astype(float), kind)

    be_base = (
        basis.be_bonus
        if options.bonus_mode
        else (
            basis.declared_rate
            if options.declared_rate_override is None
            else options.declared_rate_override
        )
    )
    static = sheets["bonus_static"]
    static_dec = sheets["decrements_static"]
    static_assets = sheets["asset_share_static"]
    gsv_scale = sheets["surrender"]["gsv_bonus_scale"]
    anniversary = np.asarray(clocks["declaration"], dtype=bool)
    initial_guarantee = policy.sum_assured + policy.opening_bonus
    for name, (sheet, column, kind) in ACTION_MAP.items():
        put(name, "be", sheets[sheet][column], kind)
    put("rb_rate_declared", "be", np.where(anniversary, clocks["declared_rate"], np.nan), "rate")
    put(
        "bonus_ref_return",
        None,
        np.r_[0.0, np.full(size - 1, monthly_rate(basis.expected_return))],
        "rate",
    )
    for layer, base in zip(BASES, (basis.reserving_bonus, be_base, basis.mc_bonus), strict=True):
        path_decrements = sheets["decrements"] if layer == "be" else static_dec
        path_bonus = clocks if layer == "be" else static
        asset_layer = "reserving" if layer == "reserving" else layer
        for name, column in STATIC_BONUS_MAP.items():
            put(
                name,
                layer,
                static[f"{layer}_{column}"],
                "rate" if name == "rb_rate_static" else "value",
            )
        opening = _previous(path_decrements["be_closing_lives"])
        opening_active = _previous(path_decrements["be_active"])
        active = np.divide(opening_active, opening, out=np.zeros_like(opening), where=opening > 0)
        static_opening = _previous(static_dec["be_closing_lives"])
        static_active = np.divide(
            _previous(static_dec["be_active"]),
            static_opening,
            out=np.zeros_like(opening),
            where=static_opening > 0,
        )
        put(
            "as_bonus_cost_static",
            layer,
            np.asarray(static[f"{layer}_newly_vested"])
            * static_assets[f"{asset_layer}_guarantee_unit"]
            * static_active,
        )
        put("as_src_lives", layer, opening, "decrement")
        put("as_src_active", layer, active, "decrement")
        for name, endings in (
            ("as_src_deaths", ("active_deaths", "paid_up_deaths")),
            ("as_src_surrenders", ("active_surrenders", "paid_up_surrenders")),
            ("as_src_lapses", ("lapse_nil",)),
            ("as_src_maturities", ("active_maturities", "paid_up_maturities")),
        ):
            put(
                name,
                layer,
                sum(np.asarray(path_decrements[f"be_{end}"]) for end in endings),
                "decrement",
            )
        population = "reserving" if layer == "reserving" else "be"
        put("upv_lives_source", layer, static_dec[f"{population}_closing_lives"], "decrement")
        put(
            "upv_flow_source",
            layer,
            sum(
                np.asarray(static_dec[f"{population}_{end}"])
                for end in (
                    "active_deaths",
                    "paid_up_deaths",
                    "active_maturities",
                    "paid_up_maturities",
                )
            )
            + (
                np.asarray(static_dec[f"{population}_active_surrenders"])
                + static_dec[f"{population}_paid_up_surrenders"]
            )
            * gsv_scale,
            "decrement",
        )
        put("gsv_vested_bonus", layer, path_bonus["be_vested"])
        held = np.asarray(clocks["declared_rate"]) if layer == "be" else np.full(size, base)
        prior = _previous(held, base)
        for name, column in (
            ("rb_rate_prior", prior),
            ("rb_rate_held_value", held),
            ("rb_rate_applied", held),
            ("bonus_cut", base - prior),
        ):
            put(name, layer, column, "rate")
        vested = np.asarray(path_bonus[f"{layer}_vested"])
        put("rb_growth_index", layer, (policy.sum_assured + vested) / initial_guarantee, "rate")
        if layer != "be":
            put("bonus_experience", layer, 0.0)
            put("rb_rate_held", layer, base, "rate")
            put("lapse_dyn_mult", layer, 1.0, "rate")
            put("as_expected", layer, 0.0)
            put("as_expected_value", layer, 0.0)
            put("rb_closed_form_dynamic", layer, path_bonus[f"{layer}_closed_form"])
    return values
