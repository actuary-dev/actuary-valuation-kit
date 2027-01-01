"""The health module for riders that are health business and calculated like life insurance.

The part of section 3 of docs/solvency-ii.md on health business. DR is Delegated Regulation 2015/35.
"""

from collections.abc import Mapping

import numpy as np

from avk.model.measures.stress import Array
from avk.products.registry import made_from
from avk.runs.solvency_ii_life import LOSSES, RunOff, life_capital
from avk.runs.solvency_ii_settings import HealthSettings

# The share of those hit by an accident who suffer the event that the rider covers (Annex XVI).
ACCIDENT = {
    "ACCIDENTAL_DEATH_RIDER": 0.10,
    "CRITICAL_ILLNESS_RIDER": 0.0,
    "DISABILITY_RIDER": 0.035,
}
PANDEMIC = {"DISABILITY_RIDER": 0.000075}  # DR 163(1)
CATASTROPHE = 0.25  # DR 144(3), with the risks like those of life insurance


def health_capital(
    parts: Mapping[str, RunOff], asked: HealthSettings | None, *, gross: bool = False
) -> dict[str, Array]:
    """The capital of each risk of the health products among `parts` and of the module, year by
    year, before reinsurance if `gross`. Nothing if there are none."""
    own = {code: part for code, part in parts.items() if asked and code in asked.products}
    if asked is None or not own:
        return {}
    losses = {
        risk: np.sum([(part.gross if gross else part.net)[risk] for part in own.values()], axis=0)
        for risk in LOSSES
    }
    capital = life_capital({**losses, "catastrophe": np.zeros_like(losses["catastrophe"])})
    del capital["catastrophe"]
    like_life = capital.pop("life")

    def event(shares: Mapping[str, float]) -> Array:
        name = "insured_gross" if gross else "insured"
        amounts = [
            shares.get(made_from(code), 0.0) * part.exposures[name] for code, part in own.items()
        ]
        result: Array = np.sum(amounts, axis=0)
        return result

    accident, pandemic = asked.mass_accident * event(ACCIDENT), event(PANDEMIC)
    disaster = np.hypot(accident, pandemic)
    crossed = 2 * CATASTROPHE * like_life * disaster
    return {
        **{f"health_{name}": amount for name, amount in capital.items()},
        "health_like_life": like_life,
        "health_mass_accident": accident,
        "health_pandemic": pandemic,
        "health_catastrophe": disaster,
        "health": np.sqrt(like_life**2 + disaster**2 + crossed),
    }
