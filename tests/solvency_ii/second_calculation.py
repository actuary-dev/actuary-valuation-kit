"""Independent calculation from docs/solvency-ii.md."""

from dataclasses import dataclass
from math import expm1, fsum, log1p, sqrt


def monthly_rates(rates, months):
    i = [0.0] * months
    previous = 1.0
    for k in range(1, (months + 10) // 12 + 1):
        D = (1 + rates[k - 1]) ** (-k)
        forward_factor = previous / D
        for t in range(12 * (k - 1) + 1, min(12 * k + 1, months)):
            i[t] = forward_factor ** (1 / 12) - 1
        previous = D
    return i


def adjusted_rates_from_2027(rates, S, U, L, w, a, VA):
    adjusted = [(1 + r) * (1 + VA) - 1 for r in rates[:S]]
    L_prime = L + w * log1p(VA)
    for h in range(1, len(rates) - S + 1):
        f = log1p(U) + (L_prime - log1p(U)) * (-expm1(-a * h)) / (a * h)
        adjusted.append(expm1((S * log1p(adjusted[S - 1]) + h * f) / (S + h)))
    return adjusted


@dataclass
class Flows:
    premiums: list[float]
    expenses: list[float]
    ceded: list[float]
    benefits: list[float]
    claim_expenses: list[float]
    recoveries: list[float]


def best_estimate(flows, i):
    """Roll the remaining end-of-month value back before adding start payments."""
    P, E, H = flows.premiums, flows.expenses, flows.ceded
    B, K, R = flows.benefits, flows.claim_expenses, flows.recoveries
    G = [0.0] * len(i)
    A = [0.0] * len(i)
    for t in range(len(i) - 1, 0, -1):
        G[t - 1] = fsum((E[t], -P[t], fsum((B[t], K[t], G[t])) / (1 + i[t])))
        A[t - 1] = fsum((-H[t], fsum((R[t], A[t])) / (1 + i[t])))
    return G, A


def _discounts(i):
    v = [1.0]
    for rate in i[1:]:
        v.append(v[-1] / (1 + rate))
    return v


def duration(flows, i):
    """Return M in amount-years, before the default adjustment."""
    v = _discounts(i)
    H, R = flows.ceded, flows.recoveries

    def weight(t):
        if t == 0:
            return 0.0
        one_plus_z = v[t] ** (-12 / t)
        return (t / 12) * v[t] / one_plus_z

    return fsum(R[t] * weight(t) - H[t] * weight(t - 1) for t in range(1, len(i)))


def default_adjustment(M, PD):
    if PD is None:
        return 0.0
    return max(0.5 * PD / (1 - PD) * M, 0.0)


def risk_margin(capital, rates, version):
    """Use the basic annual curve and capital for the whole run."""
    c = {"before_2027": 0.06, "from_2027": 0.0475}[version]

    def g(y):
        return 1.0 if version == "before_2027" else max(0.96**y, 0.5)

    return c * fsum(g(y) * SCR / (1 + rates[y]) ** (y + 1) for y, SCR in enumerate(capital))


def restarted(W, Z, q, i):
    v = _discounts(i)
    value = W.copy()
    for y in range(len(W) - 1):
        discount = v[12 * y + 12] / v[12 * y]
        value[y] -= q[y] * discount * (W[y + 1] - Z[y + 1])
    return value


def policy_capital(n, before, after, every_policy):
    loss = fsum(
        count * (N_after - N)
        for count, (G, N), (G_after, N_after) in zip(n, before, after, strict=True)
        if every_policy or G_after > G
    )
    return max(loss, 0.0)


def mass_lapse(n, values, surrender, share):
    loss = fsum(
        count * share * (payment - N)
        for count, (G, N), payment in zip(n, values, surrender, strict=True)
        if payment > G
    )
    return max(loss, 0.0)


def lapse_capital(up, down, mass):
    return max((up, "up"), (down, "down"), (mass, "mass"), key=lambda pair: pair[0])


def life_capital(amounts):
    pairs = [
        ("mortality", "longevity", -0.25),
        ("mortality", "disability", 0.25),
        ("mortality", "expenses", 0.25),
        ("mortality", "catastrophe", 0.25),
        ("longevity", "expenses", 0.25),
        ("longevity", "revision", 0.25),
        ("longevity", "lapse", 0.25),
        ("disability", "expenses", 0.5),
        ("disability", "catastrophe", 0.25),
        ("expenses", "revision", 0.5),
        ("expenses", "lapse", 0.5),
        ("expenses", "catastrophe", 0.25),
        ("lapse", "catastrophe", 0.25),
    ]
    diagonal = fsum(x * x for x in amounts.values())
    cross = fsum(corr * amounts[i] * amounts[j] for i, j, corr in pairs)
    return sqrt(diagonal + 2 * cross)
