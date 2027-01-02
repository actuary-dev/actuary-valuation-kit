"""Independent formulas for the time value of guarantees, from docs/solvency-ii.md."""

from math import erfc, factorial, sqrt

import numpy as np


def covariance(month, other, a, sigma):
    s, t = np.minimum(month, other) / 12, np.maximum(month, other) / 12
    # Integrating the OU process gives kernel sigma*h(s-u), h(x)=(1-exp(-ax))/a.
    # On the shared interval h(t-u)=h(s-u)+exp(-a(s-u))*h(t-s).
    # Integrating the product of these kernels gives the covariance.
    if a == 0:
        return sigma**2 * s**2 * (t / 2 - s / 6)
    x = a * s
    h = -np.expm1(-x)
    variance = (x - h - h**2 / 2) / a**3
    # Evaluate the same closed formula by its Taylor expansion near zero.
    series = sum(
        ((-2) ** n - 2 * (-1) ** n) * x ** (n - 2) / (factorial(n) * (n + 1)) for n in range(2, 12)
    )
    return sigma**2 * (
        np.where(x < 0.05, s**3 * series, variance) - h**2 * np.expm1(-a * (t - s)) / (2 * a**3)
    )


def mean(month, a, sigma):
    # Expected discount factor: E[exp(-S)] = exp(-E[S] + Var(S)/2) = 1.
    return covariance(month, month, a, sigma) / 2


def loading(t, a):
    return -np.expm1(-a * t) / a if a else t


def step(a, sigma):
    h = 1 / 12
    return sigma**2 * loading(h, 2 * a), sigma**2 * loading(h, a) ** 2 / 2


def rate_covariance(months, a, sigma):
    variance, cross = step(a, sigma)
    remaining = np.arange(months - 1, -1, -1) / 12
    return (
        (cross + variance * loading(remaining, a)) / sqrt(variance)
        if variance
        else np.zeros(months)
    )


def simulate(count, months, a, sigma, corr, vol, seed):
    rng = np.random.default_rng(seed)
    root = np.linalg.cholesky(corr)
    variance, cross = step(a, sigma)
    slope = cross / sqrt(variance) if variance else 0
    residual = sqrt(covariance(1, 1, a, sigma) - slope**2)
    x = np.zeros(count // 2)
    s = np.asarray(vol) / sqrt(12)
    drift = np.diff(mean(np.arange(months + 1), a, sigma))
    for mu in drift:
        z = rng.standard_normal((len(x), len(root))) @ root.T
        bridge = residual * rng.standard_normal(len(x))
        integrated = loading(1 / 12, a) * x + slope * z[:, 0] + bridge
        x = np.exp(-a / 12) * x + sqrt(variance) * z[:, 0]
        shares = s * z[:, 1:]
        yield (
            mu + np.stack((integrated, -integrated), axis=1).ravel(),
            np.stack((shares, -shares), axis=1).reshape(count, len(s)) - s**2 / 2,
        )


def guarantee(fund, strike_pv, months, a, sigma, vol, rho):
    # For d=1/12, the OU endpoint innovation has kernel sigma*exp(-au),
    # and its same-step integral has kernel sigma*h(u), h(u)=(1-exp(-au))/a.
    # Their product integrates to sigma^2*h(d)^2/2. Add the endpoint carried
    # through all remaining months, h(remaining)*Var(endpoint), then standardize.
    # The log ratio of discounted strike to discounted fund has variance
    # Var(sum Y)+T*vol^2+2*s*rho*sum Cov(sum Y, innovation). Tilting the
    # Gaussian by either discounted leg gives the two normal tail terms.
    variance = covariance(months, months, a, sigma) + months / 12 * vol**2
    variance += 2 * vol / sqrt(12) * rho * rate_covariance(months, a, sigma).sum()
    spread = sqrt(variance)
    if not spread:
        return max(strike_pv - fund, 0)
    d = np.log(strike_pv / fund) / spread
    tails = erfc(-(d + spread / 2) / sqrt(2)), erfc(-(d - spread / 2) / sqrt(2))
    return (strike_pv * tails[0] - fund * tails[1]) / 2


def pair_means(values):
    return np.asarray(values).reshape((-1, 2, *np.shape(values)[1:])).mean(axis=1)


def standard_error(values):
    pairs = pair_means(values)
    return pairs.std(axis=0, ddof=1) / np.sqrt(len(pairs))


def path_test(log_factors):
    last = (log_factors.shape[1] - 1) // 12 * 12
    maturities = sorted({min(m, last) for m in (12, 120, 360)})
    return {t: np.exp(log_factors[:, : t + 1].sum(axis=1)) for t in maturities}


class Weights:
    def __init__(self, ratios):
        x = pair_means(ratios) - 1
        n, columns = x.shape
        self.w = np.full(n, 1 / n)
        self.z = np.ones((n, 1))
        # Center and scale the controls. The minimum-norm correction to 1/n
        # lies in their span, with coefficients fixed by the moment constraints.
        centered = x - x.mean(axis=0)
        scale = np.linalg.norm(centered, axis=0)
        present = scale > 0
        z = centered[:, present] / scale[present]
        # The symmetric normal equations also handle redundant maturities.
        if n > columns + 1:
            inverse = np.linalg.pinv(z.T @ z, hermitian=True)
            w = self.w - z @ inverse @ (x.mean(axis=0)[present] / scale[present])
            if np.all(w > 0) and np.allclose(w @ x, 0, atol=1e-13, rtol=0):
                self.w = w
                self.z = np.column_stack((self.z, z))
        self.fitted = self.z.shape[1] > 1

    def mean(self, values):
        return np.tensordot(self.w, pair_means(values), axes=1)

    def error(self, values):
        z, y = self.z, pair_means(values)
        coefficients = np.linalg.pinv(z.T @ z, hermitian=True) @ (z.T @ y)
        residual = np.linalg.norm(y - z @ coefficients)
        return residual * np.linalg.norm(self.w) / sqrt(len(y) - np.linalg.matrix_rank(z))


def losses(base, stressed, paid, mean, every_policy):
    raw = {}
    for key, value in stressed.items():
        change = value - base
        chosen = (mean(change)[:, 0] > 0) | (key in every_policy)
        raw[key] = change[:, chosen, 1].sum(axis=1)
    chosen = paid > mean(base)[:, 0]
    return raw | {"mass": 0.4 * (paid[chosen] - base[:, chosen, 1]).sum(axis=1)}


def surrender(grid, month, linked):
    if linked:
        lives = grid["eligible_reserve_lives"][:, month]
        charge = np.where(lives > 0, grid["sv_non_unit_pp"][:, month], 0)
        return grid["unit_reserve"][:, month] + lives * charge
    return grid["surrender_value_pp"][:, month] * grid["lives_end"][:, month]


def guarantee_driver(time, account, rates):
    def exposure(month):
        discount = np.cumprod(1 + rates[month + 1 :])
        return (account[:, month + 1 :] / discount).sum(axis=1)

    initial = exposure(0)
    share = np.divide(np.maximum(time, 0), initial, out=np.zeros_like(initial), where=initial > 0)
    return np.array([share @ exposure(t) for t in range(0, len(rates), 12)])


def runoff_ratio(driver, year):
    return 1 if year == 0 else driver[year] / driver[0] if driver[0] else 0


def add(rows):
    keys = dict.fromkeys(key for row in rows for key in row)
    return {key: sum(row.get(key, 0) for row in rows) for key in keys}


def margin_row(life, gross, p, q, expenses, rate, year, old):
    operational = min(0.3 * life, max(0.04 * (p + max(p - 1.2 * q, 0)), 0.0045 * gross))
    capital = life + operational + 0.25 * expenses
    time = 1 if old else max(0.96**year, 0.5)
    discount = (1 + rate) ** (-year - 1)
    return capital, time, discount, (0.06 if old else 0.0475) * time * discount * capital


def provisions(gross, net, basic_net, margin, time, error, count):
    return dict(
        gross_best_estimate=gross, net_best_estimate=net,
        recoverables_before_default=0, default_adjustment=0, reinsurance_recoverables=0,
        effect_of_volatility_adjustment=net - basic_net,
        risk_margin=margin,
        technical_provisions=gross + margin, net_technical_provisions=net + margin,
        time_value_of_guarantees=time, paths=count, standard_error_of_time_value=error,
    )  # fmt: skip
