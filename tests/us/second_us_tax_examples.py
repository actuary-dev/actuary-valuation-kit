"""Five invented policy examples, each checked under both section 7702 choices."""

import numpy as np

from tests.us.second_us_tax import second_tax


def test_level_cover_after_fee(method):
    result = second_tax(
        dict(
            method=method,
            issue_age=42,
            F=1000,
            A=610,
            net_cash_flow=[-10],
            c=10 / 816,
            j=0,
            i=0,
            q_start_age=42,
            q=[1] * (95 - 42),
        )
    )
    assert result["x"].tolist() == [42]
    assert result["Y"].tolist() == [600]
    if method == "corridor":
        np.testing.assert_allclose(result["TAX_FACTOR"], [2.36])
        np.testing.assert_allclose(result["R_charge"], [816])
        np.testing.assert_allclose(result["A"], [590])
        np.testing.assert_allclose(result["D"], [1392.40])
        np.testing.assert_allclose(result["R"], [802.40])
    else:
        np.testing.assert_allclose(result["P"], [1])
        np.testing.assert_allclose(result["R_charge"], [400])
        np.testing.assert_allclose(result["A"], [600 - 4000 / 816])
        np.testing.assert_allclose(result["D"], [1000])
    assert result["TAX_BENEFIT_RAISED"].tolist() == [method == "corridor"]
    assert "cannot establish tax qualification" in result["scope"]


def test_increasing_cover_crosses_policy_anniversary(method):
    # Cross the last table age for the cash value test, so P goes from 1/1.04 to 1.
    age = 45 if method == "corridor" else 94
    result = second_tax(
        dict(
            method=method,
            cover="increasing",
            issue_age=age,
            first_month=12,
            F=100,
            A=500,
            net_cash_flow=[0, 5.75],
            c=[0.01, 0],
            j=[0, 0.02],
            i=0.04,
            q_start_age=45,
            q=[0] * (95 - 45),
        )
    )
    assert result["x"].tolist() == [age, age + 1]
    if method == "corridor":
        np.testing.assert_allclose(result["f"], [2.15, 2.09])
        np.testing.assert_allclose(result["insurance_charge"], [5.75, 0])
        np.testing.assert_allclose(result["A"], [494.25, 510])
        np.testing.assert_allclose(result["B"], [594.25, 610])
        np.testing.assert_allclose(result["D"], [1062.6375, 1065.90])
    else:
        assert result["w"] == 95
        np.testing.assert_allclose(result["f"], [1.04, 1])
        np.testing.assert_allclose(result["insurance_charge"], [1, 0])
        np.testing.assert_allclose(result["A"], [499, 514.845])
        np.testing.assert_allclose(result["D"], [599, 614.845])


def test_cash_value_recursion_stops_at_age_100(method):
    result = second_tax(
        dict(
            method=method,
            issue_age=98,
            first_month=12,
            F=1050,
            A=1000,
            net_cash_flow=[0] * 14,
            c=0,
            j=0,
            i=0.1,
            q_start_age=98,
            q=[0.25, 0.5, 0.75],
        )
    )
    months = [0, 1, 12, 13]
    assert result["x"][months].tolist() == [98, 99, 99, 100]
    if method == "corridor":
        np.testing.assert_allclose(result["D"], 1050)
    else:
        assert result["w"] == 100
        two_year_value = 0.25 / 1.1 + 0.75 / 1.1**2
        np.testing.assert_allclose(result["P"][months], [two_year_value, 1 / 1.1, 1 / 1.1, 1])
        np.testing.assert_allclose(result["D"][months], [1000 / two_year_value, 1100, 1100, 1050])


def test_corridor_endpoints_and_negative_cash_value_rate(method):
    result = second_tax(
        dict(
            method=method,
            issue_age=39,
            F=80,
            A=100,
            net_cash_flow=[0] * (58 * 12),
            c=0,
            j=0,
            i=-0.01,
            q_start_age=39,
            q=[0] * 57,
        )
    )
    ages = np.array([39, 40, 45, 50, 55, 60, 65, 70, 75, 82, 90, 91, 95, 96])
    months = (ages - 39) * 12
    if method == "corridor":
        expected = [250, 250, 215, 185, 150, 130, 120, 115, 105, 105, 105, 104, 100, 100]
        np.testing.assert_allclose(result["D"][months], expected)
    else:
        assert result["w"] == 96
        np.testing.assert_allclose(result["f"][months], 0.99 ** (96 - ages))
        np.testing.assert_allclose(result["D"], 100)


def test_empty_account_and_later_funding(method):
    inputs = dict(
        issue_age=50,
        F=100,
        A=0,
        net_cash_flow=[-10, 80, 0],
        c=[0.1, 0.5, 0],
        j=[0.1, 0, 0],
        i=1,
        q_start_age=50,
        q=[1] * (95 - 50),  # Certain death in year one gives P = 1/2.
    )
    result = second_tax(dict(inputs, method=method))
    charge_at_funding, closing_balance = (34, 46) if method == "corridor" else (40, 40)
    np.testing.assert_allclose(result["insurance_charge"], [10, charge_at_funding, 0])
    np.testing.assert_allclose(result["A"], [0, closing_balance, closing_balance])
    np.testing.assert_allclose(result["D"], 100)
    assert not result["TAX_BENEFIT_RAISED"].any()

    ordinary = second_tax(inputs)
    np.testing.assert_allclose(ordinary["f"], 1)
    np.testing.assert_allclose(ordinary["A"], [0, 70, 70])
    np.testing.assert_allclose(ordinary["D"], 100)
