"""Independent calculation of the amounts in section 4."""

from math import exp, fsum, log, sqrt


def scenario_rates(basic, adjusted, stressed):
    # What the adjustment adds at each maturity stays.
    return [s + a - b for b, a, s in zip(basic, adjusted, stressed, strict=True)]


def payments(M, nominal, coupon, per_year):
    interval = 12 // per_year
    C = nominal * coupon / per_year
    return [
        (m, C + nominal if m == M else C) for m in range((M - 1) % interval + 1, M + 1, interval)
    ]


def _discount(paid, i):
    v = 1.0
    t = 0
    for m, amount in paid:
        while t < m:
            t += 1
            v /= 1 + i[t]
        yield m, amount * v


def _fit(paid, market_value):
    """Solve sum(C exp(-z t)) = market value for positive cashflows."""
    flows = [(m / 12, C) for m, C in paid if C]
    # Putting all payments at the first or last date brackets the solution.
    change = log(fsum(C for t, C in flows) / market_value)
    low, high = sorted((change / flows[0][0], change / flows[-1][0]))
    if change < 0:
        # Even the final payment alone must fit inside the price.
        t, C = flows[-1]
        low = max(low, log(C / market_value) / t)
    for _ in range(80):
        z = (low + high) / 2
        if z == low or z == high:
            break
        if fsum(C * exp(-z * t) for t, C in flows) > market_value:
            low = z
        else:
            high = z
    return z


def bond_value(paid, market_value, i, i_scenario):
    z = _fit(_discount(paid, i), market_value)
    return fsum(C * exp(-z * m / 12) for m, C in _discount(paid, i_scenario))


def modified_duration(paid, market_value):
    # Without curve discounting the fitted continuous rate is log(1 + y).
    z = _fit(paid, market_value)
    weighted = fsum(m / 12 * C * exp(-z * m / 12) for m, C in paid)
    return weighted / market_value / exp(z)


# DR 176(3), (4). Each row gives (start, a%, b%) in increasing duration.
_bands = {
    0: [(0, 0, 0.9), (5, 4.5, 0.5), (10, 7, 0.5), (15, 9.5, 0.5), (20, 12, 0.5)],
    1: [(0, 0, 1.1), (5, 5.5, 0.6), (10, 8.5, 0.5), (15, 11, 0.5), (20, 13.5, 0.5)],
    2: [(0, 0, 1.4), (5, 7, 0.7), (10, 10.5, 0.5), (15, 13, 0.5), (20, 15.5, 0.5)],
    3: [(0, 0, 2.5), (5, 12.5, 1.5), (10, 20, 1), (15, 25, 1), (20, 30, 0.5)],
    4: [(0, 0, 4.5), (5, 22.5, 2.5), (10, 35, 1.8), (15, 44, 0.5), (20, 46.6, 0.5)],
    5: [(0, 0, 7.5), (5, 37.5, 4.2), (10, 58.5, 0.5), (15, 61, 0.5), (20, 63.5, 0.5)],
    None: [(0, 0, 3), (5, 15, 1.7), (10, 23.5, 1.2), (20, 35.5, 0.5)],
}


def spread_fall(D, step):
    D = max(D, 1)
    for start, a, b in reversed(_bands[5 if step == 6 else step]):
        if D > start:
            return min((a + b * (D - start)) / 100, 1.0)


def interest(up, down, up_after, down_after):
    if up_after >= down_after:
        return max(up, 0.0), "up"
    return max(down, 0.0), "down"


def equity(E1, E2):
    return sqrt(E1**2 + 1.5 * E1 * E2 + E2**2)


def market(I, E, S, worse, version):  # noqa: E741 - section 4 uses I for interest
    A = B = 0
    if worse == "down":
        A = 0.5
        B = 0.5 if version == "before_2027" else 0.25
    return sqrt(I**2 + E**2 + S**2 + 2 * (A * I * E + B * I * S + 0.75 * E * S))


def reinsurer_lgd(A0, life_without, life_with):
    RM = max(life_without - life_with, 0)
    return max(0.5 * (A0 + 0.5 * RM), 0.0)


def bank_pd(step):
    # DR 199(2), (7), in percent
    if step is None:
        return 0.005
    return (0.002, 0.01, 0.05, 0.24, 1.20, 4.2, 4.2)[step] / 100


def default(exposures):
    total = fsum(LGD for LGD, PD in exposures)
    TLGD = {}
    V_intra = 0
    for LGD, PD in exposures:
        if PD:
            TLGD[PD] = TLGD.get(PD, 0) + LGD
            V_intra += 1.5 * PD * (1 - PD) / (2.5 - PD) * LGD**2

    V_inter = fsum(
        j * (1 - j) * k * (1 - k) / (1.25 * (j + k) - j * k) * TLGD[j] * TLGD[k]
        for j in TLGD
        for k in TLGD
    )
    sigma = sqrt(V_inter + V_intra)
    if sigma <= 0.07 * total:
        return 3 * sigma
    if sigma <= 0.2 * total:
        return 5 * sigma
    return total


def bscr(market, default, life):
    pairs = market * default + market * life + default * life
    return sqrt(market**2 + default**2 + life**2 + 0.5 * pairs)


def operational(BSCR, P, Pu, Q, Qu, G, Gu, X):
    premium = 0.04 * (P - Pu) + max(0, 0.04 * (P - 1.2 * Q - (Pu - 1.2 * Qu)))
    provision = 0.0045 * max(0, G - Gu)
    return min(0.3 * BSCR, max(premium, provision)) + 0.25 * X


def after_bonuses(loss, loss_participating, c, FDB):
    return loss - min(c * max(loss_participating, 0), FDB)


def bonus_relief(BSCR, nBSCR, FDB):
    return max(min(BSCR - nBSCR, FDB), 0.0)


def tax_relief(BSCR, bonus, op, rate, limit):
    return min(rate * (BSCR - bonus + op), limit)


def mcr(T1, T2, T3, T4, CAR, SCR, floor):
    T1, T2, T3, T4 = (max(T, 0) for T in (T1, T2, T3, T4))
    linear = 0.037 * T1 - 0.052 * T2 + 0.007 * T3 + 0.021 * T4 + 0.0007 * CAR
    combined = min(max(linear, 0.25 * SCR), 0.45 * SCR)
    return max(combined, floor)
