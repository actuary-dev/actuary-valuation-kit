"""Independently rebuild the paid-up sums assured and bonus balances (P16)."""

import numpy as np

from .conftest import clock_rows


def test_paid_up_stocks_reconcile_with_opening_lives_and_entrants(par_projection):
    rows = clock_rows()
    grid = par_projection(rows)
    for basis in ("reserving", "be"):
        for policy, row in enumerate(rows):

            def column(name, basis=basis, policy=policy):
                return grid(name, basis, policy=policy)

            survivor = (1 - column("q_monthly") * column("in_projection")) * (
                1 - column("pup_surrender_monthly") * column("in_projection")
            )
            for name, opening, entrant in (
                ("pup_sa_stock", row["Paid Up Sum Assured"], column("paid_up_sum_assured")),
                (
                    "pup_rb_stock",
                    row["Vested Reversionary Bonus"] if row["Policy Status"] == 1 else 0,
                    column("rb_vested"),
                ),
            ):
                rebuilt = np.zeros_like(survivor)
                rebuilt[0] = opening
                flows = column("conversions") * entrant
                maturity = column("maturity")
                for step in range(1, len(rebuilt)):
                    if not maturity[step]:
                        rebuilt[step] = rebuilt[step - 1] * survivor[step] + flows[step]
                np.testing.assert_allclose(column(name), rebuilt, atol=1e-5, rtol=0)
    for name in ("pup_sa_stock", "pup_rb_stock"):
        np.testing.assert_array_equal(grid.get(name, "mc"), grid.get(name, "be"))


def test_inherited_paid_up_benefits_at_valuation(par_projection):
    row = clock_rows()[4]
    grid = par_projection([row])
    for basis in ("reserving", "be", "mc"):
        assert grid("pup_sa_open", basis)[0] == row["Paid Up Sum Assured"]
        assert grid("pup_rb_open", basis)[0] == row["Vested Reversionary Bonus"]
        assert grid("pup_premiums_open", basis)[0] == row["Premiums Paid To Date"]
        assert grid("pup_death_payable", basis)[0] == 315_000 + row["Vested Reversionary Bonus"]
        assert grid("pup_maturity_payable", basis)[0] == (
            row["Paid Up Sum Assured"] + row["Vested Reversionary Bonus"]
        )
