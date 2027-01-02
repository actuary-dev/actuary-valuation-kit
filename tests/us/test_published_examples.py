"""The net premiums of two published examples, from the figures that the examples print.

Neither example prints its whole mortality table, so the values at issue are taken as given and AVK
works out what follows from them. Both pay deaths at the end of the year; AVK pays them at once.
"""

import numpy as np
import pytest

from avk.products.us_life import issue


def test_term_example_of_the_soa_smaller_insurance_company_section() -> None:
    """T. Cardinal, "Term Net Premium Reserve (NPR) Calculation", March 2014, slides 4 to 7: male
    35, 20-year level term to age 95, 1,000,000, premium 610 and then 7,100 and 8,060."""
    after = 1606.80  # value at issue of the benefits after the level period
    benefits = np.array([[8718.51 - after], [after]])
    premiums = np.array([[4366.92], [3006.10]])
    amount = np.array([1_000_000.0])
    level, renewal = issue.limited_ratios(
        benefits, premiums, issue.ISSUE_ALLOWANCE * amount, np.full(amount.shape, True)
    )
    assert renewal[0] == pytest.approx(0.722, abs=0.0005)
    assert level[0] == pytest.approx(2.072, abs=0.0005)
    second_year, sixth_year = level[0] * 0.9 * 610, level[0] * 610
    assert second_year == pytest.approx(1137.66, abs=0.01)
    assert sixth_year == pytest.approx(1264.07, abs=0.01)
    assert renewal[0] * 7100 == pytest.approx(5123.31, abs=0.02)
    assert renewal[0] * 8060 == pytest.approx(5816.03, abs=0.02)
    assert issue.level_end_lapse(np.array([610.0]), np.array([7100.0]))[0] == 0.8


def test_modified_premium_example_of_an_insurance_textbook() -> None:
    """https://www2.imms.com/members/3rdparty/AmerCol/lifebook/chap18a.htm, per 1,000: age 32 and
    5.5%. The 20-year endowment meets the 19-payment limit and the ordinary life policy does not."""
    first, limit, discount = 1.735, 12.209, 1 / 1.055
    survives = discount - first / 1000  # to the end of the first year, with interest
    later_benefits, later_annuity = 374.722, 11.994  # endowment, one year older
    values, annuity = first + survives * later_benefits, 1 + survives * later_annuity
    [premium] = issue.with_first_year_allowance(
        np.array([values]),
        np.array([first]),
        np.array([annuity]),
        np.array([limit]),
        np.array([20]),
    )
    assert premium == pytest.approx(29.701, abs=0.001)
    assert later_benefits - premium * later_annuity == pytest.approx(18.49, abs=0.01)

    # Ordinary life: the premium after the first year is the net level premium at age 33, 8.94.
    annuity = 15.0  # any value: the premium does not depend on it when the limit does not apply
    values = first + 8.94 * (annuity - 1)
    [premium] = issue.with_first_year_allowance(
        np.array([values]),
        np.array([first]),
        np.array([annuity]),
        np.array([limit]),
        np.array([68]),
    )
    assert premium == pytest.approx(8.94, abs=1e-9)
