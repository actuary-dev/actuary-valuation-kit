"""Term with critical illness cover: the sum assured is paid once, on the earlier of death and
the diagnosis of a covered illness."""

from avk.model.lang import at_basis, by_basis, clip, int_axis, keymap, override, param, table
from avk.products.common.case_shocks import CaseShocks
from avk.products.term.formulas import Term


class IllnessClaims(CaseShocks):
    """Claims for a covered illness among the lives that survive the month, and their benefit."""

    REQUIRES = ("age", "policy_month", "lives_begin", "deaths")
    illness = table(
        "morbidity",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Gender_Code", unknown="error", above="error"),
        ),
    )
    illness_margin = by_basis(reserving=param("prudent_margin_morbidity"), be=0.0)

    def illness_rate(self, t):
        """The annual rate of a first diagnosis, with a case's morbidity shock and the margin."""
        return min(
            clip(
                (self.illness[self.age(t), self.policy.Gender_Code] + self.morbidity_add[t])
                * self.morbidity_mult[t],
                0.0,
                1.0,
            )
            * (1 + self.illness_margin),
            1.0,
        )

    def illness_monthly(self, t):
        """The monthly rate, none before the policy starts."""
        return (1 - (1 - self.illness_rate(t)) ** (1 / 12)) * (self.policy_month(t) > 0)

    def illness_claims(self, t):
        """Lives diagnosed in the month. The policy ends with the claim."""
        return (self.lives_begin(t) - self.deaths(t)) * self.illness_monthly(t) * (t > 0)

    def illness_benefits(self, t):
        """The sum assured on each illness claim."""
        return self.policy.Sum_Assured * self.illness_claims(t)


class CriticalIllnessTerm(IllnessClaims, Term):
    """Term with critical illness cover. The reinsurer covers deaths only."""

    CODE = "CRITICAL_ILLNESS_TERM"
    LABEL = "Term with critical illness cover"

    @override
    def lapses(self, t):
        """Lapses from the lives that neither died nor claimed."""
        return (self.lives_begin(t) - self.deaths(t) - self.illness_claims(t)) * (
            self.w(t)
            + (1 - self.w(t)) * self.case_mass_lapse * (t == 1 and self.policy_month(t) > 0)
        )

    @override
    def maturities(self, t):
        """Every life left leaves in the last month of the term."""
        return (
            self.lives_begin(t) - self.deaths(t) - self.illness_claims(t) - self.lapses(t)
        ) * self.maturity(t)

    @override
    def lives_end(self, t):
        """Lives after deaths, illness claims, lapses and maturities."""
        return max(
            self.lives_begin(t)
            - self.deaths(t)
            - self.illness_claims(t)
            - self.lapses(t)
            - self.maturities(t),
            0.0,
        )

    @override
    def claim_expenses(self, t):
        """The cost of settling each death and illness claim."""
        return (
            self.policy.Sum_Assured
            * ((self.policy.claim_expense_percent * self.expense_mult[t]) / 100)
            * (self.deaths(t) + self.illness_claims(t))
            * (t > 0)
        )

    @override
    def benefit_outgo(self, t):
        """Death, illness and surrender benefits."""
        return self.death_benefits(t) + self.illness_benefits(t) + self.surrender_benefits(t)

    @override
    def ifrs_claim_expense(self, t):
        """The IFRS 17 settlement cost of the month's best-estimate deaths and illness claims."""
        return (
            self.ifrs_claim_schedule[12 * ((self.policy_month(t) - 1) // 12)]
            * (at_basis("be", self.deaths)(t) + at_basis("be", self.illness_claims)(t))
            * self.expense_mult[t]
            * self.ifrs_case_price(t)
        )
