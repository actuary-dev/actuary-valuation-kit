"""The Solvency II balance sheet, the own funds that count and their movement between two dates.

Section 5 of docs/solvency-ii.md.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from avk.runs.solvency_ii_assets import CLASSES, Asset, held
from avk.runs.solvency_ii_settings import BalanceSettings, CapitalSettings

RESTRICTED = 0.25  # of the unrestricted Tier 1, which keeps it at 20% of all Tier 1: DR 82(3)
SCR_LOWER_TIERS, SCR_TIER_3, MCR_TIER_2 = 0.50, 0.15, 0.20  # DR 82(1) and (2)


@dataclass(frozen=True)
class Liabilities:
    """What the run has calculated: gross best estimates by kind of business, the units held, the
    recoverables after the default adjustment, the risk margin and the two requirements."""

    best_estimates: Mapping[str, float]
    units: float
    recoverables: float
    risk_margin: float
    required: float
    minimum: float


def balance_sheet(
    found: Liabilities, assets: Sequence[Asset], asked: BalanceSettings, capital: CapitalSettings
) -> dict[str, float]:
    """Every line of the balance sheet and of the own funds, in the order of the page."""
    owned = {f"assets_{kind}": held(assets, kind) for kind in CLASSES}
    owned |= {
        "assets_for_unit_linked": found.units,
        "reinsurance_recoverables": found.recoverables,
        "net_deferred_tax_asset": asked.net_deferred_tax_asset,
        "other_assets": asked.other_assets,
    }
    debt = asked.subordinated_tier_1 + asked.subordinated_tier_2 + asked.subordinated_tier_3
    owed = {f"best_estimate_{kind}": value for kind, value in found.best_estimates.items()}
    owed |= {
        "risk_margin": found.risk_margin,
        "net_deferred_tax_liability": capital.net_deferred_tax_liability,
        "subordinated_debt": debt,
        "other_liabilities": asked.other_liabilities,
    }
    total_assets, total_liabilities = sum(owned.values()), sum(owed.values())
    excess = total_assets - total_liabilities
    leaving = asked.own_shares + asked.foreseeable_dividends
    return {
        **owned,
        "total_assets": total_assets,
        **owed,
        "total_liabilities": total_liabilities,
        "excess_of_assets": excess,
        "own_shares": 0.0 - asked.own_shares,  # never "-0.0"
        "foreseeable_dividends": 0.0 - asked.foreseeable_dividends,
        "basic_own_funds": excess + debt - leaving,
        **_tiers(excess - leaving, asked, found.required, found.minimum),
    }


def _tiers(
    left: float, asked: BalanceSettings, required: float, minimum: float
) -> dict[str, float]:
    """The own funds that count towards each requirement, and the two ratios."""
    unrestricted = left - asked.net_deferred_tax_asset
    first = unrestricted + min(asked.subordinated_tier_1, RESTRICTED * max(unrestricted, 0.0))
    second = min(asked.subordinated_tier_2, SCR_LOWER_TIERS * required)
    third = min(
        asked.subordinated_tier_3 + asked.net_deferred_tax_asset,
        SCR_TIER_3 * required,
        SCR_LOWER_TIERS * required - second,
    )
    second_for_minimum = min(asked.subordinated_tier_2, MCR_TIER_2 * minimum)
    for_required, for_minimum = first + second + third, first + second_for_minimum
    amounts = {
        "tier_1": first,
        "tier_2_for_scr": second,
        "tier_3_for_scr": third,
        "tier_2_for_mcr": second_for_minimum,
        "eligible_for_scr": for_required,
        "eligible_for_mcr": for_minimum,
        "solvency_capital_requirement": required,
        "minimum_capital_requirement": minimum,
    }
    if required > 0:
        amounts["scr_ratio"] = for_required / required
    if minimum > 0:
        amounts["mcr_ratio"] = for_minimum / minimum
    return amounts


@dataclass(frozen=True)
class Steps:
    """One product's net best estimate without units and before the default adjustment, from the
    earlier date to this one."""

    opening: float  # N0(0)
    expected: float  # N0(s)
    recurved: float  # N0'(s)
    new: float  # N1(0) of the policies the earlier run did not have
    known: float  # N1(0) of the others

    def items(self, growth: float) -> dict[str, float]:
        """The gain of own funds from each step. `growth` is what 1 has grown to in between."""
        return {
            "expected_interest": -self.opening * (growth - 1),
            "expected_cashflows": -(self.expected - self.opening * growth),
            "change_of_curve": -(self.recurved - self.expected),
            "new_policies": -self.new,
            "experience_and_basis": -(self.known - self.recurved),
        }


def movement(
    opening: Mapping[str, float],
    closing: Mapping[str, float],
    adjustments: tuple[float, float],
    steps: Mapping[str, float],
) -> dict[str, float]:
    """The steps from the earlier basic own funds to today's. `adjustments` are the two default
    adjustments and `steps` those of all products together."""

    def rise(*names: str) -> float:
        return sum(closing[name] - opening[name] for name in names)

    own = [f"assets_{kind}" for kind in CLASSES]
    amounts = {
        **steps,
        "default_adjustment": adjustments[0] - adjustments[1],
        "risk_margin": -rise("risk_margin"),
        "assets": rise(*own),
        "tax_debt_and_other": rise(
            "net_deferred_tax_asset", "other_assets", "own_shares", "foreseeable_dividends"
        )
        - rise("net_deferred_tax_liability", "other_liabilities"),
    }
    return {
        "opening_own_funds": opening["basic_own_funds"],
        **amounts,
        "closing_own_funds": closing["basic_own_funds"],
    }
