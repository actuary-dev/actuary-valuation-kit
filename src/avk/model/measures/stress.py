"""Batch stress measures over float64 policy/month grids; no input-layer objects."""

import numpy as np

from avk.model.measures.reductions import Array as Array
from avk.model.measures.reductions import excess, finite, pv, quadratic


def combine(stack: Array, correlation: Array, floor: float) -> dict[str, Array]:
    """Last axis holds aligned risks; preserve the shortcut's undefined tails."""
    diversified = np.sqrt(np.maximum(quadratic(stack, correlation), 0.0))
    return {
        "diversified": diversified,
        "combined": np.maximum(diversified, floor * stack.sum(axis=-1)),
    }


def stress_modules(
    risks: dict[str, Array], modules: tuple[tuple[str, str, tuple[str, ...]], ...]
) -> dict[str, Array]:
    """Apply the declared within-module measure before correlating modules."""
    values = {}
    for name, rule, members in modules:
        stack = np.stack([risks[member] for member in members], axis=-1)
        if rule == "root_sum_square":
            values[name] = np.sqrt(np.sum(stack * stack, axis=-1))
        elif rule == "max":
            values[name] = np.max(stack, axis=-1)
        else:
            values[name] = stack.sum(axis=-1)
    return values


def operational(premiums: Array, bel: Array, premium_charge: float, bel_charge: float) -> Array:
    """Operational risk: the larger of a premium charge and a technical-provision charge.

    `bel` is the model net-cashflow present value, income positive (`mcev.bel`), so the
    liability is `-bel` and only a liability attracts the provision charge.
    """
    rolling = np.cumsum(premiums, axis=-1)
    rolling[..., 12:] = rolling[..., 12:] - rolling[..., :-12]
    return np.maximum(premium_charge * rolling, bel_charge * np.maximum(0.0, -finite(bel)))


def cost_and_pv(total: Array, rates: Array, annual_rate: float, loading: float) -> dict[str, Array]:
    cost = total * annual_rate * loading / 12.0
    discounted = pv(np.atleast_2d(finite(cost)), rates).reshape(cost.shape)
    return {"cost_of_capital": cost, "pv_cost_of_capital": discounted}


def revaluation(base_bel: Array, stressed_bel: Array, inforce: Array) -> Array:
    return excess(stressed_bel, base_bel, inforce)


def immediate(benefit: Array, base_bel: Array, inforce: Array, factor: float) -> Array:
    return excess(benefit, base_bel, inforce, factor, tails=True)
