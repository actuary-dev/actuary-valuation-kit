"""The catastrophe of Solvency II as a formula of its own.

DR 143 adds 0.0015 to the mortality rate that the insurer uses. The engine's additive shock enters
the table rate, before the extra mortality of the policy, the support factor of credit life and the
mortality share of a rider. The products here get the addition after all of them. Only the kernel
of this run type has the formula: every other run keeps its kernel and its figures.
"""

from functools import cache
from typing import Any

from avk.model.lang import Product, if_, override, run_param

ADDED = "added_deaths"
RATED = frozenset(
    {
        "TERM",
        "UNIT_LINKED",
        "ACCIDENTAL_DEATH_RIDER",
        "CRITICAL_ILLNESS_RIDER",
        "DISABILITY_RIDER",
    }
)


@cache
def with_added_deaths(definition: type[Product], product: str) -> type[Product]:
    """`definition`, made from the built-in `product`, with the addition after its own factors."""
    base: Any = definition
    if product in RATED:

        class AddedDeaths(base):  # type: ignore[misc]
            added_deaths: Any = run_param(ADDED, monthly=True)
            own_mortality_rate = base.mortality_rate

            @override
            def mortality_rate(self, t: Any) -> Any:
                """The product's own annual rate and the added deaths, never above 1."""
                return min(
                    self.own_mortality_rate(t) + self.added_deaths[t] * (self.policy_month(t) > 0),
                    1.0,
                )

        return AddedDeaths
    if product == "CREDIT_LIFE":

        class AddedDeathsOnATable(base):  # type: ignore[misc]
            added_deaths: Any = run_param(ADDED, monthly=True)
            own_mortality_rate = base.mortality_rate

            @override
            def mortality_rate(self, t: Any) -> Any:
                """As above. The flat rate of a policy without a table is prescribed."""
                return min(
                    self.own_mortality_rate(t)
                    + if_(self.policy.Mortality_Flag == 0, 0.0, self.added_deaths[t]),
                    1.0,
                )

        return AddedDeathsOnATable
    return definition
