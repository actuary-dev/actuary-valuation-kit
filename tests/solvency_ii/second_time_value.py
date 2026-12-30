"""Independent formulas for the time value of guarantees, from docs/solvency-ii.md."""

from math import erfc, factorial, sqrt

import numpy as np


def covariance(month, other, a, sigma):
    s, t = np.minimum(month, other) / 12, np.maximum(month, other) / 12
    # The integrated OU process has kernel sigma*h(s-u), h(x)=(1-exp(-a*x))/a.
    # On the shared interval h(t-u)=h(s-u)+exp(-a*(s-u))*h(t-s).
    # Integrate the product over [0, s]: the first term gives Var(S_s),
    # and the second uses integral h(v)*exp(-a*v) dv = h(s)^2/2.
    if a == 0:
        # With h(v)=v the integral is that of (s-u)*(t-u) over [0, s].
        return sigma**2 * s**2 * (t / 2 - s / 6)
    x = a * s
    h = -np.expm1(-x)
    variance = (x - h - h**2 / 2) / a**3
    # Expand that same variance near zero to avoid cancellation.
    series = sum(
        ((-2) ** n - 2 * (-1) ** n) * x ** (n - 2) / (factorial(n) * (n + 1)) for n in range(2, 12)
    )
    increment = h**2 * np.expm1(-a * (t - s)) / (2 * a**3)
    return sigma**2 * (np.where(x < 0.05, s**3 * series, variance) - increment)


def mean(month, a, sigma):
    # Expected discount factor: E[exp(-S)] = exp(-E[S] + Var(S)/2) = 1.
    return covariance(month, month, a, sigma) / 2


def loading(t, a):
    return -np.expm1(-a * t) / a if a else t


def step(a, sigma):
    h = 1 / 12
    return sigma**2 * loading(h, 2 * a), sigma**2 * loading(h, a) ** 2 / 2


def rate_covariance(months, a, sigma):
    # The endpoint and same-step integral have kernels sigma*exp(-a*u) and sigma*h(u).
    # Their product integrates to sigma^2*h(1/12)^2/2. Add the endpoint carried
    # through the remaining months, then divide by the endpoint standard deviation.
    variance, cross = step(a, sigma)
    remaining = np.arange(months - 1, -1, -1) / 12
    return (
        (cross + variance * loading(remaining, a)) / sqrt(variance) if variance else remaining * 0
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
        pair = np.stack((integrated, -integrated), axis=1).ravel()
        assets = np.stack((shares, -shares), axis=1).reshape(count, len(s))
        yield mu + pair, assets - s**2 / 2


def guarantee(fund, strike_pv, months, a, sigma, vol, rho):
    # Exercise when the log of discounted strike / discounted fund is positive.
    # This log ratio subtracts both the integrated rate shock and the log asset shock,
    # so its variance includes twice their covariance.
    # Each discounted leg is lognormal with mean equal to its opening value. Weighting
    # the Gaussian by that leg shifts the log ratio by its covariance with the leg's
    # log. The shifted means are log(strike_pv/fund) ± variance/2, yielding the two tails.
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
        # The correction to equal weights has zero sum. After centering the controls,
        # the smallest correction lies in their span, so write w = 1/n + z*b.
        # Setting the weighted deviations from one to zero gives
        # (z.T @ z)*b = -mean(x)/scale. Scaling conditions the system and the
        # pseudoinverse drops dependent constraints, such as repeated maturities.
        centered = x - x.mean(axis=0)
        scale = np.linalg.norm(centered, axis=0)
        present = scale > 0
        z = centered[:, present] / scale[present]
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
        # Regress the pair means on the intercept and the controls. The residual
        # variance uses n minus rank degrees of freedom, and the variance of the
        # weighted mean multiplies that estimate by the sum of the squared weights.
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
    discount = np.cumprod(1 / (1 + rates))
    future = np.cumsum((account[:, 1:] * discount[1:])[:, ::-1], axis=1)[:, ::-1]
    exposures = np.pad(future, ((0, 0), (0, 1)))[:, ::12] / discount[::12]
    return per_life(np.maximum(time, 0), exposures[:, 0]) @ exposures


def add(rows):
    keys = dict.fromkeys(key for row in rows for key in row)
    return {key: sum(row.get(key, 0) for row in rows) for key in keys}


def per_life(amount, lives):
    return np.divide(amount, lives, out=np.zeros_like(amount), where=lives > 0)


def declare(base, held, experience, sensitivity, cut, rise, step, floor, cap):
    change = np.clip(base + sensitivity * experience - held, -cut, rise)
    return np.clip(held + step * np.floor(change / step + 0.5), floor, cap)


def participating(p, g, scales, curve, rates, shares, params):
    """Roll forward path cashflows using the product page's monthly conventions."""
    t = np.arange(len(curve))
    month, term = p("Duration_in_Months")[:, None] + t, p("Policy_Term_Months")[:, None]
    year, completed = (month + 11) // 12, month // 12
    first, last = (
        p("R_gsv_prescribed_years").astype(int)[:, None],
        term // 12 - p("R_gsv_final_years")[:, None],
    )
    terminal, paid_terminal, prescribed = scales(completed, np.minimum(year, first))
    grade = np.clip((year - first) / np.maximum(last - first, 1), 0, 1)
    premium_scale = prescribed + grade * (p("R_gsv_final_rate")[:, None] - prescribed)
    premium_scale = np.where(year <= 1, 0, premium_scale)
    first = p("V_bonus_sv_first_year")[:, None]
    low, high = p("V_bonus_sv_start_rate")[:, None], p("V_bonus_sv_maturity_rate")[:, None]
    grade = np.clip((completed - first) / np.maximum(term // 12 - first, 1), 0, 1)
    bonus_scale = (completed >= first) * (low + (high - low) * grade)
    gap, instalment = p("Instalment_Gap")[:, None], p("Instalment_Premium")[:, None]
    due = (month > 0) & (month <= p("Premium_Term_Months")[:, None])
    due &= ((month - 1) % gap == 0) & (t > 0)
    due &= p("Is_Paid_Up")[:, None] == 0
    premiums = p("Premiums_Paid_To_Date")[:, None] + instalment * due.cumsum(axis=1)
    active, paid = g["active_end"], g["paid_up_end"]
    lives = active + paid
    da, dp, ma, mp = (g[k] for k in (
        "deaths_active", "deaths_paid_up", "maturities_active", "maturities_paid_up"))  # fmt: skip
    surrender, ps = g["surrenders_active"], g["surrenders_paid_up"]
    entrants = np.maximum(paid + dp + mp + ps - np.pad(paid[:, :-1], ((0, 0), (1, 0))), 0)
    deaths, surrenders = da + dp, surrender + ps
    # Transfers to paid-up stay in the total. The remaining exits are lapses without value.
    lapses = lives[:, :-1] - (lives + deaths + surrenders + ma + mp)[:, 1:]
    start = g["acquisition_cost"] + g["expense_outgo"] - g["premium_income"]
    claims = g["claim_expense_outgo"]
    mix = 1 + p("F_equity_weight")[:, None] * (shares[:, None, :] - 1)
    tax = params["tax_rate"]
    growth = 1 + ((1 + rates[:, None, :]) * mix - 1) * (1 - tax)
    unit, comparator = (month >= term).astype(float), (month >= term).astype(float)
    comparator_growth = (1 + params["ssv_comparator_rate"]) ** (1 / 12)
    # Value one unit of vested bonus on the curve and the separate death-or-maturity
    # comparator at its fixed rate. Neither backward recursion uses a path return.
    for j in range(len(t) - 2, -1, -1):
        k = j + 1
        exits = deaths[:, k] + ma[:, k] + mp[:, k] + surrenders[:, k] * bonus_scale[:, k]
        next_unit = per_life(exits + lives[:, k] * unit[:, k], lives[:, j]) / (1 + curve[k])
        unit[:, j] = np.where(month[:, j] >= term[:, 0], 1, next_unit)
        q = g["q_monthly_be"][:, k]
        next_value = (q + (1 - q) * comparator[:, k]) / comparator_growth
        comparator[:, j] = np.where(month[:, j] < term[:, 0], next_value, comparator[:, j])
    asset, reference, held, vest, account, sv, benefits, fdb = (
        np.zeros_like(growth) for _ in range(8)
    )
    sa, base = p("Sum_Assured"), p("B_rate_mc")
    be = np.where(p("B_bonus_mode") == 1, p("B_rate_be_derived"), p("B_rate_be"))
    asset[..., 0] = reference[..., 0] = p("Opening_Asset_Share")
    held[..., 0], vest[..., 0] = base, p("Vested_Bonus")
    reduced = paid[:, 0] * p("Paid_Up_Sum_Assured")
    frozen = paid[:, 0] * vest[..., 0]
    rule = [p("B_rule_" + k) for k in (
        "sensitivity", "max_cut", "max_rise", "rate_step", "rate_floor", "rate_cap")]  # fmt: skip
    fraction = np.minimum(np.ceil(month / gap) / p("Instalments_Payable")[:, None], 1)
    total_premiums = p("Instalments_Payable") * instalment[:, 0]
    death_floor = p("R_death_premium_floor")
    originally_active = p("Is_Paid_Up") == 0
    anniversaries = (month > 0) & (month % 12 == 0) & (month <= term) & (t > 0)
    anniversaries &= originally_active[:, None]
    declarations = anniversaries.cumsum(axis=1)
    opening_guarantee = sa + p("Vested_Bonus")
    # Surrender and paid-up entry use static BE plus the path's departure from static MC.
    static_difference = opening_guarantee[:, None] * (
        (1 + be[:, None]) ** declarations - (1 + base[:, None]) ** declarations
    )
    for j in t:
        prev = max(0, j - 1)
        before, rate, opening_bonus = asset[..., prev], held[..., prev], vest[..., prev]
        bonus = opening_bonus
        claim = before - per_life(start[:, j], lives[:, prev])
        if j:
            anniversary = anniversaries[:, j]
            experience = (before - reference[..., prev]) / (sa + bonus)
            revised = declare(base, rate, experience, *rule)
            held[..., j] = rate = np.where(anniversary & (p("B_dynamic_bonus") > 0), revised, rate)
            increment = anniversary * rate * (sa + bonus)
            vest[..., j] = bonus = bonus + increment
        reduced_sa = sa * fraction[:, j]
        surrender_bonus = bonus + static_difference[:, j]
        comparator_sv = (reduced_sa + surrender_bonus) * comparator[:, j]
        basis = p("V_ssv_basis")
        special = np.maximum((basis != 1) * claim, (basis != 0) * comparator_sv)
        active_sv = np.maximum(
            premiums[:, j] * premium_scale[:, j] + surrender_bonus * bonus_scale[:, j], special
        )
        opening = paid[:, prev]
        paid_sa, paid_bonus = per_life(reduced, opening), per_life(frozen, opening)
        paid_premiums = paid_sa * total_premiums / sa
        paid_gsv = paid_premiums * premium_scale[:, j] + paid_bonus * bonus_scale[:, j]
        paid_sv = np.maximum(claim * paid_sa / sa, paid_gsv)
        paid_claim_bonus = paid_bonus * (1 + paid_terminal[:, j])
        paid_death = np.maximum(paid_sa, death_floor * paid_premiums) + paid_claim_bonus
        if j:
            interim = rate * (sa + opening_bonus) * ((month[:, j] - 1) % 12)
            # An already paid-up policy earns no interim bonus, even for the active
            # death benefit used to charge its asset share.
            interim *= originally_active * p("V_interim_bonus_on") / 12
            death_bonus = opening_bonus * (1 + terminal[:, j]) + interim
            maturity_bonus = bonus * (1 + terminal[:, j])
            death_sa = np.maximum.reduce((sa, p("Death_Benefit_Multiple")*p("Annualised_Premium"),
                                          death_floor * premiums[:, j]))  # fmt: skip
            death_benefit = death_sa + death_bonus
            paid_ends = dp[:, j] + mp[:, j]
            benefits[..., j] = (
                da[:, j] * death_benefit
                + surrender[:, j] * active_sv
                + ma[:, j] * (sa + maturity_bonus)
                + dp[:, j] * paid_death
                + mp[:, j] * (paid_sa + paid_claim_bonus)
                + ps[:, j] * paid_sv
            )
            fdb[..., j] = (da[:, j]*death_bonus + ma[:, j]*maturity_bonus +
                           paid_ends*paid_bonus*paid_terminal[:, j])  # fmt: skip
            stay = np.maximum(opening - paid_ends - ps[:, j], 0)
            reduced = stay * paid_sa + entrants[:, j] * reduced_sa
            frozen = stay * paid_bonus + entrants[:, j] * surrender_bonus
            capital = p("R_control_level") * (
                p("R_solvency_factor_reserve") * np.maximum(claim, 0)
                + p("R_solvency_factor_sum_at_risk") * np.maximum(sa + bonus - claim, 0)
            )
            transfer = increment * unit[:, j] * active[:, prev] * p("R_shareholder_fraction")
            cost = (deaths[:, j] * (death_benefit - claim)
                    + surrenders[:, j] * (active_sv - claim) - lapses[:, prev] * claim
                    + claims[:, j] + transfer)  # fmt: skip
            cost += capital * params["hurdle_rate"] / 12 * lives[:, prev]
            # Cash movements are common to both balances. Only their earnings differ.
            movement = claim - before - per_life(cost, lives[:, j])
            surviving = lives[:, j] > 0
            asset[..., j] = np.where(surviving, (before + movement) * growth[..., j], 0)
            expected = (reference[..., prev] + movement) * (1 + curve[j] * (1 - tax))
            reference[..., j] = np.where(surviving, expected, 0)
        # The paid-up exposure is the payable death benefit on the opening averages.
        account[..., j] = active[:, j] * (sa + bonus) + paid[:, j] * paid_death
        sv[..., j] = active[:, j] * active_sv + paid[:, j] * paid_sv
    discount = np.cumprod(1 / (1 + rates), axis=-1)[:, None, :]
    flows = (benefits[..., 1:] + claims[:, 1:]) * discount[..., 1:] + start[:, 1:] * discount[
        ..., :-1
    ]
    value = np.pad(flows[..., ::-1].cumsum(axis=-1)[..., ::-1], ((0, 0), (0, 0), (0, 1))) / discount
    return dict(value=value, fdb=fdb, discount=discount, vest=vest, account=account, sv=sv,
                held=held, asset=asset, reference=reference, benefits=benefits)  # fmt: skip


def future_bonuses(result, grid, month):
    future, discount = slice(month + 1, None), result["discount"]
    exits = grid["deaths_active"] + grid["maturities_active"]
    undeclared = result["fdb"][..., future] - result["vest"][..., month, None] * exits[:, future]
    return (undeclared * discount[..., future] / discount[..., month, None]).sum(axis=(-1, -2))
