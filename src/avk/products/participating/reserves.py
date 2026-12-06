"""Gross premium valuation with prospective floors on the reserving basis."""

from avk.model.lang import Component, at_basis, if_, nxt


class Reserves(Component):
    """Roll the held reserve back and apply floors per surviving policy."""

    REQUIRES = (
        "disc_rate",
        "in_force_end",
        "liability_if",
        "maturity",
        "net_outgo",
        "paid_up_status",
        "policy_month",
        "rb_vested",
        "sa_on_death",
        "ssv_comparator",
        "sv_pp",
        "term_months",
    )

    def res_in_force(self, t):
        """Reserving population at month-end."""
        return at_basis("reserving", self.in_force_end)(t)

    def res_rate(self, t):
        """Monthly valuation rate."""
        return at_basis("reserving", self.disc_rate)(t)

    def res_net_outgo(self, t):
        """End-of-month net outgo on the reserving basis."""
        return at_basis("reserving", self.net_outgo)(t)

    def res_unfloored_if(self, t):
        """Prospective reserving liability before applying floors."""
        return at_basis("reserving", self.liability_if)(t)

    def res_roll(self, t):
        """Prior month-end value of this month's outgo and held reserve."""
        return (self.res_held_if(t) + self.res_net_outgo(t)) / (1 + self.res_rate(t))

    def res_raw_if(self, t):
        """GPV before this month's floors, using next month's held reserve."""
        return nxt(self.res_roll, 0)

    def res_raw_pp(self, t):
        """GPV before this month's floors per surviving reserving policy."""
        return if_(
            self.res_in_force(t) <= 1e-9,
            0,
            self.res_raw_if(t) / max(self.res_in_force(t), 1e-9),
        )

    def res_closed(self, t):
        """Whether the end-of-month reserve is past the coverage period."""
        return 1.0 * ((self.policy_month(t) > self.term_months(t)) or self.maturity(t))

    def res_floor_sv(self, t):
        """Surrender floor on the reserving basis's central return path."""
        return if_(self.res_closed(t), 0, at_basis("reserving", self.sv_pp)(t))

    def res_floor_paid_up(self, t):
        """Comparator floor for a contract already paid-up at valuation."""
        return if_(self.paid_up_status(t), at_basis("reserving", self.ssv_comparator)(t), 0)

    def reserve_pp(self, t):
        """Held GPV reserve per policy at the end of the month."""
        return if_(
            self.res_closed(t),
            0,
            max(
                self.res_raw_pp(t),
                self.policy.R_reserve_floor,
                self.res_floor_sv(t),
                self.res_floor_paid_up(t),
            ),
        )

    def reserve_floor_code(self, t):
        """Binding reserve component, with half a paisa of tie tolerance."""
        return if_(
            self.res_closed(t),
            0,
            if_(
                self.reserve_pp(t) <= self.res_raw_pp(t) + 0.005,
                1,
                if_(
                    max(
                        self.reserve_pp(t) - self.res_floor_sv(t),
                        self.res_floor_sv(t) - self.reserve_pp(t),
                    )
                    < 0.005,
                    2,
                    if_(
                        max(
                            self.reserve_pp(t) - self.res_floor_paid_up(t),
                            self.res_floor_paid_up(t) - self.reserve_pp(t),
                        )
                        < 0.005,
                        3,
                        4,
                    ),
                ),
            ),
        )

    def res_held_if(self, t):
        """Held reserve weighted by the reserving population."""
        return self.reserve_pp(t) * self.res_in_force(t)

    def res_floor_adjustment(self, t):
        """Additional reserve set by the floors."""
        return self.res_held_if(t) - self.res_raw_if(t)

    def res_rolled_forward(self, t):
        """Next month's reserve implied by this month's holding and next month's outgo."""
        return self.res_held_if(t) * (1 + nxt(self.res_rate, 0)) - nxt(self.res_net_outgo, 0)

    def res_roll_overshoot(self, t):
        """Excess over the next month's held reserve attributable to this month's floor."""
        return self.res_rolled_forward(t) - nxt(self.res_held_if, 0)

    def sar_raw_pp(self, t):
        """Death sum assured plus vested reserving bonus less the held reserve."""
        return self.sa_on_death(t) + at_basis("reserving", self.rb_vested)(t) - self.reserve_pp(t)

    def sar_pp(self, t):
        """Sum at risk per policy, floored at zero."""
        return max(0, self.sar_raw_pp(t))

    def sar_if(self, t):
        """Sum at risk weighted by reserving lives."""
        return self.sar_pp(t) * self.res_in_force(t)
