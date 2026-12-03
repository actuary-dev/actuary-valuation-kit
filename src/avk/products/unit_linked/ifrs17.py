"""IFRS 17 measurement ports for investment-related and insurance services."""

from avk.model.lang import Component, at_basis, override, param
from avk.products.unit_linked.formulas import UnitLinked


class UnitLinkedIfrsMeasurement(Component):
    REQUIRES = (
        "acquisition_cost",
        "charges_end",
        "charges_start",
        "claim_expenses",
        "coverage_units",
        "death_non_unit_A",
        "death_non_unit_R",
        "expense_outgo",
        "highest_nav_cost",
        "maturity_guarantee_A",
        "maturity_guarantee_F",
        "maturity_guarantee_R",
        "partial_withdrawal_outgo",
        "premium_income",
        "return_of_charges",
        "sum_at_risk",
        "unit_exit_benefits",
        "unit_reserve",
    )

    def measurement_premiums(self, t):
        """External policyholder premiums."""
        return at_basis("mc", self.premium_income)(t)

    def measurement_claims(self, t):
        """External month-end claims, including funded maturity and settlement payments."""
        return (
            at_basis("mc", self.unit_exit_benefits)(t)
            + at_basis("mc", self.death_non_unit_A)(t)
            + at_basis("mc", self.death_non_unit_R)(t)
            + at_basis("mc", self.return_of_charges)(t)
            + at_basis("mc", self.maturity_guarantee_A)(t)
            + at_basis("mc", self.maturity_guarantee_R)(t)
            + at_basis("mc", self.highest_nav_cost)(t)
            + at_basis("mc", self.maturity_guarantee_F)(t)
        )

    def measurement_claims_start(self, t):
        """Partial withdrawals paid at month start."""
        return at_basis("mc", self.partial_withdrawal_outgo)(t)

    def measurement_acquisition(self, t):
        """Directly attributable initial expenses and commissions."""
        return at_basis("mc", self.acquisition_cost)(t)

    def measurement_maintenance(self, t):
        """Directly attributable maintenance expenses."""
        return at_basis("mc", self.expense_outgo)(t)

    def measurement_claim_expense(self, t):
        """Directly attributable settlement expenses."""
        return at_basis("mc", self.claim_expenses)(t)

    def measurement_risk_outflows(self, t):
        """Death top-ups and expenses exposed to non-financial risk."""
        return (
            at_basis("mc", self.death_non_unit_A)(t)
            + at_basis("mc", self.death_non_unit_R)(t)
            + at_basis("mc", self.expense_outgo)(t)
            + at_basis("mc", self.claim_expenses)(t)
        )

    def measurement_underlying_items(self, t):
        """Value held in the underlying funds."""
        return at_basis("mc", self.unit_reserve)(t)

    def measurement_charges_start(self, t):
        """Charges collected at month start."""
        return at_basis("mc", self.charges_start)(t)

    def measurement_charges_end(self, t):
        """Charges collected at month end."""
        return at_basis("mc", self.charges_end)(t)

    def measurement_coverage(self, t):
        """Investment-related and optional insurance service."""
        return self.coverage_units(t)

    def measurement_ri_premiums(self, t):
        """No premiums on reinsurance held."""
        return 0.0

    def measurement_ri_recoveries(self, t):
        """No recoveries on reinsurance held."""
        return 0.0


class IfrsUnitLinked(UnitLinkedIfrsMeasurement, UnitLinked):
    """Unit-linked contracts measured using the Variable Fee Approach."""

    ifrs_coverage_units_basis = param("ifrs_coverage_units_basis")

    @override
    def coverage_units(self, t):
        """Fund value across all five states, optionally including the insurance sum at risk."""
        return (
            at_basis("mc", self.unit_reserve)(t)
            + self.ifrs_coverage_units_basis * at_basis("mc", self.sum_at_risk)(t)
        ) * (t > 0)
