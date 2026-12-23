"""The policy calendar and the annual-to-monthly decrement rates of level-term products."""

from avk.model.lang import Component, by_basis, clip, if_, int_axis, keymap, param, table
from avk.products.common.case_shocks import CaseShocks


class PolicyCalendar(Component):
    """Policy month, policy year and age, and the maturity month of a term in whole years."""

    def policy_month(self, t):
        """Months since the policy started: those already elapsed plus the projection month."""
        return self.policy.Duration_in_Months + t

    def policy_year(self, t):
        """Policy year, from 1."""
        return (self.policy_month(t) - 1) // 12 + 1

    def age(self, t):
        """Age: entry age plus completed policy years."""
        return self.policy.Age_at_Entry + (self.policy_month(t) - 1) // 12

    def term_months(self, t):
        """The policy term in months."""
        return self.policy.Policy_Term * 12

    def maturity(self, t):
        """1 in the month the policy reaches the end of its term."""
        return self.policy_month(t) == self.term_months(t)


class LoadedRates(PolicyCalendar, CaseShocks):
    """The mortality table and the margins on mortality and lapse.

    The reserving basis loads each annual rate by (1 + MAD); the best-estimate basis uses the
    rate without a margin.
    """

    mortality = table(
        "mortality",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Gender_Code", unknown="error", above="error"),
        ),
    )
    mad_mortality = by_basis(reserving=param("prudent_margin_mortality"), be=0.0)
    mad_lapse = by_basis(reserving=param("prudent_margin_lapse"), be=0.0)

    def mortality_rate(self, t):
        """Annual mortality from policy month 1, loaded by (1 + MAD), never above 1."""
        return min(
            clip(
                (self.mortality[self.age(t), self.policy.Gender_Code] + self.mortality_add[t])
                * self.mortality_mult[t],
                0.0,
                1.0,
            )
            * (self.policy_month(t) > 0)
            * (1 + self.mad_mortality),
            1.0,
        )

    def q(self, t):
        """Monthly mortality, decremented rather than divided; none at the valuation instant."""
        return (1 - (1 - self.mortality_rate(t)) ** (1 / 12)) * (t > 0)


class PremiumDateLapses(LoadedRates):
    """Lapses tested only in a month when a premium falls due (`lapse_due`)."""

    REQUIRES = ("lapse_due",)
    persistency = table(
        "lapse_rates_term",
        value="Lapse Rate",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )

    def lapse_rate(self, t):
        """Annual lapse rate on a premium due month, loaded by (1 + MAD)."""
        return (
            clip(
                (
                    self.persistency[self.policy_year(t), self.policy.Distribution_Channel]
                    + self.lapse_add[t]
                )
                * self.lapse_mult[t],
                max(
                    0.0,
                    self.persistency[self.policy_year(t), self.policy.Distribution_Channel]
                    - self.lapse_maximum_decrease[t],
                ),
                1.0,
            )
            * self.lapse_due(t)
            * (1 + self.mad_lapse)
            * if_(
                self.lapses_after_payment_term,
                1.0,
                self.policy_month(t) <= self.policy.Premium_Payment_Term * 12,
            )
        )

    def w(self, t):
        """Monthly lapse, with the premium frequency as the exponent; none at month 0."""
        return (1 - (1 - self.lapse_rate(t)) ** (1 / self.policy.Premium_Frequency)) * (t > 0)


class MonthlySurrenders(LoadedRates):
    """Surrenders in any month after issue except the maturity month, and after the premium
    payment term only when `lapses_after_payment_term` is 1. The product binds its
    `surrender_table` by policy year and channel."""

    def surrender_rate(self, t):
        """Annual surrender rate by policy year and channel, loaded by (1 + MAD): none before
        issue, none in the maturity month, and after the premium payment term only when
        surrenders continue after it."""
        return (
            clip(
                (
                    self.surrender_table[self.policy_year(t), self.policy.Distribution_Channel]
                    + self.lapse_add[t]
                )
                * self.lapse_mult[t],
                max(
                    0.0,
                    self.surrender_table[self.policy_year(t), self.policy.Distribution_Channel]
                    - self.lapse_maximum_decrease[t],
                ),
                1.0,
            )
            * (1 + self.mad_lapse)
            * (self.policy_month(t) > 0)
            * (self.policy_month(t) < self.term_months(t))
            * if_(
                self.lapses_after_payment_term,
                1.0,
                self.policy_month(t) <= self.policy.Premium_Payment_Term * 12,
            )
        )
