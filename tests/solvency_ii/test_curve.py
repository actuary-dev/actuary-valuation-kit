"""The Solvency II curve against hand calculations. Every rate is invented."""

import math
from dataclasses import replace
from datetime import date

import numpy as np
import pytest

from avk.runs.solvency_ii_curve import (
    discount_factors,
    extrapolated,
    monthly_forwards,
    run_curve,
    yearly_forwards,
)
from avk.runs.solvency_ii_files import PublishedCurve
from avk.runs.solvency_ii_settings import SolvencySettings
from avk.runtime.errors import ConfigError

SPOTS = np.array([0.02, 0.025, 0.03, 0.031, 0.0315])
SMOOTHING, LIQUID, ULTIMATE, SPEED = 3, 0.035, 0.033, 0.11


def settings(**block: object) -> SolvencySettings:
    return SolvencySettings.model_validate(
        {"Currency": "EUR", "Curve": {"Path": "curve.csv"}, **block}
    )


def published(**changes: object) -> PublishedCurve:
    rates = extrapolated(SPOTS, SMOOTHING, math.log(1 + LIQUID), ULTIMATE, SPEED)
    return replace(PublishedCurve("EUR", rates), **changes)  # type: ignore[arg-type]


def test_monthly_rates_return_the_published_discount_factors() -> None:
    monthly = monthly_forwards(SPOTS, 61)
    assert monthly[0] == 0  # the valuation date itself
    factors = np.cumprod(1 / (1 + monthly))
    assert factors[12::12] == pytest.approx([1.02**-1, 1.025**-2, 1.03**-3, 1.031**-4, 1.0315**-5])
    assert monthly[1] == pytest.approx(1.02 ** (1 / 12) - 1)
    # Year 2: 1.025^2 / 1.02 - 1, in twelve equal steps.
    assert monthly[13:25] == pytest.approx([(1.025**2 / 1.02) ** (1 / 12) - 1] * 12)
    assert yearly_forwards(SPOTS)[1] == pytest.approx(1.025**2 / 1.02 - 1)
    assert discount_factors(SPOTS)[4] == pytest.approx(1.0315**-5)


def test_the_new_extrapolation_starts_at_the_smoothing_point() -> None:
    liquid = math.log(1.035)
    curve = extrapolated(SPOTS, SMOOTHING, liquid, ULTIMATE, SPEED)
    assert curve[:3].tolist() == SPOTS[:3].tolist()
    target = math.log(1.033)
    forward = target + (liquid - target) * (1 - math.exp(-0.22)) / 0.22
    assert curve[4] == pytest.approx((1.03**3 * math.exp(2 * forward)) ** (1 / 5) - 1, rel=1e-14)


def test_the_adjustment_from_2027_moves_the_liquid_part_only() -> None:
    curve = published(liquid_forward=math.log(1.035), smoothing_point=3, ultimate_forward=ULTIMATE)
    asked = settings(
        Volatility_Adjustment={
            "Sensitivity_Ratio": 0.6,
            "Risk_Corrected_Spread": 0.004,
            "Last_Forward_Weight": 0.3,
        }
    )
    result = run_curve(curve, asked, "from_2027")
    amount = 0.85 * 0.6 * 0.004
    assert result.adjustment == pytest.approx(amount)
    assert result.adjusted is not None
    assert result.adjusted[2] == pytest.approx(1.03 * (1 + amount) - 1)
    target = math.log(1.033)
    liquid = math.log(1.035) + 0.3 * math.log(1 + amount)
    forward = target + (liquid - target) * (1 - math.exp(-0.11)) / 0.11
    start = (1.03 * (1 + amount)) ** 3
    assert result.adjusted[3] == pytest.approx((start * math.exp(forward)) ** (1 / 4) - 1)
    assert result.basic is curve.rates


def test_the_adjustment_before_2027_is_the_published_curve() -> None:
    adjusted = SPOTS + 0.002
    curve = published(adjusted=adjusted, adjustment=0.002)
    result = run_curve(curve, settings(Volatility_Adjustment="published"), "before_2027")
    assert result.best_estimate is adjusted
    assert run_curve(curve, settings(), "before_2027").best_estimate is curve.rates


@pytest.mark.parametrize(
    ("version", "asked", "message"),
    [
        ("from_2027", "published", "needs Sensitivity_Ratio"),
        ("before_2027", {"Sensitivity_Ratio": 0.5}, "must be published"),
        ("before_2027", "published", "no rates with the volatility adjustment"),
        ("from_2027", {"Sensitivity_Ratio": 0.5}, "needs Risk_Corrected_Spread"),
        (
            "from_2027",
            {
                "Sensitivity_Ratio": 0.5,
                "Risk_Corrected_Spread": 0.004,
                "First_Smoothing_Point": 2,
                "Ultimate_Forward_Rate": 0.033,
                "Last_Liquid_Forward_Rate": 0.0344,
                "Last_Forward_Weight": 1,
            },
            "do not reproduce the published curve",
        ),
    ],
)
def test_a_curve_that_cannot_be_built_says_what_is_missing(
    version: str, asked: object, message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        run_curve(published(), settings(Volatility_Adjustment=asked), version)  # type: ignore[arg-type]


def test_the_rule_version_follows_the_valuation_date() -> None:
    assert settings().version(date(2027, 1, 29)) == "before_2027"
    assert settings().version(date(2027, 1, 30)) == "from_2027"
    assert settings(Rule_Version="from_2027").version(date(2025, 12, 31)) == "from_2027"
