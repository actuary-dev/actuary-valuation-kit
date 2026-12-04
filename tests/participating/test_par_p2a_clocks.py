"""The valuation and policy clocks on the validated PARTICIPATING route."""

import numpy as np
import pytest

from avk.runtime.errors import AvkError

from .conftest import clock_rows, par_policy


@pytest.mark.parametrize(
    "index,duration,age,term,ppt,gap,instalment,paid_up",
    [
        (0, 0, 44, 20, 20, 12, 100000.0, 0),
        (1, 18, 43, 20, 20, 3, 25750.0, 0),
        (2, 132, 33, 20, 10, 12, 100000.0, 0),
        (3, 7, 44, 20, 20, 1, 8750.0, 0),
        (4, 60, 39, 20, 20, 12, 100000.0, 3),
        (5, 96, 37, 20, 20, 12, 100000.0, 0),
        (6, 84, 32, 15, 15, 6, 68675.0, 0),
    ],
)
def test_policy_clocks(par_projection, index, duration, age, term, ppt, gap, instalment, paid_up):
    row = clock_rows()[index]
    grids = par_projection([row])
    scheduled = tuple(range(1, ppt * 12 + 1, gap))
    maturity = term * 12
    steps = range(maturity - duration + 2)
    expected = {
        name: []
        for name in (
            "policy_month",
            "policy_year",
            "completed_years",
            "age",
            "term_months",
            "ppt_months",
            "paid_up_status",
            "in_projection",
            "premium_due",
            "bonus_vests",
            "maturity",
            "instalments_paid",
            "premiums_paid",
            "paid_up_proportion",
            "paid_up_sum_assured",
        )
    }
    for t in steps:
        month = duration + t
        paid = paid_up or sum(due <= month for due in scheduled)
        fraction = paid / len(scheduled)
        values = (
            month,
            -(-month // 12),
            month // 12,
            age + (max(1, month) - 1) // 12,
            maturity,
            ppt * 12,
            bool(paid_up),
            0 < month <= maturity,
            t > 0 and month in scheduled and not paid_up,
            t > 0 and month <= maturity and month % 12 == 0 and not paid_up,
            month == maturity,
            paid,
            paid * instalment,
            fraction,
            row["Sum Assured"] * fraction,
        )
        for name, value in zip(expected, values, strict=True):
            expected[name].append(value)
    for name, values in expected.items():
        np.testing.assert_allclose(
            grids(name)[: len(steps)], values, rtol=0, atol=1e-8, err_msg=name
        )


def test_policy_maturing_on_the_valuation_date_is_rejected(par_case):
    row = par_policy(start="2005-12-31")
    with pytest.raises(AvkError, match=r"1 policy row\(s\) matured before the valuation date"):
        par_case([row])
