"""Statutory interest rates (VM-20 section 3.C.2, Standard Valuation Law section 4b, VM-02
section 3). Rates are decimals: 0.035 is 3.5% a year."""

import numpy as np
import numpy.typing as npt

Rates = npt.NDArray[np.float64]


def quarter_up(rate: npt.ArrayLike) -> Rates:
    """The nearest quarter of 1%; a rate halfway between two quarters goes up. Rounding to twelve
    places first makes 4.375% a tie although it has no exact binary value."""
    return np.floor(np.round(np.asarray(rate, dtype=np.float64) * 400, 12) + 0.5) / 400


def quarter_down(rate: npt.ArrayLike) -> Rates:
    """The nearest quarter of 1%; a rate halfway between two quarters goes down."""
    return np.ceil(np.round(np.asarray(rate, dtype=np.float64) * 400, 12) - 0.5) / 400


def statutory_rate(
    average_12: float, average_36: float, guarantee_years: int, previous: float | None = None
) -> float:
    """The calendar year statutory valuation rate from the averages of the published corporate
    bond yield over the 12 and 36 months to 30 June of the year before issue. A change of less
    than half of 1% from the `previous` year's rate is not made."""
    weight = 0.50 if guarantee_years <= 10 else 0.45 if guarantee_years <= 20 else 0.35
    reference = min(average_12, average_36)
    rate = (
        0.03 + weight * (min(reference, 0.09) - 0.03) + weight / 2 * (max(reference, 0.09) - 0.09)
    )
    rounded = float(quarter_down(rate))
    if previous is not None and round(abs(rounded - previous), 9) < 0.005:
        return previous
    return rounded


def term_rate(statutory: npt.ArrayLike) -> Rates:
    """The net premium reserve rate of level term, and of a secondary guarantee: the statutory
    rate plus 1.5%, at most 125% of it."""
    rate = np.asarray(statutory, dtype=np.float64)
    return np.round(np.minimum(rate + 0.015, quarter_up(rate * 1.25)), 12)


def cash_value_rate(statutory: npt.ArrayLike, floor: float) -> Rates:
    """The rate of the smallest cash value: 125% of the statutory rate, not below the floor."""
    return np.maximum(quarter_up(np.asarray(statutory, dtype=np.float64) * 1.25), floor)
