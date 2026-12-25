"""Independent scalar participating endowment model.

Call project(policy, basis, options). Result.monthly holds named lists indexed
by projection month, including zero. Its keys are bonus, decrements, asset_share,
paid_up, bonus_cost, surrender, cashflows_reserving, reserve, cashflows_be,
cashflows_mc, par_fund, solvency, mcev and ifrs17. Parallel bases use reserving_,
be_ and mc_ column prefixes. Headline results are in book, bonus, scenarios,
risk_capital, mcev, ifrs17 and summary. Cashflow outgo is positive.

The default horizon is the remaining term. observation_months can extend the
grid for checking dormant rows. Rate inputs are fractions. Both optional paths
include month zero. Stored stress liabilities and TVOG can be passed in explicitly
when reproducing a snapshot that holds those outputs fixed between runs.
"""

from __future__ import annotations

import pickle
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from math import floor, hypot, sqrt

BASES = ("reserving", "be", "mc")
Scalar = float | int | str | bool | None
Row = dict[str, Scalar]


@dataclass(frozen=True)
class Policy:
    reference: int
    entry_age: int
    term_years: int
    payment_years: int
    premium_mode: int  # Instalments per year
    annual_premium: float
    sum_assured: float
    duration: int  # Months at the valuation date
    premiums_paid: float
    opening_bonus: float
    opening_asset_share: float
    status: str = "active"
    female: bool = False
    smoker: bool = False
    mortality_rating: float = 1.0
    flat_extra: float = 0.0  # Per mille
    flat_extra_years: int = 0
    count: int = 1
    purpose: str = ""
    underwriting_class: str = ""
    instalments_paid: int | None = None
    asset_share_scale: float = 1.0
    opening_paid_up_fraction: float | None = None


@dataclass(frozen=True)
class Basis:
    """Assumptions and contract scales. Defaults are illustrative."""

    mortality: Sequence[float]  # Age 1 onwards
    terminal_rates: Sequence[float]  # Completed year 0 onwards
    paid_up_terminal_rates: Sequence[float]
    spot_curve: Sequence[tuple[float, float]]  # Years, annual effective rates
    mortality_scale: float = 0.9
    female_setback: int = 2
    smoker_loading: float = 1.25
    mortality_margin: float = 0.12
    lapse_rates: Sequence[float] = (0.10, 0.07, 0.05)
    ultimate_lapse: float = 0.025
    paid_up_lapse: float = 0.02
    cash_surrender_fraction: float = 0.4
    lapse_margin: float = -0.1
    acquisition_fixed: float = 180.0
    acquisition_premium_fraction: float = 0.075
    maintenance_annual: float = 56.0
    claim_expense: float = 80.0
    inflation: float = 0.025
    pricing_uplift: float = 0.08
    expense_margin: float = 0.14
    inflation_margin: float = 0.004
    commission_rates: Sequence[float] = (0.17, 0.06, 0.035)
    valuation_rate: float = 0.035
    tax_rate: float = 0.18
    hurdle_rate: float = 0.10
    risk_cost_rate: float = 0.05
    risk_unwind_rate: float = 0.04
    contingency_rate: float = 0.015
    comparator_rate: float = 0.044
    opening_estate: float = 0.0
    estate_reserve_fraction: float = 0.0
    historical_return: float = 0.05
    declared_rate: float = 0.03
    reserving_bonus: float = 0.022
    be_bonus: float = 0.03
    mc_bonus: float = 0.018
    death_premium_multiple: float = 7.0
    death_paid_fraction: float = 1.05
    paid_up_years: int = 2
    revival_years: int = 5
    policyholder_fraction: float = 0.9
    shareholder_multiple: float = 1 / 9
    reserve_capital_factor: float = 0.04
    risk_capital_factor: float = 0.003
    capital_multiple: float = 1.5
    reserve_floor: float = 0.0
    modal_factors: dict[int, float] = field(
        default_factory=lambda: {1: 1.0, 2: 1.01, 4: 1.025, 12: 1.045}
    )
    gsv_premium_rates: Sequence[float] = (0.0, 0.25, 0.32)
    gsv_middle_rate: float = 0.5
    gsv_final_rate: float = 0.9
    gsv_bonus_start: float = 0.16
    gsv_bonus_end: float = 0.92
    gsv_bonus_first_year: int = 2
    fund_weights: Sequence[float] = (0.16, 0.46, 0.29, 0.09)
    asset_returns: Sequence[float] = (0.09, 0.048, 0.063, 0.031)
    investment_expense: float = 0.002
    stress_sizes: Sequence[float] = (0.12, 0.002, 0.2, 0.2, 0.12, 0.008, 0.25, 0.008, 0.008)
    correlations: Sequence[Sequence[float]] = (
        (1, 0, 0.2, 0.2, 0.2),
        (0, 1, 0.4, 0.2, 0.2),
        (0.2, 0.4, 1, 0.2, 0.2),
        (0.2, 0.2, 0.2, 1, 0.4),
        (0.2, 0.2, 0.2, 0.4, 1),
    )
    equity_path_change: float = 0.035
    crash_equity_fall: float = 0.24
    crash_recovery_years: int = 4
    low_path_return: float = 0.029
    fixed_income_path_change: float = 0.012
    inflation_path_return_change: float = 0.004
    high_inflation_addition: float = 0.027
    entry_age_bounds: tuple[int, int] = (18, 55)
    maximum_maturity_age: int = 70
    term_bounds: tuple[int, int] = (10, 30)
    minimum_sum_assured: float = 1_000
    minimum_annual_mode_premium: float = 300
    minimum_other_mode_premium: float = 600
    valuation_year: int = 2030

    @property
    def expected_return(self):
        weighted = sum(w * r for w, r in zip(self.fund_weights, self.asset_returns, strict=True))
        return weighted - self.investment_expense


@dataclass(frozen=True)
class BonusRule:
    sensitivity: float
    max_cut: float
    max_rise: float
    floor: float
    cap: float
    step: float


@dataclass(frozen=True)
class LapseResponse:
    cut_slope: float
    rise_slope: float
    floor: float
    cap: float


@dataclass(frozen=True)
class RunOptions:
    """Stress 0 is central, 1–9 follow the order of Basis.stress_sizes."""

    fund_returns: Sequence[float] | None = None
    inflation_additions: Sequence[float] | None = None
    stress: int = 0
    bonus_mode: int = 0
    surrender_basis: int = 0
    estate_on: bool = True
    coverage_basis: int = 0
    payout_target: float = 1.0
    declared_rate_override: float | None = None
    observation_months: int | None = None
    fixed_stress_liabilities: Sequence[float] | None = None
    fixed_tvog: float | None = None
    bonus_rule: BonusRule | None = None
    lapse_response: LapseResponse | None = None


DEFAULT_OPTIONS = RunOptions()


@dataclass
class Result:
    monthly: dict[str, dict[str, list[Scalar]]]
    book: Row
    bonus: Row
    scenarios: list[Row]
    risk_capital: dict[str, float | list[float]]
    mcev: Row
    ifrs17: Row
    summary: Row


def monthly_rate(annual):
    return (1 + annual) ** (1 / 12) - 1


def _ratio(numerator, denominator, threshold=0):
    return numerator / denominator if denominator > threshold else 0.0


def _check(condition):
    return "OK" if condition else "FAIL"


def _add_basis(row, basis_name, **values):
    row.update({f"{basis_name}_{name}": value for name, value in values.items()})


def _stress(basis, selector):
    return [size if index == selector else 0.0 for index, size in enumerate(basis.stress_sizes, 1)]


def _spot(curve, year):
    index = bisect_right([term for term, _ in curve], year)
    if index == 0:
        return curve[0][1]
    if index == len(curve):
        return curve[-1][1]
    left, low = curve[index - 1]
    right, high = curve[index]
    return low + (high - low) * (year - left) / (right - left)


def _clocks(policy, basis, horizon):
    gap = 12 // policy.premium_mode
    instalment = (
        policy.annual_premium * basis.modal_factors[policy.premium_mode] / policy.premium_mode
    )
    payable = policy.payment_years * policy.premium_mode
    paid_up = policy.status == "paid_up"
    rows = []
    for step in range(horizon + 1):
        month = policy.duration + step
        elapsed_years = (month - 1) // 12
        instalments = (
            policy.premiums_paid / instalment
            if paid_up
            else min(payable, max(0, (month - 1) // gap + int(month > 0)))
        )
        fraction = min(1, instalments / payable)
        rows.append(
            dict(
                step=step,
                policy_month=month,
                policy_year=max(0, elapsed_years + 1),
                completed_years=month // 12,
                age=policy.entry_age + max(0, elapsed_years),
                covered=0 < month <= 12 * policy.term_years,
                premium_due=step > 0
                and month <= 12 * policy.payment_years
                and (month - 1) % gap == 0
                and not paid_up,
                declaration=step > 0
                and 0 < month <= 12 * policy.term_years
                and month % 12 == 0
                and not paid_up,
                maturity=month == 12 * policy.term_years,
                instalments_paid=instalments,
                cumulative_premiums=instalments * instalment,
                paid_up_fraction=fraction,
                reduced_sum_assured=policy.sum_assured * fraction,
            )
        )
    return rows, gap, instalment, payable


def _bonuses(policy, basis, options, clocks, declarations=None):
    declared = (
        basis.declared_rate
        if options.declared_rate_override is None
        else (options.declared_rate_override)
    )
    rates = (
        basis.reserving_bonus,
        basis.be_bonus if options.bonus_mode else declared,
        basis.mc_bonus,
    )
    for step, row in enumerate(clocks):
        count = (
            0
            if policy.status == "paid_up"
            else max(0, min(row["completed_years"], policy.term_years) - policy.duration // 12)
        )
        terminal_rate = basis.terminal_rates[
            min(row["completed_years"], len(basis.terminal_rates) - 1)
        ]
        death_sa = max(
            policy.sum_assured,
            basis.death_premium_multiple * policy.annual_premium,
            basis.death_paid_fraction * row["cumulative_premiums"],
        )
        for name, annual_rate in zip(BASES, rates, strict=True):
            current = (
                declarations[step] if declarations is not None and name == "be" else annual_rate
            )
            rate = current if step and row["covered"] and policy.status != "paid_up" else 0
            opening = clocks[step - 1][f"{name}_vested"] if step else policy.opening_bonus
            vesting = row["declaration"] * rate * (policy.sum_assured + opening)
            vested = opening + vesting
            interim = rate * (policy.sum_assured + opening) * (max(row["policy_month"] - 1, 0) % 12)
            interim /= 12
            terminal = terminal_rate * vested
            closed = (policy.sum_assured + policy.opening_bonus) * (1 + annual_rate) ** count
            closed -= policy.sum_assured
            _add_basis(
                row,
                name,
                annual_rate=rate,
                newly_vested=vesting,
                opening_bonus=opening,
                vested=vested,
                interim=interim,
                terminal_rate=terminal_rate,
                terminal_bonus=terminal,
                death_sum_assured=death_sa,
                death_benefit=death_sa + opening + interim + terminal_rate * opening,
                maturity_benefit=row["maturity"] * (policy.sum_assured + vested + terminal),
                guarantee=policy.sum_assured + vested,
                declaration_count=count,
                closed_form=closed,
                closed_form_check=_check(abs(vested - closed) < 0.01),
            )
    return declared


def _decrements(policy, basis, clocks, gap, instalment, payable, shocks, multipliers=None):
    mortality_up, catastrophe, lapse_up, lapse_down, *_ = shocks
    rows = []
    for step, clock in enumerate(clocks):
        month, year = clock["policy_month"], clock["policy_year"]
        row = dict(step=step, policy_month=month)
        age = clock["age"] - (basis.female_setback if policy.female else 0)
        mortality = basis.mortality[min(max(age, 1), len(basis.mortality)) - 1]
        mortality *= basis.mortality_scale
        mortality *= basis.smoker_loading if policy.smoker else 1
        mortality *= policy.mortality_rating
        flat = policy.flat_extra / 1000 if clock["completed_years"] < policy.flat_extra_years else 0
        lapse = (
            basis.lapse_rates[max(year, 1) - 1]
            if year <= len(basis.lapse_rates)
            else basis.ultimate_lapse
        )
        for name in BASES[:2]:
            reserving = name == "reserving"
            lapse_factor = 1 + (basis.lapse_margin if reserving else lapse_up - lapse_down)
            death_annual = min(
                0.999,
                mortality * (1 + (basis.mortality_margin if reserving else mortality_up))
                + flat
                + (catastrophe if not reserving and step <= 12 else 0),
            )
            death_monthly = 1 - (1 - death_annual) ** (1 / 12)
            lapse_annual = lapse * lapse_factor
            paid_up_annual = basis.paid_up_lapse * lapse_factor
            if not reserving and multipliers is not None:
                lapse_annual *= multipliers[step]
                paid_up_annual *= multipliers[step]
            lapse_instalment = 1 - (1 - min(lapse_annual, 0.99)) ** (gap / 12)
            paid_up_monthly = 1 - (1 - min(paid_up_annual, 0.99)) ** (1 / 12)
            if step:
                previous = rows[-1]
                active_open, paid_up_open = previous[f"{name}_active"], previous[f"{name}_paid_up"]
                death_active = active_open * death_monthly * clock["covered"]
                death_paid_up = paid_up_open * death_monthly * clock["covered"]
                active_after_death = active_open - death_active
                discontinuance = active_after_death * lapse_instalment * clock["premium_due"]
                has_value = (month - 1) // 12 >= basis.paid_up_years
                lapse_nil = 0 if has_value else discontinuance
                surrender_active = (
                    discontinuance * basis.cash_surrender_fraction if has_value else 0
                )
                if clock["covered"] and month > policy.payment_years * 12:
                    surrender_active += active_after_death * paid_up_monthly
                conversion = (
                    discontinuance * (1 - basis.cash_surrender_fraction) if has_value else 0
                )
                surrender_paid_up = (
                    (paid_up_open - death_paid_up) * paid_up_monthly * clock["covered"]
                )
                active = active_after_death - surrender_active - conversion - lapse_nil
                paid_up = paid_up_open - death_paid_up - surrender_paid_up + conversion
                maturity_active = clock["maturity"] * active
                maturity_paid_up = clock["maturity"] * paid_up
                active -= maturity_active
                paid_up -= maturity_paid_up
                retention = (1 - death_monthly * clock["covered"]) * (
                    1 - paid_up_monthly * clock["covered"]
                )
                stock_sa = (
                    0
                    if clock["maturity"]
                    else (
                        previous[f"{name}_sa_stock"] * retention
                        + conversion * clock["reduced_sum_assured"]
                    )
                )
                stock_bonus = (
                    0
                    if clock["maturity"]
                    else (
                        previous[f"{name}_bonus_stock"] * retention
                        + conversion * clock[f"{name}_vested"]
                    )
                )
                past_exits = previous[f"{name}_cumulative_exits"]
            else:
                active = int(policy.status in ("active", "revived"))
                paid_up = int(policy.status == "paid_up")
                opening_fraction = policy.opening_paid_up_fraction
                if opening_fraction is None:
                    opening_fraction = policy.premiums_paid / instalment / payable
                stock_sa = paid_up * policy.sum_assured * opening_fraction
                stock_bonus = paid_up * policy.opening_bonus
                death_active = death_paid_up = lapse_nil = surrender_active = conversion = 0
                surrender_paid_up = maturity_active = maturity_paid_up = past_exits = 0
            closing = active + paid_up
            exits = (
                death_active
                + death_paid_up
                + surrender_active
                + surrender_paid_up
                + lapse_nil
                + maturity_active
                + maturity_paid_up
            )
            cumulative_exits = past_exits + exits
            _add_basis(
                row,
                name,
                mortality_annual=death_annual,
                mortality_monthly=death_monthly,
                lapse_annual=lapse_annual,
                lapse_per_instalment=lapse_instalment,
                active_deaths=death_active,
                paid_up_deaths=death_paid_up,
                lapse_nil=lapse_nil,
                active_surrenders=surrender_active,
                conversion=conversion,
                paid_up_surrenders=surrender_paid_up,
                active_maturities=maturity_active,
                paid_up_maturities=maturity_paid_up,
                active=active,
                paid_up=paid_up,
                closing_lives=closing,
                sa_stock=stock_sa,
                bonus_stock=stock_bonus,
                exhaustiveness=cumulative_exits + closing,
                cumulative_exits=cumulative_exits,
                paid_up_lapse_monthly=paid_up_monthly,
            )
        rows.append(row)
    return rows


def _curves(basis, horizon, interest_shift):
    factors = {name: [] for name in BASES}
    forwards = {name: [0.0] for name in BASES}
    for step in range(horizon + 1):
        year = step / 12
        spots = (
            basis.valuation_rate,
            basis.expected_return + interest_shift,
            _spot(basis.spot_curve, year) + interest_shift,
        )
        for name, rate in zip(BASES, spots, strict=True):
            factors[name].append((1 + rate) ** -year)
            if step:
                forward = (
                    factors[name][-2] / factors[name][-1] - 1
                    if name == "mc"
                    else monthly_rate(rate)
                )
                forwards[name].append(forward)
    return factors, forwards


def _surrender_scales(policy, basis, clock):
    year, completed = clock["policy_year"], clock["completed_years"]
    term = policy.term_years
    if year <= 1:
        premium_scale = 0
    elif year <= 3:
        premium_scale = basis.gsv_premium_rates[year - 1]
    elif year <= 7:
        premium_scale = basis.gsv_middle_rate
    elif year >= term - 1:
        premium_scale = basis.gsv_final_rate
    else:
        premium_scale = basis.gsv_middle_rate + (
            (basis.gsv_final_rate - basis.gsv_middle_rate) * (year - 7) / max(term - 9, 1)
        )
    first = basis.gsv_bonus_first_year
    if completed < first:
        bonus_scale = 0
    elif completed >= term:
        bonus_scale = basis.gsv_bonus_end
    else:
        bonus_scale = basis.gsv_bonus_start + (
            (basis.gsv_bonus_end - basis.gsv_bonus_start)
            * (completed - first)
            / max(term - first, 1)
        )
    return premium_scale, bonus_scale


def _unit_values(policy, basis, clocks, decrements, rates, scales):
    n = len(clocks)
    comparator = [1.0] * n
    units = {name: [1.0] * n for name in BASES}
    for step in range(n - 2, -1, -1):
        if clocks[step]["policy_month"] >= 12 * policy.term_years:
            continue
        following = decrements[step + 1]
        q = following["be_mortality_monthly"]
        comparator[step] = (q + (1 - q) * comparator[step + 1]) / (
            1 + monthly_rate(basis.comparator_rate)
        )
        for name in BASES:
            pop = "be" if name == "mc" else name
            lives = decrements[step][f"{pop}_closing_lives"]
            death = following[f"{pop}_active_deaths"] + following[f"{pop}_paid_up_deaths"]
            maturity = (
                following[f"{pop}_active_maturities"] + following[f"{pop}_paid_up_maturities"]
            )
            surrender = (
                following[f"{pop}_active_surrenders"] + following[f"{pop}_paid_up_surrenders"]
            )
            benefit = death + maturity + surrender * scales[step + 1][1]
            continuation = following[f"{pop}_closing_lives"]
            # Keep the conditional benefit and continuation on the same per-life basis.
            units[name][step] = (
                _ratio(benefit, lives) + _ratio(continuation, lives) * units[name][step + 1]
            ) / (1 + rates[name][step + 1])
    return comparator, units


def _commission(basis, year):
    return basis.commission_rates[0 if year == 1 else 1 if year <= 3 else 2]


def _capital_proxy(basis, share, guarantee):
    return basis.capital_multiple * (
        basis.reserve_capital_factor * max(share, 0)
        + basis.risk_capital_factor * max(0, guarantee - share)
    )


def _special(mode, share, comparator):
    if mode == 0:
        return share
    if mode == 1:
        return comparator
    return max(share, comparator)


def scenario_options(basis, months, scenario, options: RunOptions = DEFAULT_OPTIONS):
    """Build the standard path by ID (1–8), with paths indexed from month zero."""
    if not 1 <= scenario <= 8:
        raise ValueError("scenario must be in 1..8")
    annual = basis.expected_return
    equity = basis.fund_weights[0]
    fixed_income_move = (1 - equity) * basis.fixed_income_path_change
    annual_rates = (
        annual,
        annual + equity * basis.equity_path_change,
        annual - equity * basis.equity_path_change,
        annual,
        basis.low_path_return,
        annual + fixed_income_move,
        annual - fixed_income_move,
        annual + basis.inflation_path_return_change,
    )
    path = [0.0] + [monthly_rate(annual_rates[scenario - 1])] * months
    if scenario == 4 and months:
        loss = basis.crash_equity_fall * equity
        path[1] = -loss
        end = min(months, 12 * basis.crash_recovery_years + 1)
        path[2 : end + 1] = [monthly_rate(annual + loss / basis.crash_recovery_years)] * (end - 1)
    inflation = basis.high_inflation_addition if scenario == 8 else 0.0
    return replace(
        options, fund_returns=path, inflation_additions=[0.0] + [inflation] * months, stress=0
    )


def _asset_shares(
    policy,
    basis,
    options,
    clocks,
    decrements,
    rates,
    scales,
    instalment,
    shocks,
    *,
    unit_values=None,
    static_assets=None,
):
    comparator, units = (
        _unit_values(policy, basis, clocks, decrements, rates, scales)
        if unit_values is None
        else unit_values
    )
    expense_level, inflation_shock, equity_shock = shocks[4:7]
    central_return = monthly_rate(basis.expected_return)
    unmoved = [key for key in (static_assets or [{}])[0] if key.startswith(("central_", "mc_"))]
    rows = []
    for step, clock in enumerate(clocks):
        month = clock["policy_month"]
        dec = decrements[step]
        previous = decrements[step - 1] if step else None
        lives = previous["be_closing_lives"] if step else 0
        active_fraction = _ratio(previous["be_active"], lives) if step else 0
        per_unit = {name: units[name][step] for name in BASES}
        comparator_value = (clock["reduced_sum_assured"] + clock["be_vested"]) * comparator[step]
        bonus_cost = clock["be_newly_vested"] * per_unit["be"] * active_fraction
        transfer = bonus_cost * basis.shareholder_multiple
        previous_share = rows[-1] if step else None
        opening = previous_share["closing"] if step else policy.opening_asset_share
        premium = clock["premium_due"] * instalment * active_fraction
        commission = premium * _commission(basis, clock["policy_year"])
        annual_inflation = basis.inflation + inflation_shock
        if options.inflation_additions is not None:
            annual_inflation += options.inflation_additions[step]
        inflated_cost = (1 + expense_level) * (1 + annual_inflation) ** (step / 12)
        acquisition = (
            (basis.acquisition_fixed + basis.acquisition_premium_fraction * policy.annual_premium)
            * inflated_cost
            if step and month == 1
            else 0
        )
        maintenance = (
            basis.maintenance_annual / 12 * inflated_cost if step and clock["covered"] else 0
        )
        after_premium = opening + premium
        after_commission = after_premium - commission
        after_acquisition = after_commission - acquisition
        claim_point = after_acquisition - maintenance
        premium_scale, bonus_scale = scales[step]
        guaranteed_sv = (
            premium_scale * clock["cumulative_premiums"] + bonus_scale * clock["be_vested"]
        )
        special_sv = _special(options.surrender_basis, claim_point, comparator_value)
        surrender_value = max(guaranteed_sv, special_sv)
        death = _ratio(dec["be_active_deaths"] + dec["be_paid_up_deaths"], lives)
        surrender = _ratio(dec["be_active_surrenders"] + dec["be_paid_up_surrenders"], lives)
        lapse = _ratio(dec["be_lapse_nil"], lives)
        maturity = _ratio(dec["be_active_maturities"] + dec["be_paid_up_maturities"], lives)
        death_paid = death * clock["be_death_benefit"]
        death_release = death * claim_point
        death_cost = death_paid - death_release
        surrender_paid = surrender * surrender_value
        surrender_release = surrender * claim_point
        surrender_cost = surrender_paid - surrender_release
        lapse_release = lapse * claim_point
        lapse_cost = -lapse_release
        claim_expense = (death + surrender) * basis.claim_expense * inflated_cost
        proxy = _capital_proxy(basis, claim_point, clock["be_guarantee"]) if step else 0
        capital_cost = basis.hurdle_rate / 12 * proxy
        spread = _ratio(1, 1 - death - surrender - lapse - maturity)
        after_death = claim_point - death_cost * spread
        after_surrender = after_death - surrender_cost * spread
        after_lapse = after_surrender - lapse_cost * spread
        after_claim = after_lapse - claim_expense * spread
        after_transfer = after_claim - transfer * spread
        before_return = 0 if step and clock["maturity"] else after_transfer - capital_cost * spread
        equity_fall = equity_shock * basis.fund_weights[0] if step == 1 else 0
        fund_return = 0
        if step:
            fund_return = (
                central_return if options.fund_returns is None else options.fund_returns[step]
            ) - equity_fall
        investment_income = before_return * fund_return
        tax = basis.tax_rate * investment_income
        after_return = before_return + investment_income
        closed = clock["maturity"] or not clock["covered"]
        closing = 0 if step and closed else after_return - tax
        non_maturity_cost = (
            death_cost + surrender_cost + lapse_cost + claim_expense + transfer + capital_cost
        )
        residual = (
            claim_point - non_maturity_cost * spread + investment_income - tax - closing
            if step and not closed
            else 0
        )
        maturity_paid = clock["maturity"] * maturity * clock["be_maturity_benefit"]
        maturity_cost = clock["maturity"] * maturity * (clock["be_maturity_benefit"] - claim_point)
        estate_cost = clock["maturity"] * (non_maturity_cost + maturity_cost)
        central_open = previous_share["central_closing"] if step else policy.opening_asset_share
        central_claim = central_open + premium - commission - acquisition - maintenance
        central_sv = (
            max(guaranteed_sv, _special(options.surrender_basis, central_claim, comparator_value))
            if step
            else surrender_value
        )
        central_cost = (
            (
                death * (clock["be_death_benefit"] - central_claim)
                + surrender * (central_sv - central_claim)
                - lapse * central_claim
                + claim_expense
                + transfer
                + basis.hurdle_rate
                / 12
                * _capital_proxy(basis, central_claim, clock["be_guarantee"])
            )
            if step
            else 0
        )
        central_close = (central_claim - central_cost * spread) * (
            1 + (central_return - equity_fall) * (1 - basis.tax_rate)
        )
        mc_open = previous_share["mc_closing"] if step else policy.opening_asset_share
        mc_claim = mc_open + premium - commission - acquisition - maintenance
        mc_sv = max(
            guaranteed_sv,
            _special(options.surrender_basis, mc_claim, comparator_value) if step else mc_claim,
        )
        mc_transfer = (
            clock["mc_newly_vested"] * per_unit["mc"] * basis.shareholder_multiple * active_fraction
        )
        mc_cost = (
            (
                death * (clock["mc_death_benefit"] - mc_claim)
                + surrender * (mc_sv - mc_claim)
                - lapse * mc_claim
                + claim_expense
                + mc_transfer
                + basis.hurdle_rate / 12 * _capital_proxy(basis, mc_claim, clock["mc_guarantee"])
            )
            if step
            else 0
        )
        mc_close = (mc_claim - mc_cost * spread) * (1 + rates["mc"][step] * (1 - basis.tax_rate))
        rows.append(
            dict(
                step=step,
                policy_month=month,
                paid_up_unit_pv=comparator[step],
                paid_up_comparator=comparator_value,
                reserving_guarantee_unit=per_unit["reserving"],
                be_guarantee_unit=per_unit["be"],
                mc_guarantee_unit=per_unit["mc"],
                bonus_cost=bonus_cost,
                shareholder_transfer=transfer,
                total_bonus_cost=bonus_cost / basis.policyholder_fraction,
                opening=opening,
                premium=premium,
                commission=commission,
                acquisition=acquisition,
                maintenance=maintenance,
                after_premium=after_premium,
                after_commission=after_commission,
                after_acquisition=after_acquisition,
                claim_point=claim_point,
                guaranteed_sv=guaranteed_sv,
                special_sv=special_sv,
                surrender_value=surrender_value,
                death_probability=death,
                surrender_probability=surrender,
                lapse_probability=lapse,
                maturity_probability=maturity,
                deaths_paid=death_paid,
                share_released_at_death=death_release,
                death_cost=death_cost,
                surrenders_paid=surrender_paid,
                share_released_at_surrender=surrender_release,
                surrender_cost=surrender_cost,
                share_released_at_lapse=lapse_release,
                lapse_cost=lapse_cost,
                claim_expense=claim_expense,
                capital_proxy=proxy,
                capital_cost=capital_cost,
                after_death=after_death,
                after_surrender=after_surrender,
                after_lapse=after_lapse,
                after_claim_expense=after_claim,
                after_transfer=after_transfer,
                cost_spread=spread,
                before_return=before_return,
                fund_return=fund_return,
                investment_income=investment_income,
                tax=tax,
                after_return=after_return,
                closing=closing,
                ladder_residual=residual,
                maturity_paid=maturity_paid,
                maturity_cost=maturity_cost,
                estate_absorption=estate_cost,
                central_opening=central_open,
                central_claim_point=central_claim,
                central_surrender=central_sv,
                central_cost=central_cost,
                central_closing=(0 if closed else central_close) if step else central_open,
                mc_opening=mc_open,
                mc_claim_point=mc_claim,
                mc_surrender=mc_sv,
                mc_cost=mc_cost,
                mc_closing=(0 if closed else mc_close) if step else mc_open,
            )
        )
        if static_assets is not None:
            static = static_assets[step]
            rows[-1].update({key: static[key] for key in unmoved})
    return rows


def _paid_up(policy, basis, clocks, decrements, assets, instalment, payable, scales):
    rows = []
    for step, (clock, dec, share, scale) in enumerate(
        zip(clocks, decrements, assets, scales, strict=True)
    ):
        row = dict(step=step, policy_month=clock["policy_month"])
        terminal = basis.paid_up_terminal_rates[
            min(clock["completed_years"], len(basis.paid_up_terminal_rates) - 1)
        ]
        for name in BASES[:2]:
            lives = dec[f"{name}_paid_up"]
            entrants = dec[f"{name}_conversion"]
            sa_stock, bonus_stock = dec[f"{name}_sa_stock"], dec[f"{name}_bonus_stock"]
            sa = _ratio(sa_stock, lives, 1e-9)
            bonus = _ratio(bonus_stock, lives, 1e-9)
            fraction = _ratio(sa, policy.sum_assured)
            premiums = fraction * payable * instalment
            death = (
                max(sa, basis.death_paid_fraction * premiums) + bonus * (1 + terminal)
                if sa > 0
                else 0
            )
            maturity = sa + bonus * (1 + terminal) if sa > 0 else 0
            gsv = scale[0] * premiums + scale[1] * bonus
            claim_point = share["central_claim_point" if name == "reserving" else "claim_point"]
            surrender = max(gsv, claim_point * fraction)

            opening_sa = rows[-1][f"{name}_sum_assured"] if step else sa
            opening_bonus = rows[-1][f"{name}_vested"] if step else bonus
            opening_fraction = _ratio(opening_sa, policy.sum_assured)
            opening_premiums = opening_fraction * payable * instalment
            death_paid = (
                max(opening_sa, basis.death_paid_fraction * opening_premiums)
                + (opening_bonus * (1 + terminal))
                if opening_sa > 0
                else 0
            )
            maturity_paid = opening_sa + opening_bonus * (1 + terminal) if opening_sa > 0 else 0
            surrender_paid = max(
                scale[0] * opening_premiums + scale[1] * opening_bonus,
                claim_point * opening_fraction,
            )
            stock_rebuild = 0
            if step and not clock["maturity"]:
                prior_stock = decrements[step - 1][f"{name}_sa_stock"]
                stock_rebuild = prior_stock * (
                    1 - dec[f"{name}_mortality_monthly"] * clock["covered"]
                )
                stock_rebuild *= 1 - dec[f"{name}_paid_up_lapse_monthly"] * clock["covered"]
                stock_rebuild += entrants * clock["reduced_sum_assured"] - sa_stock
            _add_basis(
                row,
                name,
                lives=lives,
                entrants=entrants,
                sa_stock=sa_stock,
                premiums=premiums,
                bonus_stock=bonus_stock,
                sum_assured=sa,
                vested=bonus,
                terminal_rate=terminal,
                death_benefit=death,
                maturity_benefit=maturity,
                guaranteed_surrender=gsv,
                surrender=surrender,
                stock_residual=stock_rebuild,
                opening_sa=opening_sa,
                opening_vested=opening_bonus,
                opening_premiums=opening_premiums,
                death_payable=death_paid,
                maturity_payable=maturity_paid,
                surrender_payable=surrender_paid,
            )
        rows.append(row)
    return rows


def _bonus_cost(basis, clocks, assets):
    rows = []
    for step, (clock, share) in enumerate(zip(clocks, assets, strict=True)):
        row = dict(step=step, policy_month=clock["policy_month"], declaration=clock["declaration"])
        for name in BASES:
            vest = clock[f"{name}_newly_vested"]
            unit = share[f"{name}_guarantee_unit"]
            cost = vest * unit
            transfer = cost * basis.shareholder_multiple
            _add_basis(
                row,
                name,
                vesting=vest,
                unit_guarantee=unit,
                policyholder_cost=cost,
                shareholder_transfer=transfer,
                fund_cost=cost / basis.policyholder_fraction,
                ninth_check=_check(abs(transfer - cost / 9) < 1e-7),
            )
        row["ten_percent_transfer"] = row["be_policyholder_cost"] * 0.1
        row["ten_percent_shortfall"] = row["be_shareholder_transfer"] - row["ten_percent_transfer"]
        rows.append(row)
    return rows


def _surrender(options, clocks, assets, scales):
    rows = []
    for step, (clock, share, scale) in enumerate(zip(clocks, assets, scales, strict=True)):
        binds = (
            "n/a"
            if not clock["covered"]
            else (
                "Guaranteed" if share["guaranteed_sv"] > share["special_sv"] + 0.005 else "Special"
            )
        )
        comparison = "n/a"
        if clock["covered"] and options.surrender_basis:
            comparison = (
                "OK"
                if share["surrender_value"] >= share["paid_up_comparator"] - 0.005
                else "BREACH"
            )
        rows.append(
            dict(
                step=step,
                policy_month=clock["policy_month"],
                policy_year=clock["policy_year"],
                paid_up_fraction=clock["paid_up_fraction"],
                paid_up_sum_assured=clock["reduced_sum_assured"],
                paid_up_benefit=clock["reduced_sum_assured"] + clock["be_vested"],
                gsv_premium_scale=scale[0],
                gsv_bonus_scale=scale[1],
                guaranteed=share["guaranteed_sv"],
                asset_share_special=share["claim_point"],
                comparator_special=share["paid_up_comparator"],
                special=share["special_sv"],
                payable=share["surrender_value"],
                binding=binds,
                comparator_check=comparison,
            )
        )
    return rows


def _discount_recursion(cash, rates):
    values = [0.0] * len(cash)
    for step in range(len(cash) - 2, -1, -1):
        values[step] = (values[step + 1] + cash[step + 1]) / (1 + rates[step + 1])
    return values


def _discount_sum(cash, factors):
    discounted = [amount * factor for amount, factor in zip(cash, factors, strict=True)]
    # This direct sum is independent of the forward rates used in the recursion.
    return [_ratio(sum(discounted[step + 1 :]), discount) for step, discount in enumerate(factors)]


def _cashflows(
    policy,
    basis,
    options,
    name,
    clocks,
    decrements,
    assets,
    paid_up,
    surrender,
    instalment,
    factors,
    rates,
    shocks,
):
    rows = []
    population = "be" if name == "mc" else name
    cost_multiplier = 1.0
    inflation = basis.inflation
    if name == "reserving":
        cost_multiplier += basis.expense_margin
        inflation += basis.inflation_margin
    elif name == "be":
        cost_multiplier += shocks[4]
        inflation += shocks[5]
    surrender_column = {
        "reserving": "central_surrender",
        "be": "surrender_value",
        "mc": "mc_surrender",
    }[name]
    for step, clock in enumerate(clocks):
        dec, share, pu = decrements[step], assets[step], paid_up[step]
        prefix = population + "_"
        in_force = dec[prefix + "closing_lives"]
        serviced = decrements[step - 1][prefix + "closing_lives"] if step else 1
        active_open = decrements[step - 1][prefix + "active"] if step else 0
        extra_inflation = (
            options.inflation_additions[step]
            if name == "be" and options.inflation_additions is not None
            else 0
        )
        inflation_factor = (1 + inflation + extra_inflation) ** (step / 12)
        premium = clock["premium_due"] * instalment * active_open
        commission = premium * _commission(basis, clock["policy_year"])
        acquisition = (
            (basis.acquisition_fixed + basis.acquisition_premium_fraction * policy.annual_premium)
            * cost_multiplier
            * inflation_factor
            * active_open
        )
        if clock["policy_month"] != 1:
            acquisition = 0
        maintenance = (
            clock["covered"]
            * basis.maintenance_annual
            / 12
            * cost_multiplier
            * inflation_factor
            * serviced
        )
        if not step:
            maintenance = 0
        claims = sum(
            dec[prefix + exit_type]
            for exit_type in (
                "active_deaths",
                "paid_up_deaths",
                "active_surrenders",
                "paid_up_surrenders",
                "active_maturities",
                "paid_up_maturities",
            )
        )
        claim_expense = basis.claim_expense * cost_multiplier * inflation_factor * claims
        opening_sa = pu[prefix + "opening_sa"]
        opening_vested = pu[prefix + "opening_vested"]
        death = (
            dec[prefix + "active_deaths"] * clock[f"{name}_death_benefit"]
            + dec[prefix + "paid_up_deaths"] * pu[prefix + "death_payable"]
        )
        maturity = (
            dec[prefix + "active_maturities"] * clock[f"{name}_maturity_benefit"]
            + dec[prefix + "paid_up_maturities"] * pu[prefix + "maturity_payable"]
        )
        sv_paid_up = pu[prefix + "surrender_payable"]
        if name == "mc":
            gsv = (
                surrender[step]["gsv_premium_scale"] * pu[prefix + "opening_premiums"]
                + surrender[step]["gsv_bonus_scale"] * opening_vested
            )
            sv_paid_up = max(gsv, share["mc_claim_point"] * _ratio(opening_sa, policy.sum_assured))
        surrender_paid = (
            dec[prefix + "active_surrenders"] * share[surrender_column]
            + dec[prefix + "paid_up_surrenders"] * sv_paid_up
        )
        bonus = clock[f"{name}_newly_vested"] * dec[prefix + "active"]
        transfer = (
            clock[f"{name}_newly_vested"]
            * share[f"{name}_guarantee_unit"]
            * dec[prefix + "active"]
            * basis.shareholder_multiple
        )
        start = commission + acquisition + maintenance - premium
        start_interest = start * rates[step]
        end = death + maturity + surrender_paid + claim_expense + transfer
        net = start + start_interest + end
        rows.append(
            dict(
                step=step,
                policy_month=clock["policy_month"],
                in_force=in_force,
                monthly_rate=rates[step],
                lives_serviced=serviced,
                inflation_factor=inflation_factor,
                premium=premium,
                commission=commission,
                acquisition=acquisition,
                maintenance=maintenance,
                claim_expense=claim_expense,
                opening_paid_up_sa=opening_sa,
                opening_paid_up_bonus=opening_vested,
                death=death,
                maturity=maturity,
                surrender=surrender_paid,
                bonus_vested=bonus,
                shareholder_transfer=transfer,
                start_outgo=start,
                start_interest=start_interest,
                end_outgo=end,
                discountable_outgo=net,
                timing_check=_check(abs(start + start_interest + end - net) < 1e-6)
                if step
                else "n/a",
            )
        )
    net_outgo = [row["discountable_outgo"] for row in rows]
    liabilities = _discount_recursion(net_outgo, rates)
    sums = _discount_sum(net_outgo, factors)
    for row, value, total, discount in zip(rows, liabilities, sums, factors, strict=True):
        row.update(
            liability=value,
            liability_per_policy=_ratio(value, row["in_force"], 1e-9),
            liability_sum=total,
            liability_check=_check(abs(value - total) < max(0.05, abs(value) * 1e-7)),
            discount_factor=discount,
        )
    return rows


def _reserve(policy, basis, clocks, assets, cash):
    rows = [{} for _ in clocks]
    next_reserve = 0.0
    for step in range(len(clocks) - 1, -1, -1):
        row, clock, share, flow = rows[step], clocks[step], assets[step], cash[step]
        following = cash[step + 1] if step + 1 < len(clocks) else None
        lives = flow["in_force"]
        raw = (
            (next_reserve + following["discountable_outgo"]) / (1 + following["monthly_rate"])
            if following
            else 0
        )
        raw_per_policy = _ratio(raw, lives, 1e-9)
        is_ended = clock["policy_month"] >= 12 * policy.term_years
        sv_floor = 0 if is_ended else share["central_surrender"]
        pu_floor = share["paid_up_comparator"] if policy.status == "paid_up" else 0
        reserve = 0 if is_ended else max(raw_per_policy, basis.reserve_floor, sv_floor, pu_floor)
        if is_ended:
            binding = "n/a"
        elif reserve <= raw_per_policy + 0.005:
            binding = "GPV"
        elif abs(reserve - sv_floor) < 0.005:
            binding = "SurrenderValue"
        elif abs(reserve - pu_floor) < 0.005:
            binding = "PaidUpValue"
        else:
            binding = "Zero"
        in_force = reserve * lives
        floor_adjustment = in_force - raw
        rolled = strain = 0.0
        strain_check = "n/a"
        if following:
            interest = 1 + following["monthly_rate"]
            rolled = in_force * interest - following["discountable_outgo"]
            strain = rolled - next_reserve
            strain_check = _check(abs(strain - floor_adjustment * interest) < 0.05)
        risk = clock["reserving_death_sum_assured"] + clock["reserving_vested"] - reserve
        row.update(
            step=step,
            policy_month=clock["policy_month"],
            in_force=lives,
            monthly_rate=flow["monthly_rate"],
            outgo=flow["discountable_outgo"],
            unfloored_liability=flow["liability"],
            raw_liability=raw,
            raw_reserve=raw_per_policy,
            zero_floor=basis.reserve_floor,
            surrender_floor=sv_floor,
            paid_up_floor=pu_floor,
            reserve=reserve,
            binding=binding,
            reserve_in_force=in_force,
            floor_adjustment=floor_adjustment,
            rolled_reserve=rolled,
            floor_strain=strain,
            strain_check=strain_check,
            unfloored_risk=risk,
            sum_at_risk=max(0, risk),
        )
        next_reserve = in_force
    return rows


def _fund(basis, clocks, decrements, assets, reserve, be, reserving, final_step):
    rows = []
    for step, (clock, dec, share, statutory, flow, valuation_flow) in enumerate(
        zip(clocks, decrements, assets, reserve, be, reserving, strict=True)
    ):
        fund_return = share["fund_return"]
        lives = dec["be_closing_lives"]
        asset_shares = share["closing"] * lives
        opening_lives = flow["lives_serviced"] if step else 0
        held_close = statutory["reserve"] * lives
        opening_reserve = reserve[step - 1]["reserve"] * opening_lives if step else 0
        reserve_interest = opening_reserve * fund_return
        reserve_outgo = flow["discountable_outgo"]
        pop_scale = _ratio(opening_lives, reserving[step]["lives_serviced"])
        surplus = mortality = surrender = maturity = expense = investment = transfer = floor = 0.0
        if step:
            opening = rows[-1]
            share_flow = share["premium"] - sum(
                share[name]
                for name in (
                    "commission",
                    "acquisition",
                    "maintenance",
                    "claim_expense",
                    "deaths_paid",
                    "surrenders_paid",
                    "shareholder_transfer",
                    "capital_cost",
                    "maturity_paid",
                )
            )
            growth = 1 + fund_return * (1 - basis.tax_rate)
            fund_assets = (opening["fund_assets"] + opening_lives * share_flow) * growth
            estate = (opening["estate"] - opening_lives * share["estate_absorption"]) * growth
            if step < final_step:
                surplus = opening_reserve + reserve_interest - reserve_outgo - held_close

                release = {}
                for exit_type, related_exits in (
                    ("death", ("active_deaths", "paid_up_deaths")),
                    ("surrender", ("active_surrenders", "paid_up_surrenders", "lapse_nil")),
                    ("maturity", ("active_maturities", "paid_up_maturities")),
                ):
                    experience = sum(dec["be_" + name] for name in related_exits)
                    expected = sum(dec["reserving_" + name] for name in related_exits)
                    release[exit_type] = (experience - expected * pop_scale) * statutory[
                        "reserve"
                    ] - (flow[exit_type] - valuation_flow[exit_type] * pop_scale)
                mortality = release["death"]
                surrender = release["surrender"]
                maturity = release["maturity"]
                expected_expense = valuation_flow["start_outgo"] + valuation_flow["claim_expense"]
                expense = expected_expense * pop_scale - flow["start_outgo"] - flow["claim_expense"]
                investment = (fund_return - statutory["monthly_rate"]) * opening_reserve
                transfer = (
                    valuation_flow["shareholder_transfer"] * pop_scale
                    - flow["shareholder_transfer"]
                )
                prior = reserve[step - 1]
                floor = (
                    (prior["reserve"] - prior["raw_reserve"])
                    * opening_lives
                    * (1 + statutory["monthly_rate"])
                )
        else:
            estate = basis.opening_estate
            fund_assets = asset_shares + estate
        residual = (
            surplus - mortality - expense - surrender - maturity - investment - transfer - floor
        )
        policyholder = share["bonus_cost"] * opening_lives
        shareholder = policyholder * basis.shareholder_multiple
        identity = fund_assets - asset_shares - estate
        rows.append(
            dict(
                step=step,
                policy_month=clock["policy_month"],
                fund_return=fund_return,
                in_force=lives,
                asset_shares=asset_shares,
                fund_assets=fund_assets,
                estate=estate,
                fund_residual=identity,
                fund_check=_check(abs(identity) < 0.01),
                opening_reserve=opening_reserve,
                reserve_interest=reserve_interest,
                actual_outgo=reserve_outgo,
                closing_reserve=held_close,
                surplus=surplus,
                population_scale=pop_scale,
                mortality_surplus=mortality,
                surrender_surplus=surrender,
                maturity_surplus=maturity,
                expense_surplus=expense,
                investment_surplus=investment,
                transfer_surplus=transfer,
                floor_release=floor,
                surplus_residual=residual,
                policyholder_distribution=policyholder,
                shareholder_transfer=shareholder,
                fund_distribution=policyholder / basis.policyholder_fraction,
                transfer_check=_check(abs(shareholder - policyholder / 9) < 1e-6),
                relative_estate=_ratio(estate, held_close),
                estate_check=_check(estate >= -0.005),
            )
        )
    return rows


def _solvency(basis, clocks, reserve, be, assets):
    rows = []
    for step, (clock, statutory, flow, share) in enumerate(
        zip(clocks, reserve, be, assets, strict=True)
    ):
        lives = flow["in_force"]
        reserve_charge = basis.reserve_capital_factor * statutory["reserve"]
        risk_charge = basis.risk_capital_factor * statutory["sum_at_risk"]
        requirement = reserve_charge + risk_charge
        capital = requirement * basis.capital_multiple
        held = capital * lives
        prior_held = rows[-1]["held_in_force"] if step else 0
        transfer = flow["shareholder_transfer"]
        interest = prior_held * share["fund_return"]
        before_tax = transfer + interest
        loss_open = rows[-1]["loss_carried_forward"] if step else 0
        relief = min(max(before_tax, 0), loss_open)
        taxable = max(0, before_tax - relief)
        loss_close = loss_open - relief + max(0, -before_tax)
        tax = taxable * basis.tax_rate
        after_tax = before_tax - tax
        contingency = max(0, after_tax) * basis.contingency_rate
        after_contingency = after_tax - contingency
        movement = held - prior_held if step else 0
        distributable = after_contingency - movement
        rows.append(
            dict(
                step=step,
                policy_month=clock["policy_month"],
                in_force=lives,
                reserve=statutory["reserve"],
                unfloored_risk=statutory["unfloored_risk"],
                sum_at_risk=statutory["sum_at_risk"],
                risk_floor_check="OK" if statutory["unfloored_risk"] >= 0 else "BREACH",
                reserve_charge=reserve_charge,
                risk_charge=risk_charge,
                requirement=requirement,
                requirement_in_force=requirement * lives,
                held=capital,
                held_in_force=held,
                proxy_difference=share["capital_proxy"] - capital,
                shareholder_transfer=transfer,
                interest_on_capital=interest,
                profit_before_tax=before_tax,
                loss_brought_forward=loss_open,
                relief_used=relief,
                taxable_profit=taxable,
                loss_carried_forward=loss_close,
                tax=tax,
                tax_check=_check(tax >= -1e-7) if step else "n/a",
                loss_check=_check(abs(loss_open - relief + max(0, -before_tax) - loss_close) < 1e-6)
                if step
                else "n/a",
                profit_after_tax=after_tax,
                contingency=contingency,
                profit_after_contingency=after_contingency,
                capital_movement=movement,
                distributable=distributable,
                discounted_profit=distributable * (1 + basis.hurdle_rate) ** (-step / 12),
            )
        )
    return rows


def _mcev(policy, basis, cash, solvency, factors, rates, driver, capital, tvog):
    normalizer = driver[1] if len(driver) > 1 else 0
    cost_rate = basis.risk_cost_rate / 12
    investment_monthly = monthly_rate(basis.investment_expense)
    rows = []
    for step, (flow, statutory, discount, rate, exposure) in enumerate(
        zip(cash, solvency, factors, rates, driver, strict=True)
    ):
        transfer = flow["shareholder_transfer"]
        transfer_tax = transfer * basis.tax_rate
        after_tax = transfer - transfer_tax
        held = statutory["held_in_force"]
        prior = rows[-1] if step else None
        movement = held - prior["capital_held"] if step else 0
        interest = prior["capital_held"] * rate if step else 0
        interest_tax = interest * basis.tax_rate
        expense = prior["capital_held"] * investment_monthly if step else 0
        friction = interest_tax + expense
        requirement = _ratio(capital * exposure, normalizer)
        cost = prior["nonhedgeable_requirement"] * cost_rate if step else 0
        direct = after_tax + interest - friction - movement
        rows.append(
            dict(
                step=step,
                in_force=flow["in_force"],
                discount_factor=discount,
                shareholder_transfer=transfer,
                transfer_tax=transfer_tax,
                transfer_after_tax=after_tax,
                profit_pv=after_tax * discount,
                capital_held=held,
                capital_movement=movement,
                movement_pv=movement * discount,
                risk_free_interest=interest,
                interest_tax=interest_tax,
                investment_expense=expense,
                friction=friction,
                friction_pv=friction * discount,
                risk_driver=exposure,
                nonhedgeable_requirement=requirement,
                risk_cost=cost,
                risk_cost_pv=cost * discount,
                direct_cashflow=direct,
                direct_pv=direct * discount,
            )
        )
    opening_capital = rows[0]["capital_held"]
    movements = sum(row["movement_pv"] for row in rows)
    interest_pv = sum(row["risk_free_interest"] * row["discount_factor"] for row in rows)
    terminal_capital = rows[-1]["capital_held"] * rows[-1]["discount_factor"]
    capital_residual = opening_capital + movements - interest_pv - terminal_capital
    profit = sum(row["profit_pv"] for row in rows)
    friction = sum(row["friction_pv"] for row in rows)
    risk_cost = sum(row["risk_cost_pv"] for row in rows)
    vif = profit - friction - risk_cost - tvog
    direct = sum(row["direct_pv"] for row in rows)
    component = opening_capital + profit - friction - terminal_capital
    return rows, dict(
        opening_capital=opening_capital,
        capital_movements_pv=movements,
        risk_free_interest_pv=interest_pv,
        terminal_capital_pv=terminal_capital,
        capital_residual=capital_residual,
        capital_check=_check(abs(capital_residual) < 0.01),
        pvfp=profit,
        friction=friction,
        crnhr=risk_cost,
        tvog=tvog,
        vif=vif,
        value=opening_capital + vif,
        adjusted_net_worth=opening_capital,
        new_business_value=vif - solvency[0]["reserve"] if policy.duration == 0 else None,
        direct_pv=direct,
        component_pv=component,
        build_residual=direct - component,
        build_check=_check(abs(direct - component) < 0.01),
        friction_check=_check(friction >= -0.005),
        direct_value=direct + terminal_capital - risk_cost - tvog,
    )


def _ifrs17(policy, basis, options, clocks, cash, assets, factors, rates, driver, capital):
    flows = [row["discountable_outgo"] for row in cash]
    fcf = _discount_recursion(flows, rates)
    summed = _discount_sum(flows, factors)
    normalizer = driver[1] if len(driver) > 1 else 0
    exposures = [_ratio(capital * exposure, normalizer) for exposure in driver]
    charges = [0.0] + [value * basis.risk_cost_rate / 12 for value in exposures[:-1]]
    risk_rate = monthly_rate(basis.risk_unwind_rate)
    risk_adjustment = _discount_recursion(charges, [risk_rate] * len(clocks))
    benefit = [
        clock["be_maturity_benefit"]
        if options.coverage_basis
        else (clock["be_death_sum_assured"] + clock["be_vested"])
        for clock in clocks
    ]
    units = [
        quantity * flow["lives_serviced"] for quantity, flow in zip(benefit, cash, strict=True)
    ]
    units[0] = 0
    remaining = _discount_recursion(units, rates)
    margin = -(fcf[0] + risk_adjustment[0])
    rows = []
    for step, clock in enumerate(clocks):
        flow = cash[step]
        prior = rows[-1] if step else None
        fcf_unwind = fcf[step - 1] * rates[step] if step else 0
        risk_unwind = risk_adjustment[step - 1] * risk_rate if step else 0
        risk_release = (
            risk_adjustment[step - 1] + risk_unwind - risk_adjustment[step] if step else 0
        )
        release_fraction = _ratio(units[step], units[step] + remaining[step])
        opening_csm = prior["csm"] if step else 0
        return_rate = assets[step]["fund_return"]
        vfa = opening_csm * return_rate
        before_release = opening_csm + vfa if step else max(0, margin)
        csm_release = before_release * release_fraction
        csm = before_release - csm_release
        loss_open = prior["loss"] if step else 0
        loss = (
            max(0, loss_open * (1 + return_rate) * (1 - release_fraction))
            if step
            else max(0, -margin)
        )
        lrc = fcf[step] + risk_adjustment[step] + csm
        claims = (
            flow["death"]
            + flow["maturity"]
            + flow["surrender"]
            + flow["maintenance"]
            + flow["claim_expense"]
        )
        investment_component = flow["surrender"]
        service_expense = claims - investment_component
        revenue = service_expense + risk_release + csm_release
        service_result = revenue - service_expense
        rows.append(
            dict(
                step=step,
                policy_month=clock["policy_month"],
                in_force=flow["in_force"],
                discount_factor=factors[step],
                outgo=flows[step],
                fulfilment_cashflows=fcf[step],
                fulfilment_sum=summed[step],
                fulfilment_check=_check(abs(fcf[step] - summed[step]) < 0.05),
                fulfilment_unwind=fcf_unwind,
                risk_requirement=exposures[step],
                risk_charge=charges[step],
                risk_adjustment=risk_adjustment[step],
                risk_unwind=risk_unwind,
                risk_release=risk_release,
                risk_check=_check(
                    abs(
                        risk_adjustment[step - 1]
                        + risk_unwind
                        - risk_release
                        - risk_adjustment[step]
                    )
                    < 1e-6
                )
                if step
                else "n/a",
                benefit_measure=benefit[step],
                coverage_units=units[step],
                remaining_units_pv=remaining[step],
                release_fraction=release_fraction,
                opening_csm=opening_csm,
                variable_fee_change=vfa,
                csm_before_release=before_release,
                csm_release=csm_release,
                csm=csm,
                opening_loss=loss_open,
                loss=loss,
                remaining_coverage=lrc,
                claims_and_expenses=claims,
                investment_component=investment_component,
                claims_in_revenue=service_expense,
                revenue=revenue,
                service_expense=service_expense,
                service_result=service_result,
                service_check=_check(abs(service_result - risk_release - csm_release) < 1e-6)
                if step
                else "n/a",
                finance_expense=fcf_unwind + risk_unwind,
            )
        )
    first = rows[0]
    bucket = "remainder"
    if margin < 0:
        bucket = "onerous"
    elif policy.sum_assured > 0 and margin >= 0.01 * policy.sum_assured:
        bucket = "low_risk"
    return rows, dict(
        fulfilment_cashflows=fcf[0],
        discounted_sum=summed[0],
        risk_adjustment=risk_adjustment[0],
        recognition_margin=margin,
        csm=first["csm"],
        loss=first["loss"],
        remaining_coverage=first["remaining_coverage"],
        entity_share_pv=sum(
            row["shareholder_transfer"] * factor for row, factor in zip(cash, factors, strict=True)
        ),
        coverage_units=sum(units),
        total_csm_release=sum(row["csm_release"] for row in rows),
        day_one_check=_check(abs(first["remaining_coverage"] - first["loss"]) < 1)
        if policy.duration == 0
        else "n/a",
        mutual_exclusion_check=_check(
            all(row["csm"] <= 0.005 or row["loss"] <= 0.005 for row in rows)
        ),
        terminal_release_check=_check(rows[-1]["csm"] < 1),
        cohort=basis.valuation_year - (policy.duration + 11) // 12,
        bucket=bucket,
    )


def _bonus_position(policy, basis, options, maturity_clock, share):
    sa = policy.sum_assured
    asset_share, mc_asset_share = share["claim_point"], share["mc_claim_point"]
    vested = maturity_clock["be_vested"]
    terminal = maturity_clock["be_terminal_bonus"]
    payout = sa + vested + terminal
    mc_payout = sa + maturity_clock["mc_vested"] + maturity_clock["mc_terminal_bonus"]
    guarantee = sa + vested
    guarantee_cost = max(0, guarantee - asset_share)
    ratio = _ratio(payout, asset_share)
    terminal_rate = maturity_clock["be_terminal_rate"]
    years = maturity_clock["be_declaration_count"]
    # Invert the compound bonus at the projected asset share, holding that share fixed.
    supported_vesting = (options.payout_target * asset_share - sa) / (1 + terminal_rate)
    opening_guarantee = sa + policy.opening_bonus
    required_multiple = _ratio(sa + supported_vesting, opening_guarantee)
    supportable = required_multiple ** (1 / years) - 1 if years and required_multiple > 0 else None
    return dict(
        asset_share=asset_share,
        sum_assured=sa,
        vested=vested,
        terminal=terminal,
        payout=payout,
        payout_ratio=ratio,
        mc_asset_share=mc_asset_share,
        mc_payout=mc_payout,
        mc_payout_ratio=_ratio(mc_payout, mc_asset_share),
        target_check=_check(abs(ratio - options.payout_target) <= 0.15)
        if asset_share > 0
        else "n/a",
        guarantee=guarantee,
        guarantee_cost=guarantee_cost,
        smoothing_cost=payout - asset_share - guarantee_cost,
        guarantee_ratio=_ratio(guarantee_cost, asset_share),
        supportable_rate=supportable,
        be_rate=basis.be_bonus,
        reserving_rate=basis.reserving_bonus,
        mc_rate=basis.mc_bonus,
    )


def _reference_balances(policy, basis, clocks, assets):
    """Replay the observed cash movements with a constant after-tax accumulation."""
    growth = 1 + monthly_rate(basis.expected_return) * (1 - basis.tax_rate)
    balance = policy.opening_asset_share
    balances = [balance]
    for clock, asset in zip(clocks[1:], assets[1:], strict=True):
        movement = asset["before_return"] - asset["opening"]
        balance = (balance + movement) * growth if clock["covered"] and not clock["maturity"] else 0
        balances.append(balance)
    return balances


def _scheduled_actions(policy, basis, options, static, rate, project_schedule):
    """Anniversary re-projections over successively longer observed prefixes."""
    n = len(static)
    declarations = [rate] * n
    multipliers = [1.0] * n
    rule = options.bonus_rule
    response = options.lapse_response
    for month, clock in enumerate(static):
        if not clock["declaration"]:
            continue
        # Future values and exits cannot influence these schedules. The replay
        # uses full-term unit prices already computed on the static population.
        clocks, _, assets = project_schedule(month, declarations, multipliers)
        expected = _reference_balances(policy, basis, clocks, assets)[-1]
        opening_guarantee = policy.sum_assured + clocks[-1]["be_vested"]
        experience = (assets[-1]["closing"] - expected) / opening_guarantee
        target = rate + rule.sensitivity * experience
        last = declarations[month - 1]
        adjustment = sorted((-rule.max_cut, target - last, rule.max_rise))[1]
        rounded = floor(adjustment / rule.step + 0.5) * rule.step
        new_rate = min(rule.cap, max(rule.floor, last + rounded))
        declarations[month:] = [new_rate] * (n - month)
        if response is not None:
            change = rate - new_rate
            strength = response.cut_slope if change >= 0 else response.rise_slope
            multiplier = min(response.cap, max(response.floor, 1 + strength * change))
            multipliers[month + 1 :] = [multiplier] * (n - month - 1)
    return declarations, multipliers


def _with_actions(
    policy, basis, options, clocks, decrements, assets, rates, scales, premium, shocks
):
    gap, instalment, payable = premium
    unit_values = _unit_values(policy, basis, clocks, decrements, rates, scales)
    base = (
        basis.be_bonus
        if options.bonus_mode
        else (
            basis.declared_rate
            if options.declared_rate_override is None
            else options.declared_rate_override
        )
    )

    def replay(length, declarations, multipliers):
        replay_clocks = [row.copy() for row in clocks[:length]]
        _bonuses(policy, basis, options, replay_clocks, declarations)
        exits = _decrements(
            policy, basis, replay_clocks, gap, instalment, payable, shocks, multipliers
        )
        shares = _asset_shares(
            policy,
            basis,
            options,
            replay_clocks,
            exits,
            rates,
            scales,
            instalment,
            shocks,
            unit_values=unit_values,
            static_assets=assets,
        )
        return replay_clocks, exits, shares

    declarations, multipliers = _scheduled_actions(policy, basis, options, clocks, base, replay)
    dynamic_clocks, dynamic_exits, dynamic_assets = replay(len(clocks), declarations, multipliers)
    reference = _reference_balances(policy, basis, dynamic_clocks, dynamic_assets)
    growth = 1.0
    for month, (clock, asset, dec) in enumerate(
        zip(dynamic_clocks, dynamic_assets, dynamic_exits, strict=True)
    ):
        held = declarations[month]
        if clock["declaration"]:
            growth *= 1 + held
        difference = dynamic_assets[month - 1]["closing"] - reference[month - 1] if month else 0
        clock.update(
            declared_rate=held,
            experience=difference / (policy.sum_assured + clock["be_opening_bonus"]),
            dynamic_vested=(policy.sum_assured + policy.opening_bonus) * growth
            - policy.sum_assured,
        )
        dec["lapse_multiplier"] = multipliers[month]
        asset["expected_share"] = reference[month]
    return dynamic_clocks, dynamic_exits, dynamic_assets


def _core(policy, basis, options, horizon):
    shocks = _stress(basis, options.stress)
    factors, rates = _curves(basis, horizon, shocks[7] - shocks[8])
    clocks, gap, instalment, payable = _clocks(policy, basis, horizon)
    declared = _bonuses(policy, basis, options, clocks)
    decrements = _decrements(policy, basis, clocks, gap, instalment, payable, shocks)
    scales = [_surrender_scales(policy, basis, clock) for clock in clocks]
    assets = _asset_shares(
        policy, basis, options, clocks, decrements, rates, scales, instalment, shocks
    )
    static = {}
    if options.bonus_rule is not None:
        static = dict(bonus_static=clocks, decrements_static=decrements, asset_share_static=assets)
        static["paid_up_static"] = _paid_up(
            policy, basis, clocks, decrements, assets, instalment, payable, scales
        )
        static["surrender_static"] = _surrender(options, clocks, assets, scales)
        clocks, decrements, assets = _with_actions(
            policy,
            basis,
            options,
            clocks,
            decrements,
            assets,
            rates,
            scales,
            (gap, instalment, payable),
            shocks,
        )
    paid_up = _paid_up(policy, basis, clocks, decrements, assets, instalment, payable, scales)
    surrender = _surrender(options, clocks, assets, scales)
    cash = {
        name: _cashflows(
            policy,
            basis,
            options,
            name,
            clocks,
            static.get("decrements_static", decrements) if name == "mc" else decrements,
            assets,
            static.get("paid_up_static", paid_up) if name == "mc" else paid_up,
            surrender,
            instalment,
            factors[name],
            rates[name],
            shocks,
        )
        for name in BASES
    }
    sheets = dict(
        bonus=clocks,
        decrements=decrements,
        asset_share=assets,
        paid_up=paid_up,
        surrender=surrender,
        **static,
    )
    return sheets, cash, factors, rates, declared


def _risk_capital(policy, basis, options, horizon, be_base):
    if options.fixed_stress_liabilities is not None:
        liabilities = list(options.fixed_stress_liabilities)
    else:
        baseline = be_base
        if options.stress:
            unstressed = replace(options, stress=0)
            _, flows, *_ = _core(policy, basis, unstressed, horizon)
            baseline = flows["be"][0]["liability_per_policy"]
        liabilities = [baseline]
        for number in range(1, 10):
            stressed = replace(options, stress=number)
            _, flows, *_ = _core(policy, basis, stressed, horizon)
            liabilities.append(flows["be"][0]["liability_per_policy"])
    base, *stress_bels = liabilities
    increases = [max(0, liability - base) for liability in stress_bels]
    modules = [
        hypot(*increases[:2]),
        max(increases[2:4]),
        sum(increases[4:6]),
        increases[6],
        max(increases[7:9]),
    ]

    def diversified(scope):
        return sqrt(
            sum(
                modules[i] * modules[j] * basis.correlations[i][j]
                for i in range(scope)
                for j in range(scope)
            )
        )

    full = diversified(5)
    return dict(
        liabilities=liabilities,
        increases=increases,
        modules=modules,
        undiversified=sum(modules),
        diversified=full,
        diversification_benefit=sum(modules) - full,
        nonhedgeable=diversified(4),
        nonfinancial=diversified(3),
    )


_SCENARIO_RESULTS: dict[bytes, list[Row]] = {}


def _scenario_results(policy, basis, options, horizon, maturity):
    """The eight standard paths' results. They replace the caller's path and stress, so
    projections that differ only in those have the same ones, calculated once per process."""
    options = replace(options, fund_returns=None, inflation_additions=None, stress=0)
    key = pickle.dumps((policy, basis, options, horizon, maturity))
    if key not in _SCENARIO_RESULTS:
        _SCENARIO_RESULTS[key] = _standard_paths(policy, basis, options, horizon, maturity)
    return [dict(row) for row in _SCENARIO_RESULTS[key]]


def _standard_paths(policy, basis, options, horizon, maturity):
    scenarios = []
    for scenario in range(1, 9):
        run = scenario_options(basis, horizon, scenario, options)
        sheets, *_ = _core(policy, basis, run, horizon)
        position = _bonus_position(
            policy, basis, run, sheets["bonus"][maturity], sheets["asset_share"][maturity]
        )
        scenarios.append(
            dict(
                scenario=scenario,
                guarantee_cost=position["guarantee_cost"],
                smoothing_cost=position["smoothing_cost"],
                payout_ratio=position["payout_ratio"],
            )
        )
    return scenarios


def _valid(policy, basis):
    minimum_premium = (
        basis.minimum_annual_mode_premium
        if policy.premium_mode <= 2
        else basis.minimum_other_mode_premium
    )
    return all(
        (
            basis.entry_age_bounds[0] <= policy.entry_age <= basis.entry_age_bounds[1],
            policy.entry_age + policy.term_years <= basis.maximum_maturity_age,
            basis.term_bounds[0] <= policy.term_years <= basis.term_bounds[1],
            policy.payment_years <= policy.term_years,
            policy.sum_assured >= basis.minimum_sum_assured,
            policy.annual_premium >= minimum_premium,
        )
    )


def _headlines(policy, basis, core, book, bonus, declared, capital):
    reserve = core["reserve"]
    first = reserve[0]
    following = reserve[min(1, len(reserve) - 1)]
    opening = first["reserve_in_force"]
    interest = opening * following["monthly_rate"]
    outgo = -following["outgo"]
    closing = following["reserve_in_force"]
    floor = closing - opening - interest - outgo
    special = next((row["step"] for row in core["surrender"] if row["binding"] == "Special"), 0)
    return dict(
        reference=policy.reference,
        purpose=policy.purpose,
        female=policy.female,
        age=policy.entry_age,
        term=policy.term_years,
        sum_assured=policy.sum_assured,
        annual_premium=policy.annual_premium,
        duration=policy.duration,
        status=policy.status,
        valid=book["valid"],
        asset_share=policy.opening_asset_share,
        opening_bonus=policy.opening_bonus,
        guarantee=core["bonus"][0]["be_guarantee"],
        surrender=core["asset_share"][min(1, len(reserve) - 1)]["surrender_value"],
        reserve=first["reserve"],
        binding=first["binding"],
        raw_reserve=first["raw_reserve"],
        liability_be=book["liability_be"],
        opening_estate=core["par_fund"][0]["estate"],
        capital_held=book["capital_held"],
        declared_rate=declared,
        reserving_rate=basis.reserving_bonus,
        mc_rate=basis.mc_bonus,
        payout_ratio=bonus["payout_ratio"],
        guarantee_cost=bonus["guarantee_cost"],
        smoothing_cost=bonus["smoothing_cost"],
        crossover_step=special,
        surrender_floor_months=sum(row["binding"] == "SurrenderValue" for row in reserve),
        gpv_months=sum(row["binding"] == "GPV" for row in reserve),
        mcev=book["mcev"],
        vif=book["vif"],
        csm=book["csm"],
        loss=book["loss"],
        diversified_capital=capital["diversified"],
        reserve_movement_opening=opening,
        reserve_movement_interest=interest,
        reserve_movement_outgo=outgo,
        reserve_movement_floor=floor,
        reserve_movement_closing=closing,
        reserve_movement_check=_check(abs(closing - opening - interest - outgo - floor) < 0.01),
    )


def payout_ratio(policy: Policy, basis: Basis, options: RunOptions) -> float:
    """`project(...).bonus["payout_ratio"]` alone, without the stresses and scenarios."""
    maturity = 12 * policy.term_years - policy.duration
    horizon = maturity if options.observation_months is None else options.observation_months
    core, *_ = _core(policy, basis, options, horizon)
    clock, asset = core["bonus"][maturity], core["asset_share"][maturity]
    return _bonus_position(policy, basis, options, clock, asset)["payout_ratio"]


def project(policy: Policy, basis: Basis, options: RunOptions = DEFAULT_OPTIONS) -> Result:
    """Project one policy on the three bases and calculate stress and scenario results."""
    maturity = 12 * policy.term_years - policy.duration
    horizon = maturity if options.observation_months is None else options.observation_months
    if maturity < 0 or horizon < maturity:
        raise ValueError("the observation grid must include maturity")
    if options.fixed_stress_liabilities is not None and len(options.fixed_stress_liabilities) != 10:
        raise ValueError("fixed stress liabilities require the base plus nine stresses")
    if options.stress not in range(10):
        raise ValueError("stress must be in 0..9")
    if options.lapse_response is not None and options.bonus_rule is None:
        raise ValueError("a lapse response requires dynamic bonus declarations")
    for path in (options.fund_returns, options.inflation_additions):
        if path is not None and len(path) <= horizon:
            raise ValueError("monthly paths must cover the observation grid including month zero")
    core, cash, factors, rates, declared = _core(policy, basis, options, horizon)
    clocks, decrements, assets = (core[name] for name in ("bonus", "decrements", "asset_share"))
    reserve = _reserve(
        policy, basis, clocks, core.get("asset_share_static", assets), cash["reserving"]
    )
    fund = _fund(basis, clocks, decrements, assets, reserve, cash["be"], cash["reserving"], horizon)
    solvency = _solvency(basis, clocks, reserve, cash["be"], assets)
    driver = [(row["reserve"] + row["sum_at_risk"]) * row["in_force"] for row in solvency]
    mc_solvency = solvency
    if options.bonus_rule is not None:
        mc_solvency = [
            {**row, "held_in_force": row["held"] * flow["in_force"]}
            for row, flow in zip(solvency, cash["mc"], strict=True)
        ]
        driver = [
            (row["reserve"] + row["sum_at_risk"]) * flow["in_force"]
            for row, flow in zip(solvency, cash["mc"], strict=True)
        ]
    capital = _risk_capital(policy, basis, options, horizon, cash["be"][0]["liability_per_policy"])
    bonus = _bonus_position(policy, basis, options, clocks[maturity], assets[maturity])
    scenarios = _scenario_results(policy, basis, options, horizon, maturity)
    for key in ("guarantee_cost", "smoothing_cost"):
        costs = [scenario[key] for scenario in scenarios]
        bonus[f"{key}_mean"] = sum(costs) / len(costs)
        bonus[f"{key}_worst"] = max(costs)
    # The snapshot uses the undiscounted excess of scenario average over central.
    scenario_tvog = bonus["guarantee_cost_mean"] - scenarios[0]["guarantee_cost"]
    tvog = scenario_tvog if options.fixed_tvog is None else options.fixed_tvog
    mcev_rows, mcev = _mcev(
        policy,
        basis,
        cash["mc"],
        mc_solvency,
        factors["mc"],
        rates["mc"],
        driver,
        capital["nonhedgeable"],
        tvog,
    )
    # The workbook switch affects the attribution used by the scenario diagnostic.
    mcev["scenario_tvog"] = scenario_tvog
    mcev["shareholder_scenario_tvog"] = 0.0 if options.estate_on else scenario_tvog
    ifrs_rows, ifrs17 = _ifrs17(
        policy,
        basis,
        options,
        clocks,
        cash["be"],
        assets,
        factors["mc"],
        rates["mc"],
        driver,
        capital["nonfinancial"],
    )
    book = dict(
        reference=policy.reference,
        count=policy.count,
        valid=_valid(policy, basis),
        status=policy.status,
        age=policy.entry_age,
        term=policy.term_years,
        duration=policy.duration,
        sum_assured=policy.sum_assured,
        annual_premium=policy.annual_premium,
        reserve=reserve[0]["reserve"],
        raw_reserve=reserve[0]["raw_reserve"],
        surrender=assets[0]["surrender_value"],
        asset_share=assets[0]["closing"],
        liability_be=cash["be"][0]["liability_per_policy"],
        liability_mc=cash["mc"][0]["liability_per_policy"],
        solvency_margin=solvency[0]["requirement"],
        capital_held=solvency[0]["held"],
        traditional_vif=sum(row["discounted_profit"] for row in solvency),
        pvfp=mcev["pvfp"],
        friction=mcev["friction"],
        crnhr=mcev["crnhr"],
        tvog=tvog,
        vif=mcev["vif"],
        mcev=mcev["value"],
        fulfilment_cashflows=ifrs17["fulfilment_cashflows"],
        risk_adjustment=ifrs17["risk_adjustment"],
        recognition_margin=ifrs17["recognition_margin"],
        csm=ifrs17["csm"],
        loss=ifrs17["loss"],
        cohort=ifrs17["cohort"],
        bucket=ifrs17["bucket"],
        payout_ratio=bonus["payout_ratio"],
        guarantee_cost=bonus["guarantee_cost"],
    )
    core.update(
        reserve=reserve,
        bonus_cost=_bonus_cost(basis, clocks, assets),
        par_fund=fund,
        solvency=solvency,
        mcev=mcev_rows,
        ifrs17=ifrs_rows,
    )
    core.update((f"cashflows_{name}", rows) for name, rows in cash.items())
    monthly = {
        sheet: {column: [row[column] for row in rows] for column in rows[0]}
        for sheet, rows in core.items()
    }
    summary = _headlines(policy, basis, core, book, bonus, declared, capital)
    return Result(monthly, book, bonus, scenarios, capital, mcev, ifrs17, summary)


def group_inputs(results: Sequence[Result]) -> dict[tuple[int, str], Row]:
    """Aggregate valid records by cohort and bucket before applying the margin floor."""
    groups = {}
    for result in results:
        book = result.book
        if not book["valid"]:
            continue
        key = book["cohort"], book["bucket"]
        group = groups.setdefault(key, dict(count=0, recognition_margin=0.0))
        group["count"] += book["count"]
        group["recognition_margin"] += book["count"] * book["recognition_margin"]
    for group in groups.values():
        margin = group["recognition_margin"]
        group.update(csm=max(0, margin), loss=max(0, -margin))
    return groups
