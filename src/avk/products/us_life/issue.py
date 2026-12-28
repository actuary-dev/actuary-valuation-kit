"""The net premiums solved at issue, for many policies at once.

Every function walks the policy years once and keeps only the running sums, so its memory grows
with the number of policies and not with the years. `rate(k)` returns each policy's prescribed
death rate in policy year `k`, from 1. docs/united-states.md gives the formulas.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

Vector = npt.NDArray[np.float64]
Whole = npt.NDArray[np.int64]
ByYear = Callable[[int | Whole], Vector]

# The most the renewal net premiums may be worth, relative to the renewal benefits.
RENEWAL_LIMIT = 1.35
ISSUE_ALLOWANCE = 0.0025  # 2.50 per 1,000 of the sum assured


def immediate_payment(interest: Vector) -> Vector:
    """The value at the start of a year of 1 paid at a death spread evenly over the year."""
    result: Vector = (1 - 1 / (1 + interest)) / np.log1p(interest)
    return result


def level_end_lapse(level_premium: Vector, next_premium: Vector) -> Vector:
    """The prescribed lapse at the end of the level period: 80% when the next premium is at
    least 400% higher, which is five times the level premium, otherwise 70%. An increase of
    exactly 400% counts whatever the binary value of the two premiums."""
    return np.where(next_premium >= 5 * level_premium * (1 - 1e-12), 0.8, 0.7)


def limited_ratios(
    benefits: Vector, premiums: Vector, allowance: Vector, renews: npt.NDArray[np.bool_]
) -> tuple[Vector, Vector]:
    """The two shares of the adjusted gross premium. `benefits` and `premiums` hold the values at
    issue in two rows: the level period and the years after it, which only some policies have."""
    needed = benefits.sum(axis=0) + allowance
    ratio = needed / premiums.sum(axis=0)
    limited = ratio * premiums[1] > RENEWAL_LIMIT * benefits[1]
    renewal = np.where(
        limited,
        RENEWAL_LIMIT * benefits[1] / np.where(premiums[1] > 0, premiums[1], 1.0),
        np.where(renews, ratio, 0.0),
    )
    return np.where(limited, (needed - renewal * premiums[1]) / premiums[0], ratio), renewal


def level_term_ratios(
    *,
    term: Whole,
    level: Whole,
    amount: Vector,
    premium: ByYear,
    rate: ByYear,
    level_end: Vector,
    interest: Vector,
) -> tuple[Vector, Vector]:
    """The shares of the adjusted gross premium that are the valuation net premium: in the level
    period, and after it. `level_end` is the prescribed lapse at the end of the level period."""
    benefit = amount * immediate_payment(interest)
    discount = 1 / (1 + interest)
    alive = np.ones(term.size)  # in force at the start of the year, valued at issue
    benefits = np.zeros((2, term.size))
    premiums = np.zeros((2, term.size))
    for year in range(1, int(term.max(initial=0)) + 1):
        insured = year <= term
        death, gross = rate(year), premium(year)
        share = 0.0 if year == 1 else 0.9 if year <= 5 else 1.0
        for part, inside in enumerate((year <= level, year > level)):
            benefits[part] += np.where(insured & inside, alive * death * benefit, 0.0)
            premiums[part] += np.where(insured & inside, alive * gross * share, 0.0)
        lapse = np.where(year < level, 0.06, np.where(year > level, 0.10, level_end))
        alive = alive * (1 - death) * (1 - lapse) * discount
    return limited_ratios(benefits, premiums, ISSUE_ALLOWANCE * amount, term > level)


def whole_life_values(
    *, years: Whole, payments: Whole, amount: Vector, rate: ByYear, interest: Vector, at_once: bool
) -> tuple[Vector, Vector, Vector]:
    """At issue: the value of all benefits, the value of the first year's benefits, and the
    value of 1 at the start of each of the first `payments` years. `at_once` pays a death at the
    moment it happens, otherwise at the end of its year."""
    discount = 1 / (1 + interest)
    benefit = amount * (immediate_payment(interest) if at_once else discount)
    alive = np.ones(years.size)
    benefits, first, annuity = np.zeros((3, years.size))
    for year in range(1, int(years.max(initial=0)) + 1):
        insured = year <= years
        death = rate(year)
        annuity += np.where(insured & (year <= payments), alive, 0.0)
        benefits += np.where(insured, alive * death * benefit, 0.0)
        if year == 1:
            first = benefits.copy()
        alive = np.where(insured, alive * (1 - death) * discount, alive)
    return benefits + alive * amount, first, annuity


def with_first_year_allowance(
    values: Vector, first: Vector, annuity: Vector, limit: Vector, payments: Whole
) -> Vector:
    """The level premium that pays for all benefits and the first-year expense allowance. `limit`
    is the net premium of the 19-payment policy issued one year older."""
    later = np.where(payments > 1, annuity - 1, 1.0)
    renewal = np.minimum((values - first) / later, limit)
    allowance = np.where(payments > 1, np.maximum(renewal - first, 0.0), 0.0)
    result: Vector = (values + allowance) / annuity
    return result


def modified_net_premium(
    *, years: Whole, payments: Whole, amount: Vector, rate: ByYear, interest: Vector
) -> Vector:
    """The level net premium of the commissioners reserve valuation method."""
    values, first, annuity = whole_life_values(
        years=years, payments=payments, amount=amount, rate=rate, interest=interest, at_once=True
    )
    nineteen, _, nineteen_annuity = whole_life_values(
        years=years - 1,
        payments=np.minimum(years - 1, 19),
        amount=amount,
        rate=lambda year: rate(year + 1),
        interest=interest,
        at_once=True,
    )
    return with_first_year_allowance(values, first, annuity, nineteen / nineteen_annuity, payments)


def adjusted_premium(
    *, years: Whole, payments: Whole, amount: Vector, rate: ByYear, interest: Vector
) -> Vector:
    """The adjusted premium of the Standard Nonforfeiture Law, section 5c."""
    values, _, annuity = whole_life_values(
        years=years, payments=payments, amount=amount, rate=rate, interest=interest, at_once=False
    )
    net_level = np.minimum(values / annuity, 0.04 * amount)
    result: Vector = (values + 0.01 * amount + 1.25 * net_level) / annuity
    return result


def later_death_claims(
    *, elapsed: Whole, years: Whole, amount: Vector, rate: ByYear, interest: Vector
) -> Vector:
    """The value of the death claims of the policy years from the one that follows `elapsed`
    completed months, at the start of that year and with no lapses."""
    first = elapsed // 12 + 1
    alive, claims = np.ones(years.size), np.zeros(years.size)
    for later in range(int((years - first).max(initial=-1)) + 1):
        year = np.minimum(first + later, years)
        death = np.where(first + later <= years, rate(year), 0.0)
        claims += alive * death
        alive = alive * (1 - death) / (1 + interest)
    result: Vector = claims * amount * immediate_payment(interest)
    return result


@dataclass(frozen=True)
class NetPremiumTest:
    """The deterministic net premium test of VM-20 section 6.B.2.a for one group."""

    net_premiums: float
    gross_premiums: float
    own_mortality: bool  # the group's own death claims are worth more than the prescribed ones

    @property
    def passed(self) -> bool:
        return self.net_premiums <= self.gross_premiums
