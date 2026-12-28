from math import e, log, sqrt

import second_calculation as calc
from pytest import approx


def test_monthly_rates():
    # D(1) = 1/2, D(2) = 1/9, so year two accumulates by 9/2.
    i = calc.monthly_rates([1.0, 2.0], 14)
    assert i == approx([0.0] + [2 ** (1 / 12) - 1] * 12 + [4.5 ** (1 / 12) - 1])
    assert calc.monthly_rates([], 1) == [0.0]


def test_adjusted_rates_from_2027():
    # Year 2 factor = 1.2 * 1.1. L' = L + ln 1.1 / 2.
    # At h=1, f = ln 2 + (L' - ln 2) / (2 ln 2).
    # Choose L to cancel the VA term, giving f = ln 2 + 1/2.
    L = 2 * log(2) - log(1.1) / 2
    rates = calc.adjusted_rates_from_2027([0.0, 0.2, 0.9], 2, 1.0, L, 0.5, log(2), 0.1)
    # exp(f) = 2 sqrt(e)
    assert rates == approx([0.1, 0.32, (1.32**2 * 2 * sqrt(e)) ** (1 / 3) - 1])


def test_zero_va_rebuilds_tail():
    # U = L = 0 gives a flat accumulation factor of 1 after S.
    assert calc.adjusted_rates_from_2027([0.21, 0.8], 1, 0, 0, 1, 0.11, 0) == approx([0.21, 0.1])


def test_best_estimate():
    flows = calc.Flows([0, 20, 4], [0, 2, 1], [0, 3, 2], [0, 8, 12], [0, 2, 4], [0, 6, 4])
    G, A = calc.best_estimate(flows, [0, 1, 3])
    # G(1) = 1 - 4 + 16/4 = 1. G(0) = 2 - 20 + 10/2 - 3/2 + 16/8.
    assert G == approx([-12.5, 1, 0])
    # A(1) = 4/4 - 2. A(0) = 6/2 - 3 + 4/8 - 2/2.
    assert A == approx([-0.5, -1, 0])


def test_duration():
    zero = [0.0] * 14
    H = [0, 99] + [0] * 10 + [0, 4]
    R = [0] * 6 + [10] + [0] * 5 + [8, 0]
    flows = calc.Flows(zero, zero, H, zero, zero, R)
    # v(6) = v(12) = 1/2. Annual factors are 4 and 2. H(1) has zero time.
    # M = 0.5 * 10 / 2 / 4 + (8 - 4) / 2 / 2.
    assert calc.duration(flows, [0, 1] + [0] * 12) == approx(1.625)


def test_default_adjustment():
    # Half of 0.2/0.8 times 16 = 2. Negative losses and missing PD give zero.
    assert calc.default_adjustment(16, 0.2) == approx(2)
    assert calc.default_adjustment(-16, 0.2) == 0
    assert calc.default_adjustment(16, None) == 0


def test_risk_margin():
    capital = [20, 121] + [0] * 14 + [10, 10]
    rates = [1, 0.1] + [0] * 16
    # 20/2 = 10 and 121/1.1^2 = 100. Last two years are undiscounted.
    assert calc.risk_margin(capital, rates, "before_2027") == approx(0.06 * 130)
    # 0.96^16 is about 0.5204 and 0.96^17 about 0.4996.
    expected = 0.0475 * (10 + 96 + 10 * 0.96**16 + 5)
    assert calc.risk_margin(capital, rates, "from_2027") == approx(expected)


def test_restarted():
    # Successive annual discounts are 1/2 and 1/4.
    # 20 - 0.8 * (12 - 2)/2 = 16. 12 - 0.5 * (4 - 8)/4 = 12.5.
    i = [0, 1] + [0] * 11 + [3] + [0] * 11
    assert calc.restarted([20, 12, 4], [0, 2, 8], [0.8, 0.5], i) == approx([16, 12.5, 4])


def test_policy_capital():
    n = [2, 0.5, 1, 1]
    before = [(10, 6)] * 4
    after = [(11, 9), (12, 2), (10, 7), (9, 8)]
    # Gross rises in the first two only. 2*3 - 0.5*4 = 4. All add 1 + 2.
    assert calc.policy_capital(n, before, after, False) == 4
    assert calc.policy_capital(n, before, after, True) == 7
    assert calc.policy_capital([1], [(10, 6)], [(12, 2)], False) == 0


def test_mass_lapse():
    # The third policy ties gross. 0.4 * (2*(10-6) + (10-12)) = 2.4.
    values = [(8, 6), (9, 12), (10, 1)]
    assert calc.mass_lapse([2, 1, 1], values, [10] * 3, 0.4) == approx(2.4)
    assert calc.mass_lapse([1], [(9, 12)], [10], 0.7) == 0


def test_lapse_capital():
    # Largest book total wins, with the first listed risk winning ties.
    assert calc.lapse_capital(3, 2, 1) == (3, "up")
    assert calc.lapse_capital(1, 3, 2) == (3, "down")
    assert calc.lapse_capital(2, 1, 3) == (3, "mass")
    assert calc.lapse_capital(3, 3, 3) == (3, "up")


def test_life_capital():
    names = "mortality longevity disability expenses revision lapse catastrophe"
    amounts = dict(zip(names.split(), range(1, 8), strict=True))
    # Squares sum to 140. In quarters the pairs contribute
    # -2+3+4+7 + 8+10+12 + 24+21 + 40+48+28 + 42 = 245, counted twice.
    assert calc.life_capital(amounts) == approx(sqrt(140 + 2 * 245 / 4))
