"""Net premium reserve: a net premium reserve beside the product's own bases.

Each policy starts as one life at the valuation date. Premiums and expenses fall at the start
of a month, claims and maturities at its end. The reserve is reported at the end of the month.
Shocks and stresses do not move this basis.
"""

from avk.model.lang import Component, at_basis, if_, int_axis, keymap, nxt, param, prev, table


class NprBasis(Component):
    """Net premium reserve."""

    REQUIRES = (
        "age",
        "eligible_reserve_lives",
        "maturity",
        "modal_factor",
        "policy_month",
    )
    npr_interest_rate = param("npr_interest_rate")
    npr_mortality_margin = param("npr_mortality_margin")
    npr_zillmer_rate = param("npr_zillmer_rate")
    npr_start_mortality = table(
        "mortality/npr_age",
        axes=(
            int_axis("npr_start_age", below="error", above="clamp"),
            keymap("Gender_Code", unknown="error", above="error"),
        ),
    )

    def npr_interest(self, t):
        """The month's interest rate; none at the valuation instant."""
        return ((1 + self.npr_interest_rate) ** (1 / 12) - 1) * (t > 0)

    def npr_mortality(self, t):
        """The annual death rate of the table with the margin, never above 1."""
        return min(
            self.mortality[self.age(t), self.policy.Gender_Code]
            * self.policy.EMR
            * (1 + self.npr_mortality_margin),
            1.0,
        )

    def npr_q(self, t):
        """The month's death rate."""
        return (1 - (1 - self.npr_mortality(t)) ** (1 / 12)) * (t > 0) * (self.policy_month(t) > 0)

    def npr_w(self, t):
        """This basis has no lapses."""
        return 0.0

    def npr_death(self, t):
        """The benefit of a death in the month."""
        return self.policy.Sum_Assured

    def npr_matured(self, t):
        """The benefit of a policy that reaches the end of its term."""
        return self.policy.Premium_Amount * self.policy.Premium_Payment_Term

    def npr_opening(self, t):
        """Lives at the start of the month."""
        return prev(self.npr_closing, 1.0)

    def npr_survivors(self, t):
        """Lives after the month's deaths and lapses, before any maturity."""
        return self.npr_opening(t) * (1 - self.npr_q(t)) * (1 - self.npr_w(t))

    def npr_closing(self, t):
        """Lives still insured at the end of the month."""
        return self.npr_survivors(t) * (1 - self.maturity(t))

    def npr_benefits(self, t):
        """Benefits paid at the end of the month."""
        return (
            self.npr_opening(t) * self.npr_q(t) * self.npr_death(t)
            + self.npr_survivors(t) * self.maturity(t) * self.npr_matured(t)
        ) * (t > 0)

    def npr_pv_benefits(self, t):
        """Value at the start of the month of this and all later benefits."""
        return (nxt(self.npr_pv_benefits, 0.0) + self.npr_benefits(t)) / (1 + self.npr_interest(t))

    def npr_instalment(self, t):
        """The instalment due at the start of the month for an annual premium of 1."""
        return (
            self.modal_factor(t)
            * if_(
                self.policy.Premium_Frequency == 12,
                1,
                self.policy_month(t) % (12 / self.policy.Premium_Frequency) == 1,
            )
            * (t > 0)
            * (self.policy_month(t) > 0)
            * (self.policy_month(t) <= self.policy.Premium_Payment_Term * 12)
        )

    def npr_pv_instalments(self, t):
        """Value at the start of the month of an annual premium of 1, paid as in the contract."""
        return self.npr_opening(t) * self.npr_instalment(t) + nxt(self.npr_pv_instalments, 0.0) / (
            1 + self.npr_interest(t)
        )

    # The net premium: the same lives, benefits and instalments counted from the start of the
    # policy. In these columns month t is policy month t.

    def npr_start_year(self, t):
        """The policy year of policy month t; the first year at the valuation instant."""
        return (max(t, 1) - 1) // 12 + 1

    def npr_start_age(self, t):
        """The age in policy month t."""
        return self.policy.Age_at_Entry + self.npr_start_year(t) - 1

    def npr_start_rate(self, t):
        """The annual death rate in policy month t, with the margin, never above 1."""
        return min(
            self.npr_start_mortality[self.npr_start_age(t), self.policy.Gender_Code]
            * self.policy.EMR
            * (1 + self.npr_mortality_margin),
            1.0,
        )

    def npr_start_q(self, t):
        """The death rate of policy month t."""
        return (
            (1 - (1 - self.npr_start_rate(t)) ** (1 / 12))
            * (t > 0)
            * (t <= self.policy.Policy_Term * 12)
        )

    def npr_start_death(self, t):
        """The benefit of a death in policy month t."""
        return self.policy.Sum_Assured

    def npr_start_matured(self, t):
        """The benefit at the end of the term."""
        return self.policy.Premium_Amount * self.policy.Premium_Payment_Term

    def npr_start_opening(self, t):
        """Lives at the start of policy month t, of one life insured."""
        return prev(self.npr_start_closing, 1.0)

    def npr_start_closing(self, t):
        """Lives at the end of policy month t."""
        return self.npr_start_opening(t) * (1 - self.npr_start_q(t))

    def npr_start_pv_benefits(self, t):
        """Value at the start of policy month t of this and all later benefits."""
        return (
            nxt(self.npr_start_pv_benefits, 0.0)
            + (
                self.npr_start_opening(t) * self.npr_start_q(t) * self.npr_start_death(t)
                + self.npr_start_closing(t)
                * (t == self.policy.Policy_Term * 12)
                * self.npr_start_matured(t)
            )
            * (t > 0)
        ) / (1 + self.npr_interest(t))

    def npr_start_pv_instalments(self, t):
        """Value at the start of policy month t of an annual premium of 1."""
        return self.npr_start_opening(t) * (
            self.modal_factor(t)
            * if_(
                self.policy.Premium_Frequency == 12,
                1,
                t % (12 / self.policy.Premium_Frequency) == 1,
            )
            * (t > 0)
            * (t <= self.policy.Premium_Payment_Term * 12)
        ) + nxt(self.npr_start_pv_instalments, 0.0) / (1 + self.npr_interest(t))

    def npr_net_premium_pp(self, t):
        """The level annual net premium: benefits over instalments, both valued at the start of
        the policy."""
        return if_(
            t == 0,
            self.npr_start_pv_benefits(t) / self.npr_start_pv_instalments(t),
            prev(self.npr_net_premium_pp, 0.0),
        )

    def npr_net_premium(self, t):
        """The annual net premiums of the policies in force on best estimate."""
        return self.npr_net_premium_pp(t) * at_basis("be", self.eligible_reserve_lives)(t)

    def npr_allowance(self, t):
        """The Zillmer allowance spread over the premiums, for one year."""
        return if_(
            t == 0,
            self.npr_zillmer_rate * self.policy.Sum_Assured / self.npr_start_pv_instalments(t),
            prev(self.npr_allowance, 0.0),
        )

    def npr_unfloored(self, t):
        """Benefits less net premiums and the allowance, per life insured at the month's end."""
        return (
            nxt(self.npr_pv_benefits, 0.0)
            - (self.npr_net_premium_pp(t) + self.npr_allowance(t))
            * nxt(self.npr_pv_instalments, 0.0)
        ) / max(self.npr_closing(t), 1e-300)

    def npr_reserve_pp(self, t):
        """The reserve per policy in force at the end of the month, never negative."""
        return max(self.npr_unfloored(t), 0.0)

    def npr_reserve(self, t):
        """The reserve of the policies in force on best estimate."""
        return self.npr_reserve_pp(t) * at_basis("be", self.eligible_reserve_lives)(t)
