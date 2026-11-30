"""Unit-linked own-funds loss is measured on the non-unit liability."""

from avk.model.lang import Component, if_


class UnitLinkedStressSources(Component):
    REQUIRES = (
        "A_begin",
        "A_end",
        "D_begin",
        "R_begin",
        "disc_charge_pp",
        "eligible_reserve_lives",
        "floor_db",
        "fund_close_total",
        "gf_bel",
        "lock_in",
        "pusa_close",
        "rpu_close_total",
        "rpu_tpp_close",
        "sa_eff",
        "unit_reserve",
    )

    def gf_bel_pp(self, t):
        """Non-unit BEL per eligible policy, undefined after the last exit."""
        return self.gf_bel(t) / self.eligible_reserve_lives(t)

    def lives_begin(self, t):
        """Opening lives across the active, discontinued and paid-up states."""
        return self.A_begin(t) + self.D_begin(t) + self.R_begin(t)

    def sv_non_unit_pp(self, t):
        """Discontinuance income, as a liability per policy."""
        return (
            -self.A_end(t)
            * self.disc_charge_pp(t)
            * self.lock_in(t)
            / self.eligible_reserve_lives(t)
        )

    def death_strain_pp(self, t):
        """Death benefit above units if all surviving active and paid-up lives die."""
        return (
            self.A_end(t)
            * if_(
                self.policy.V_death_benefit_type == 1,
                max(
                    self.sa_eff(t) - self.fund_close_total(t),
                    self.floor_db(t) - self.fund_close_total(t),
                    0,
                ),
                max(self.sa_eff(t), self.floor_db(t) - self.fund_close_total(t)),
            )
            + if_(
                self.policy.V_death_benefit_type == 1,
                max(
                    self.pusa_close(t) - self.rpu_close_total(t),
                    self.policy.V_min_db_premium_multiple * self.rpu_tpp_close(t)
                    - self.rpu_close_total(t),
                    0,
                ),
                max(
                    self.pusa_close(t),
                    self.policy.V_min_db_premium_multiple * self.rpu_tpp_close(t)
                    - self.rpu_close_total(t),
                ),
            )
        ) / self.eligible_reserve_lives(t)

    def capital_bel_total(self, t):
        """Income-positive total liability used to calculate operational risk."""
        return -(self.unit_reserve(t) + self.gf_bel(t))

    def no_reinsurance(self, t):
        """No reinsurance is modelled."""
        return 0.0
