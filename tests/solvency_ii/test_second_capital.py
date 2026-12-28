"""Small invented examples for section 4."""

from math import isclose, sqrt

import second_capital as cap


def test_scenario_rates():
    # The adjustment adds 1 percentage point at both maturities.
    rates = cap.scenario_rates([0.01, 0.03], [0.02, 0.04], [-0.01, 0.05])
    assert isclose(rates[0], 0.0, abs_tol=1e-15)
    assert isclose(rates[1], 0.06)


def test_payments():
    # 100 x 8% / 4 = 2 every three months backwards from month 8.
    assert cap.payments(8, 100, 0.08, 4) == [(2, 2), (5, 2), (8, 102)]
    # 100 x 6% / 2 = 3. Month zero is excluded.
    assert cap.payments(12, 100, 0.06, 2) == [(6, 3), (12, 103)]


def test_bond_value():
    paid = [(12, 21), (24, 121)]
    # Annual basic factor 1.1. With exp(z) = 1.1 the price is (21+100)/1.21.
    i = [0] + ([0] * 11 + [0.1]) * 2
    # Scenario factors 1 and 1.2. Keep the spread factor in both years.
    scenario = [0] * 24 + [0.2]
    expected = 21 / 1.1 + 121 / (1.21 * 1.2)
    assert isclose(cap.bond_value(paid, 100, i, scenario), expected)
    # Negative spread, exp(z) = 1/1.1, so 100 becomes 110 on a flat zero curve.
    assert isclose(cap.bond_value([(12, 100)], 100, i, [0] * 13), 110)


def test_modified_duration():
    # At y = 10%, 10/1.1 + 110/1.21 = 100.
    D = cap.modified_duration([(12, 10), (24, 110)], 100)
    assert isclose(D, (10 / 1.1 + 220 / 1.21) / 110)
    # Six months at par with no coupon gives half a year.
    assert isclose(cap.modified_duration([(6, 100)], 100), 0.5)


def test_spread_fall():
    assert isclose(cap.spread_fall(0.5, 0), 0.009)  # 1 x 0.9%
    assert isclose(cap.spread_fall(7, 1), 0.067)  # 5.5 + 2 x 0.6
    assert isclose(cap.spread_fall(13, 2), 0.12)  # 10.5 + 3 x 0.5
    assert isclose(cap.spread_fall(17, 3), 0.27)  # 25 + 2 x 1
    assert isclose(cap.spread_fall(20, 4), 0.465)  # 44 + 5 x 0.5
    assert isclose(cap.spread_fall(21, 4), 0.471)  # 46.6 + 0.5
    for step in (5, 6):
        assert isclose(cap.spread_fall(8, step), 0.501)  # 37.5 + 3 x 4.2
        assert cap.spread_fall(100, step) == 1  # 63.5 + 80 x 0.5 > 100
    assert isclose(cap.spread_fall(5, None), 0.15)  # 5 x 3
    assert isclose(cap.spread_fall(9, None), 0.218)  # 15 + 4 x 1.7
    assert isclose(cap.spread_fall(18, None), 0.331)  # 23.5 + 8 x 1.2
    assert isclose(cap.spread_fall(22, None), 0.365)  # 35.5 + 2 x 0.5


def test_interest():
    # 7 > 6 selects down, whose original loss was 8.
    assert cap.interest(10, 8, 6, 7) == (8, "down")
    assert cap.interest(8, 10, 7, 6) == (8, "up")
    assert cap.interest(8, 10, 6, 6) == (8, "up")  # tie
    assert cap.interest(-2, -1, -2, -1) == (0, "down")  # max(-1, 0)


def test_equity():
    assert isclose(cap.equity(3, 4), sqrt(9 + 18 + 16))


def test_market():
    # Squares 4+9+16, ES adds 18. Down adds IE = 6 and IS = 8 or 4.
    for version in ("before_2027", "from_2027"):
        assert isclose(cap.market(2, 3, 4, "up", version), sqrt(47))
    assert isclose(cap.market(2, 3, 4, "down", "before_2027"), sqrt(61))
    assert isclose(cap.market(2, 3, 4, "down", "from_2027"), sqrt(57))


def test_reinsurer_lgd():
    assert cap.reinsurer_lgd(10, 28, 20) == 7  # (10 + 8/2)/2
    assert cap.reinsurer_lgd(10, 20, 28) == 5  # (10 + 0)/2
    assert cap.reinsurer_lgd(-6, 28, 20) == 0  # (-6 + 4)/2 < 0


def test_bank_pd():
    for step, percent in enumerate([0.002, 0.01, 0.05, 0.24, 1.2, 4.2, 4.2]):
        assert isclose(cap.bank_pd(step), percent / 100)
    assert isclose(cap.bank_pd(None), 0.5 / 100)


def test_default():
    # PD 1/2 gives inter coefficient 1/16, intra 3/16.
    # Variance = (2+4)^2/16 + 3(4+16)/16 = 6.
    names = [(2, 0.5), (4, 0.5)]
    assert cap.default(names) == 6  # sqrt(6) > 20% of 6
    assert isclose(cap.default(names + [(14, 0)]), 5 * sqrt(6))  # 1.4 < sigma < 4
    assert isclose(cap.default(names + [(34, 0)]), 3 * sqrt(6))  # sigma < 2.8
    assert cap.default([]) == cap.default([(10, 0)]) == 0


def test_default_two_probabilities():
    # Single name variance p(1-p) LGD^2. Cross coefficient (3/64)/(13/16).
    variance = 4 / 4 + 3 * 16 / 16 + 2 * (3 / 52) * 2 * 4
    assert isclose(cap.default([(2, 0.5), (4, 0.25), (94, 0)]), 3 * sqrt(variance))


def test_bscr():
    assert isclose(cap.bscr(2, 3, 4), sqrt(29 + (6 + 8 + 12) / 2))


def test_operational():
    # Non-unit premiums 100 and 50 give 4 + 0.04(100-60), plus 8/4.
    assert isclose(cap.operational(100, 120, 20, 80, 30, 0, 0, 8), 7.6)
    # Provision 2000 x 0.0045 = 9 beats premium 4, capped at 6 in second run.
    assert cap.operational(100, 120, 20, 120, 20, 3000, 1000, 8) == 11
    assert cap.operational(20, 120, 20, 120, 20, 3000, 1000, 8) == 8


def test_after_bonuses():
    assert cap.after_bonuses(10, 8, 0.5, 5) == 6  # 10 - 4
    assert cap.after_bonuses(2, 8, 0.5, 3) == -1  # 2 - min(4, 3)
    assert cap.after_bonuses(10, -8, 0.5, 5) == 10  # 10 - 0


def test_bonus_relief():
    assert cap.bonus_relief(10, 6, 5) == 4  # 10 - 6
    assert cap.bonus_relief(10, 4, 5) == 5  # min(6, 5)
    assert cap.bonus_relief(10, 11, 5) == 0  # max(-1, 0)


def test_tax_relief():
    # (100 - 20 + 10) / 4 = 22.5 before the limit.
    assert cap.tax_relief(100, 20, 10, 0.25, 30) == 22.5
    assert cap.tax_relief(100, 20, 10, 0.25, 15) == 15


def test_mcr():
    # 37 - 5.2 + 0.7 + 2.1 + 0.7 = 35.3 inside [25, 45].
    assert isclose(cap.mcr(1000, 100, 100, 100, 1000, 100, 0), 35.3)
    assert cap.mcr(1000, -100, -100, -100, 0, 100, 0) == 37  # 37 + 0
    assert cap.mcr(-100, 0, 0, 2000, 0, 100, 0) == 42  # 0 + 42
    assert cap.mcr(0, 100, 0, 0, 0, 100, 0) == 25  # max(-5.2, 25)
    assert cap.mcr(2000, 0, 0, 0, 0, 100, 0) == 45  # min(74, 45)
    assert cap.mcr(0, 0, 0, 0, 0, 100, 50) == 50  # max(25, 50)
