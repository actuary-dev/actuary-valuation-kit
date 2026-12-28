"""The Solvency II risk-free curve: published yearly rates, the volatility adjustment and the
extrapolation that applies from 30 January 2027.

Rates are annual zero-coupon spot rates for maturities 1, 2, ... years, as fractions. The
method and the article behind each step are in docs/solvency-ii.md.
"""

from dataclasses import dataclass, replace
from typing import Literal

import numpy as np

from avk.model.measures.stress import Array
from avk.runs.solvency_ii_files import PublishedCurve
from avk.runs.solvency_ii_settings import SolvencySettings, VolatilityAdjustment
from avk.runtime.errors import ConfigError

SPREAD_SHARE = 0.85  # Directive 77d(3), from 2027
SPEED, SPEED_SEK = 0.11, 0.40  # Delegated Regulation 46(1b), from 2027
# EIOPA publishes rates to five decimals. A curve rebuilt from the stated smoothing point and
# ultimate forward rate must return the published one to that rounding.
REBUILT = 2e-5
# EIOPA's parameter file of November 2026 for the rules from 2027 states the first number of years.
# Its curves of that month, and its workbook in the old layout, use the second.
TWO_SMOOTHING_POINTS = {
    "AUD": (10, 30),
    "CAD": (10, 30),
    "CNY": (5, 10),
    "CZK": (10, 15),
    "GBP": (30, 50),
    "HUF": (10, 15),
    "JPY": (20, 30),
    "USD": (20, 30),
}


@dataclass(frozen=True)
class Curve:
    """A run's basic curve and, where it asks for one, the curve with the volatility adjustment."""

    name: str
    basic: Array
    adjusted: Array | None
    adjustment: float  # the volatility adjustment, as a fraction
    up: Array | None = None  # the basic curve in the two interest scenarios
    down: Array | None = None

    @property
    def best_estimate(self) -> Array:
        """The spot rates that value the best estimate."""
        return self.basic if self.adjusted is None else self.adjusted

    def scenario(self, stressed: Array) -> Array:
        """The best-estimate rates in an interest scenario. The volatility adjustment stays: what it
        adds at each maturity today."""
        return stressed + (self.best_estimate - self.basic)


def yearly_forwards(spots: Array) -> Array:
    """The forward rate of each year, which the projection holds constant inside the year."""
    factors = discount_factors(spots)
    forwards: Array = np.append(1.0, factors[:-1]) / factors - 1
    return forwards


def discount_factors(spots: Array) -> Array:
    """The value today of 1 paid after 1, 2, ... years."""
    factors: Array = (1 + spots) ** -np.arange(1.0, len(spots) + 1)
    return factors


def monthly_forwards(spots: Array, months: int) -> Array:
    """The monthly rates of projection steps 0, 1, ...: zero at step 0, the valuation date."""
    monthly = (1 + yearly_forwards(spots)) ** (1 / 12) - 1
    return np.append(0.0, np.repeat(monthly, 12))[:months]


def extrapolated(
    spots: Array, smoothing_point: int, liquid_forward: float, ultimate: float, speed: float
) -> Array:
    """`spots` up to the first smoothing point, then rates that run to the ultimate forward."""
    result = spots.copy()
    years = np.arange(1.0, len(spots) - smoothing_point + 1)
    target = np.log1p(ultimate)
    forward = target + (liquid_forward - target) * -np.expm1(-speed * years) / (speed * years)
    start = smoothing_point * np.log1p(spots[smoothing_point - 1])
    result[smoothing_point:] = np.expm1((start + years * forward) / (smoothing_point + years))
    return result


def run_curve(
    published: PublishedCurve,
    settings: SolvencySettings,
    version: Literal["before_2027", "from_2027"],
) -> Curve:
    """The curves of a run from the published rates and the run file's settings."""
    curve = _asked(published, settings, version)
    if settings.capital is None:
        return curve
    if published.up is None or published.down is None:
        raise ConfigError(
            "Solvency_II.Capital needs the interest scenarios, and the curve file has none. Use "
            "EIOPA's monthly workbook, or a CSV with the columns rate_up and rate_down"
        )
    if not len(published.up) == len(published.down) == len(published.rates):
        raise ConfigError("The interest scenarios need the same maturities as the basic curve")
    if published.stressed_for not in (None, version):
        raise ConfigError(
            f"The workbook has the interest scenarios of {published.stressed_for} and the run "
            f"follows {version}. Use the workbook that EIOPA publishes for {version}, or a CSV "
            "with the columns rate_up and rate_down"
        )
    return replace(curve, up=published.up, down=published.down)


def _asked(
    published: PublishedCurve,
    settings: SolvencySettings,
    version: Literal["before_2027", "from_2027"],
) -> Curve:
    asked = settings.volatility_adjustment
    if asked is None:
        return Curve(published.name, published.rates, None, 0.0)
    if version == "before_2027":
        if asked != "published":
            raise ConfigError(
                "Solvency_II.Volatility_Adjustment must be published for a valuation date before "
                "30 January 2027: EIOPA publishes the adjusted curve"
            )
        if published.adjusted is None:
            raise ConfigError(
                "The curve file has no rates with the volatility adjustment. Use a file that has "
                "them, or remove Solvency_II.Volatility_Adjustment"
            )
        amount = published.adjustment
        if amount is None:
            amount = float(published.adjusted[0] - published.rates[0])
        return Curve(published.name, published.rates, published.adjusted, amount)
    if isinstance(asked, str):
        raise ConfigError(
            "Solvency_II.Volatility_Adjustment needs Sensitivity_Ratio for a valuation date from "
            "30 January 2027: the adjustment then depends on the insurer's own bonds"
        )
    return _rebuilt(published, asked, settings.currency)


def _rebuilt(published: PublishedCurve, asked: VolatilityAdjustment, currency: str) -> Curve:
    """Rules from 2027: adjust the rates up to the first smoothing point, then extrapolate."""

    def known(name: str, *values: float | None) -> float:
        for value in values:
            if value is not None:
                return value
        raise ConfigError(
            f"Solvency_II.Volatility_Adjustment needs {name}: the curve file does not state it"
        )

    spread = asked.risk_corrected_spread
    notional = known(
        "Risk_Corrected_Spread",
        None if spread is None else SPREAD_SHARE * spread,
        published.adjustment,
    )
    if asked.macro_adjustment and currency != "EUR":
        raise ConfigError(
            "Solvency_II.Volatility_Adjustment.Macro_Adjustment is for the euro only "
            "(Directive 2009/138/EC, article 77d(4)). Leave it out"
        )
    amount = asked.sensitivity_ratio * notional + asked.macro_adjustment
    point = int(
        known("First_Smoothing_Point", asked.first_smoothing_point, published.smoothing_point)
    )
    ultimate = known(
        "Ultimate_Forward_Rate", asked.ultimate_forward_rate, published.ultimate_forward
    )
    liquid = known(
        "Last_Liquid_Forward_Rate", asked.last_liquid_forward_rate, published.liquid_forward
    )
    speed = known(
        "Convergence_Speed", asked.convergence_speed, SPEED_SEK if currency == "SEK" else SPEED
    )
    derived = None
    if published.liquid_forward_adjusted is not None and published.liquid_forward is not None:
        moved = published.liquid_forward_adjusted - published.liquid_forward
        derived = moved / np.log1p(published.adjustment) if published.adjustment else None
    weight = known("Last_Forward_Weight", asked.last_forward_weight, derived)
    if not point < len(published.rates):
        raise ConfigError(
            "Solvency_II.Volatility_Adjustment.First_Smoothing_Point must be below the longest "
            "maturity of the curve"
        )
    again = extrapolated(published.rates, point, liquid, ultimate, speed)
    if np.abs(again - published.rates).max() > REBUILT:
        raise ConfigError(
            f"A first smoothing point of {point} years and an ultimate forward rate of "
            f"{ultimate:.4%} do not reproduce the published curve {published.name}. Give the "
            "First_Smoothing_Point, Ultimate_Forward_Rate and Last_Liquid_Forward_Rate that EIOPA "
            "used for this file"
        )
    lifted = published.rates.copy()
    lifted[:point] = (1 + lifted[:point]) * (1 + amount) - 1
    adjusted = extrapolated(
        lifted, point, liquid + weight * float(np.log1p(amount)), ultimate, speed
    )
    return Curve(published.name, published.rates, adjusted, amount)
