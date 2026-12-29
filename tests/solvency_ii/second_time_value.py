"""Independent formulas for the time value of guarantees, from docs/solvency-ii.md."""

from math import factorial

import numpy as np


def covariance(month, other, a, sigma):
    """Covariance of cumulative Y, with time in years and the random short rate initially zero."""
    s, t = np.minimum(month, other) / 12, np.maximum(month, other) / 12
    # Integrating dX = -a X dt + sigma dW gives I(s) = sigma ∫ h(s-u) dW(u),
    # with h(x) = (1-exp(-ax))/a. In the shared integral h(t-u) = h(s-u)
    # + exp(-a(s-u)) h(t-s). Integrate the two products by Itô isometry.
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


def paired_y(count, months, a, sigma, seed):
    # Sample cumulative Y jointly, mirror around its mean, then take monthly differences.
    t = np.arange(1, months)
    root = sigma * np.linalg.cholesky(covariance(t[:, None], t, a, 1))
    noise = np.random.default_rng(seed).standard_normal((count // 2, len(t))) @ root.T
    sums = mean(t, a, sigma) + np.stack((noise, -noise), axis=1).reshape(count, -1)
    return np.pad(np.diff(sums, prepend=0, axis=1), ((0, 0), (1, 0)))


def path_rates(rates, y):
    """Monthly rate of a path."""
    return np.expm1(np.log1p(rates) + y)


def pair_means(values):
    return np.asarray(values).reshape((-1, 2, *np.shape(values)[1:])).mean(axis=1)


def standard_error(values):
    """Standard error over independent pairs, with sample standard deviation."""
    pairs = pair_means(values)
    return pairs.std(axis=0, ddof=1) / np.sqrt(len(pairs))


def path_test(log_discounts, last):
    """Path test at each distinct maturity, shortened to the last whole year."""
    return {
        t: (ratio.mean(), standard_error(ratio))
        for t in sorted({min(m, last) for m in (12, 120, 360)})
        for ratio in [np.exp(log_discounts[:, t])]
    }


def best_estimate(values, central):
    """Best estimate, time value and its standard error."""
    estimate = values.mean(axis=0)
    return estimate, estimate - central, standard_error(values)


def policy_loss(before, after, all_policies=False):
    """Choose by the rise in mean gross value, and measure the net loss."""
    change = after - before
    chosen = (change.mean(axis=0)[..., 0] > 0) | all_policies
    return change[:, chosen, 1].sum(axis=1)


def mass_lapse(values, surrender, share):
    """Surrender and values both include the expected number in force."""
    chosen = surrender > values.mean(axis=0)[:, 0]
    return share * (surrender[chosen] - values[:, chosen, 1]).sum(axis=1)


def driver(account, rates, month):
    """Value at month end of the in-force account balances at later month ends."""
    return (account[:, month + 1 :] / np.cumprod(1 + rates[month + 1 :])).sum()


def later_value(central, stochastic_today, central_today, exposure, initial):
    """Later-year loss or best estimate with the time value run off by the driver."""
    return central + (stochastic_today - central_today) * (exposure / initial if initial else 0)


def margin_row(life, gross, p, q, rate, year, old):
    """Risk-margin capital, time factor, basic discount factor and cost, without reinsurance."""
    operational = min(0.3 * life, max(0.04 * (p + max(p - 1.2 * q, 0)), 0.0045 * gross))
    capital = life + operational
    time = 1 if old else max(0.96**year, 0.5)
    discount = (1 + rate) ** (-year - 1)
    return capital, time, discount, (0.06 if old else 0.0475) * time * discount * capital


def provisions(gross, net, basic_net, margin, time, error, count):
    """Technical provisions of the invented book, which has no recoverables."""
    return dict(
        gross_best_estimate=gross,
        recoverables_before_default=0,
        default_adjustment=0,
        reinsurance_recoverables=0,
        net_best_estimate=net,
        effect_of_volatility_adjustment=net - basic_net,
        risk_margin=margin,
        technical_provisions=gross + margin,
        net_technical_provisions=net + margin,
        time_value_of_guarantees=time,
        paths=count,
        standard_error_of_time_value=error,
    )
