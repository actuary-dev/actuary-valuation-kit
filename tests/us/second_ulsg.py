"""Independent ULSG calculations from the published product and VM-20 descriptions."""

import math
from collections.abc import Callable
from dataclasses import dataclass, replace

from tests.us.second_projection import Projection, _gross_premium_value
from tests.us.second_vm20 import (
    Cashflows,
    benefit_value,
    earned_rates,
    exclusion_ratio,
    inside_range,
    minimum_reserve,
    path_value,
    scenario_reserve,
    worst_average,
)

Rate = Callable[[int], float]


def _zero(_: int) -> float:
    return 0.0


def _one(_: int) -> float:
    return 1.0


def _instalment(frequency: int) -> float:
    return 1.0 / frequency


def _initial(_: float) -> float:
    return 0.0


@dataclass(frozen=True)
class Policy:
    policy_number: str
    face_amount: float
    issue_age: int
    policy_term: int
    guarantee_term: int
    premium_payment_term: int
    completed_months: int = 0
    death_benefit_option: str = "Level"
    planned_premium: float = 0.0
    premium_frequency: int = 12
    account_value: float = 0.0
    minimum_credited_rate: float = 0.0
    grace_months_elapsed: int = 0
    guarantee_account: float = 0.0
    guarantee_monthly_charge: float = 0.0
    mortality_rating: float = 1.0
    tax_factor: Rate = _one

    def __post_init__(self) -> None:
        if not 1 <= self.guarantee_term <= self.policy_term:
            raise ValueError("Guarantee term must be within the policy term")
        if not 0 <= self.premium_payment_term <= self.policy_term:
            raise ValueError("Premium payment term must be within the policy term")
        if not 0 <= self.completed_months <= 12 * self.policy_term:
            raise ValueError("Completed months must be within the policy term")
        if self.premium_frequency not in (1, 2, 3, 4, 6, 12):
            raise ValueError("Invalid premium frequency")
        if self.death_benefit_option not in ("Level", "Increasing"):
            raise ValueError("Invalid death benefit option")

    def age(self, month: int) -> int:
        return self.issue_age + (month - 1) // 12

    def risk(self, account: float, age: int) -> float:
        account = max(account, 0.0)
        benefit = self.death_benefit(account, age)
        # Avoid subtracting the account back out of an unchanged increasing benefit.
        if self.death_benefit_option == "Increasing" and benefit == self.face_amount + account:
            return self.face_amount
        return benefit - account

    def base(self, account: float) -> float:
        if self.death_benefit_option == "Increasing":
            return self.face_amount + account
        return max(self.face_amount, account)

    def death_benefit(self, account: float, age: int) -> float:
        return max(self.base(account), self.tax_factor(age) * account)


@dataclass(frozen=True)
class Parameters:
    premium_load: float = 0.0
    monthly_policy_fee: float = 0.0
    crediting_spread: float = 0.0
    crediting_floor_applies: bool = True
    grace_period_months: int = 2
    lapses_after_payment_term: bool = True
    maximum_premium_load: float = 0.0
    maximum_monthly_fee: float = 0.0
    guarantee_premium_load: float = 0.0
    guarantee_interest_rate: float = 0.0
    prudent_margin_mortality: float = 0.0
    prudent_margin_lapse: float = 0.0
    prudent_margin_guarantee_lapse: float = 0.0
    prudent_margin_expense: float = 0.0
    inflation: float = 0.0


@dataclass(frozen=True)
class Assumptions:
    """Pass the policy's class, channel and pattern as functions of age or policy year."""

    us_valuation_mortality: Rate
    statutory_rate: float
    guarantee_valuation_rate: float
    us_mortality: Rate = _zero
    coi_rates: Rate = _zero
    maximum_coi_rates: Rate = _zero
    guarantee_coi_rates: Rate = _zero
    surrender_rates: Rate = _zero
    guarantee_lapses: Rate = _zero
    surrender_charges: Rate = _zero
    premium_patterns: Rate = _one
    commissions: Rate = _zero
    premium_frequency_factors: Rate = _instalment
    initial_expense: Callable[[float], float] = _initial
    renewal_fixed: float = 0.0
    renewal_premium_share: float = 0.0
    claim_expense_share: float = 0.0


@dataclass(frozen=True)
class NetPremiumReserve:
    npr_with_guarantee: float
    npr_without_guarantee: float
    npr_guarantee_premium: float
    npr_contract_premium: float
    npr_guarantee_full: float
    npr_contract_need: float
    npr_guarantee_level: float
    npr_contract_funded: float
    npr_guarantee_funded: float
    npr_contract_ratio: float
    npr_funding_gap: float
    npr_lapse_rate: float
    npr_contract_benefits: float
    npr_guarantee_ratio: float
    npr_contract_net_premiums: float
    npr_guarantee_benefits: float
    npr_contract_allowance: float
    npr_guarantee_allowance: float
    npr_insurance_floor: float
    npr_cash_value: float
    npr_before_floors: float
    npr: float


def _first_sufficient(sufficient: Callable[[float], bool], high: float = 1.0) -> float:
    low = 0.0
    if sufficient(low):
        return low
    while not sufficient(high):
        high *= 2.0
        if not math.isfinite(high):
            raise ValueError("No finite upper bound for the required amount")
    while True:
        middle = low + (high - low) / 2
        if middle == low or middle == high:
            return high
        if sufficient(middle):
            high = middle
        else:
            low = middle


@dataclass(frozen=True)
class _AccountTerms:
    load: float
    fee: float
    coi: Rate
    annual_interest: float

    def run(
        self,
        policy: Policy,
        start: int,
        stop: int,
        opening: float,
        premium: float,
        payment_years: int,
        *,
        require_funding: bool = False,
        waive_shortfall: bool = False,
    ) -> list[float] | None:
        balance = opening
        growth = (1 + self.annual_interest) ** (1 / 12)
        closings = []
        for m in range(start, stop):
            if m % 12 == 0 and m < 12 * payment_years:
                balance += premium * (1 - self.load)
            balance -= self.fee
            age = policy.age(m + 1)
            rate = self.coi(age)
            if rate / 12 * (policy.tax_factor(age) - 1) >= 1:
                raise ValueError("The insurance charge needs a positive funding denominator")
            balance -= policy.risk(balance, age) * rate / 12
            if require_funding and balance < 0:
                return None
            if waive_shortfall:
                balance = max(0.0, balance)
            balance *= growth
            closings.append(balance)
        return closings

    def level_premium(self, policy: Policy, years: int, payment_years: int) -> float:
        # A zero-payment term has no premium to solve for.
        if payment_years == 0:
            return 0.0
        return _first_sufficient(
            lambda premium: (
                self.run(policy, 0, 12 * years, 0.0, premium, payment_years, require_funding=True)
                is not None
            )
        )

    def need(
        self, policy: Policy, month: int, years: int, premium: float, payment_years: int
    ) -> float:
        return _first_sufficient(
            lambda opening: (
                self.run(
                    policy,
                    month,
                    12 * years,
                    opening,
                    premium,
                    payment_years,
                    require_funding=True,
                )
                is not None
            )
        )


@dataclass(frozen=True)
class _Values:
    """Opening survivors, discounted deaths by month, and discounted maturity lives."""

    due: list[float]
    deaths: list[float]
    maturity: float

    def benefits(self, amounts: list[float], maturity: float = 0.0) -> float:
        return (
            math.fsum(weight * amount for weight, amount in zip(self.deaths, amounts, strict=True))
            + self.maturity * maturity
        )


def _values(q: list[float], start: int, end: int, interest: float, lapse: float) -> _Values:
    if start >= end:
        return _Values([], [], 0.0)
    # Start the survivor list at the preceding anniversary and scale it at valuation.
    first = start - start % 12
    survivors = [1.0]
    deaths = []
    for m in range(first, end):
        annual_deaths = survivors[m - first - m % 12] * q[m // 12]
        death = annual_deaths / 12
        deaths.append(death)
        if m % 12 == 11:
            survivors.append((survivors[m - first - 11] - annual_deaths) * (1 - lapse))
        else:
            survivors.append(survivors[m - first - m % 12] - death * (m % 12 + 1))
    opening = survivors[start - first]
    log_month = math.log1p(interest) / 12
    monthly_death_discount = -math.expm1(-log_month) / log_month if log_month else 1.0
    due = []
    death_weights = []
    for m in range(start, end):
        discount = math.exp(-(m - start) * log_month) / opening
        due.append(discount * survivors[m - first])
        death_weights.append(discount * deaths[m - first] * monthly_death_discount)
    maturity = 0.0
    if end > start:
        maturity = survivors[-1] / opening * math.exp(-(end - start) * log_month)
    return _Values(due, death_weights, maturity)


def _annuity(values: _Values, start: int, payment_years: int) -> float:
    first_due = (-start) % 12
    return math.fsum(values.due[first_due : max(0, 12 * payment_years - start) : 12])


def _allowance(
    q: list[float],
    start: int,
    years: int,
    interest: float,
    lapse: float,
    payment_years: int,
    premium: float,
    ratio: float,
    face: float,
    issue_annuity: float,
    future_annuity: float,
) -> float:
    if not future_annuity or not issue_annuity:
        return 0.0
    anniversary = (start + 11) // 12
    extra = []
    for w in range(1, min(anniversary - 1, 4) + 1):
        values = _values(q, 12 * w, 12 * years, interest, lapse)
        extra.append(1 / _annuity(values, 12 * w, payment_years))
    return (
        ratio
        * future_annuity
        * ((premium + 0.0025 * face) / issue_annuity + 0.10 * premium * math.fsum(extra))
    )


def net_premium_reserve(
    policy: Policy, assumptions: Assumptions, parameters: Parameters
) -> NetPremiumReserve:
    """Bisect forward accounts for premiums and funding; value deaths from a survivor list."""
    p, a, settings = policy, assumptions, parameters
    d = p.completed_months
    end, guarantee_end = 12 * p.policy_term, 12 * p.guarantee_term
    term = p.premium_payment_term
    guarantee_pay = min(term, p.guarantee_term)
    q = [
        min(1.0, p.mortality_rating * a.us_valuation_mortality(p.issue_age + k))
        for k in range(p.policy_term)
    ]
    contract = _AccountTerms(
        settings.maximum_premium_load,
        settings.maximum_monthly_fee,
        a.maximum_coi_rates,
        p.minimum_credited_rate,
    )
    guarantee = _AccountTerms(
        settings.guarantee_premium_load,
        p.guarantee_monthly_charge,
        a.guarantee_coi_rates,
        settings.guarantee_interest_rate,
    )

    g2 = contract.level_premium(p, p.policy_term, term)
    need = contract.need(p, d, p.policy_term, g2, term)
    funded2 = min(p.account_value / need, 1.0) if need else 1.0
    issue2 = _values(q, 0, end, a.statutory_rate, 0.0)
    future2 = _values(q, d, end, a.statutory_rate, 0.0)
    annuity2 = _annuity(issue2, 0, term)
    later2 = _annuity(future2, d, term)
    issue_accounts = contract.run(p, 0, end, 0.0, g2, term, waive_shortfall=True)
    future_accounts = contract.run(p, d, end, max(p.account_value, need), g2, term)
    assert issue_accounts is not None and future_accounts is not None
    issue_benefits2 = issue2.benefits(
        [p.death_benefit(b, p.age(m)) for m, b in enumerate(issue_accounts, 1)],
        max(0.0, issue_accounts[-1]),
    )
    benefits2 = future2.benefits(
        [p.death_benefit(b, p.age(m)) for m, b in enumerate(future_accounts, d + 1)],
        max(0.0, future_accounts[-1]) if future_accounts else 0.0,
    )
    ratio2 = issue_benefits2 / (g2 * annuity2) if g2 and annuity2 else 0.0
    net_premiums = ratio2 * g2 * later2
    allowance2 = _allowance(
        q,
        d,
        p.policy_term,
        a.statutory_rate,
        0.0,
        term,
        g2,
        ratio2,
        p.face_amount,
        annuity2,
        later2,
    )
    without = funded2 * (benefits2 - net_premiums - allowance2)

    g = guarantee.level_premium(p, p.guarantee_term, guarantee_pay)
    full = guarantee.need(p, d, p.guarantee_term, 0.0, 0)
    level_accounts = guarantee.run(p, 0, min(d, guarantee_end), 0.0, g, guarantee_pay)
    assert level_accounts is not None
    level = level_accounts[-1] if level_accounts else 0.0
    if full > level:
        gap = min(1.0, max(0.0, (full - p.guarantee_account) / (full - level)))
    else:
        gap = float(full - p.guarantee_account >= 0.005)
    lapse = 0.01 * gap + 0.005 * (1 - gap) * funded2
    funded = min(p.guarantee_account / full, 1.0) if full else 1.0
    issue = _values(q, 0, guarantee_end, a.guarantee_valuation_rate, 0.01)
    future = _values(q, d, guarantee_end, a.guarantee_valuation_rate, lapse)
    expense = _values(q, d, guarantee_end, a.guarantee_valuation_rate, 0.01)
    annuity = _annuity(issue, 0, guarantee_pay)

    def guarantee_benefits(weights: _Values, start: int, opening: float) -> float:
        face_value = p.face_amount * math.fsum(weights.deaths)
        if p.tax_factor is _one:
            return face_value
        balances = contract.run(
            p, start, guarantee_end, opening, g, guarantee_pay, waive_shortfall=True
        )
        assert balances is not None
        extra = [
            p.death_benefit(b, p.age(m)) - p.base(b) for m, b in enumerate(balances, start + 1)
        ]
        return face_value + weights.benefits(extra)

    ratio = guarantee_benefits(issue, 0, 0.0) / (g * annuity) if g and annuity else 0.0
    benefits = guarantee_benefits(future, d, p.account_value)
    allowance = _allowance(
        q,
        d,
        p.guarantee_term,
        a.guarantee_valuation_rate,
        0.01,
        guarantee_pay,
        g,
        ratio,
        p.face_amount,
        annuity,
        _annuity(expense, d, guarantee_pay),
    )
    with_guarantee = funded * benefits - allowance

    insurance_floor = q[d // 12] * p.risk(p.account_value, p.age(d + 1)) / 12 if d < end else 0.0
    cash_value = p.account_value * (1 - a.surrender_charges(max(1, (d + 11) // 12)))
    before_floors = max(with_guarantee, without) if d < guarantee_end else without
    return NetPremiumReserve(
        with_guarantee,
        without,
        g,
        g2,
        full,
        need,
        level,
        funded2,
        funded,
        ratio2,
        gap,
        lapse,
        benefits2,
        ratio,
        net_premiums,
        benefits,
        allowance2,
        allowance,
        insurance_floor,
        cash_value,
        before_floors,
        max(0.0, before_floors, insurance_floor, cash_value),
    )


@dataclass(frozen=True)
class ContractMonth:
    policy_month: int
    opening_account: float
    premium: float
    premium_load: float
    policy_fee: float
    net_amount_at_risk: float
    coi_rate: float
    coi_charge: float
    charges_due: float
    charges_paid: float
    charge_shortfall: float
    before_credit: float
    declared_rate: float
    credited_rate: float
    monthly_crediting_rate: float
    floor_binds: bool
    floor_credit: float
    interest: float
    closing_account: float
    opening_guarantee_account: float
    guarantee_premium_load: float
    guarantee_monthly_charge: float
    guarantee_net_amount_at_risk: float
    guarantee_coi_rate: float
    guarantee_coi_charge: float
    guarantee_before_credit: float
    guarantee_interest: float
    closing_guarantee_account: float
    guarantee_holds: bool
    grace_months: int
    death_benefit: float
    surrender_charge: float
    surrender_value: float


@dataclass(frozen=True)
class BasisMonth:
    lives_start: float
    mortality_rate: float
    surrender_rate: float
    deaths: float
    surrenders: float
    depletion_lapses: float
    maturities: float
    lives_end: float
    premiums: float
    commissions: float
    initial_expense: float
    renewal_expenses: float
    death_benefits: float
    surrender_benefits: float
    maturity_benefits: float
    claim_expenses: float
    start_outgo: float
    end_outgo: float
    opening_account_in_force: float
    charges_paid_in_force: float
    interest_in_force: float
    floor_credit_in_force: float
    account_released: float
    closing_account_in_force: float

    @property
    def benefits(self) -> float:
        return self.death_benefits + self.surrender_benefits + self.maturity_benefits


@dataclass(frozen=True)
class ProjectedMonth:
    contract: ContractMonth
    reserving: BasisMonth
    be: BasisMonth


@dataclass(frozen=True)
class _Credits:
    declared: float
    annual: float
    monthly: float
    unfloored: float
    floor_binds: bool


def _credits(policy: Policy, settings: Parameters, annual_return: float) -> _Credits:
    declared = annual_return - settings.crediting_spread
    annual = declared
    if settings.crediting_floor_applies:
        annual = max(annual, policy.minimum_credited_rate)
    floor_binds = annual > declared
    annual = max(annual, -0.99)
    return _Credits(
        declared,
        annual,
        (1 + annual) ** (1 / 12) - 1,
        (1 + max(declared, -0.99)) ** (1 / 12) - 1,
        floor_binds,
    )


def _contract_month(
    p: Policy,
    a: Assumptions,
    settings: Parameters,
    month: int,
    annual_return: float,
    account: float,
    guarantee: float,
    grace: int,
) -> ContractMonth:
    k = (month - 1) // 12 + 1
    age = p.age(month)
    premium = 0.0
    if k <= p.premium_payment_term and (month - 1) % (12 // p.premium_frequency) == 0:
        premium = (
            p.planned_premium
            * a.premium_frequency_factors(p.premium_frequency)
            * a.premium_patterns(k)
        )
    load = premium * settings.premium_load
    fee = settings.monthly_policy_fee
    risk = p.risk(account + premium - load - fee, age)
    coi_rate = a.coi_rates(age)
    coi = risk * coi_rate / 12
    due = load + fee + coi
    paid = min(account + premium, due)
    shortfall = due - paid
    before_credit = account + premium - paid
    credit = _credits(p, settings, annual_return)
    interest = before_credit * credit.monthly
    closing = before_credit + interest

    guarantee_load = premium * settings.guarantee_premium_load
    guarantee_fee = p.guarantee_monthly_charge
    after_fee = guarantee + premium - guarantee_load - guarantee_fee
    guarantee_risk = p.risk(after_fee, age)
    guarantee_coi_rate = a.guarantee_coi_rates(age)
    guarantee_coi = guarantee_risk * guarantee_coi_rate / 12
    guarantee_before_credit = after_fee - guarantee_coi
    guarantee_interest = guarantee_before_credit * (
        (1 + settings.guarantee_interest_rate) ** (1 / 12) - 1
    )
    holds = month <= 12 * p.guarantee_term and guarantee_before_credit > -0.005
    grace = grace + 1 if shortfall > 0 and not holds else 0
    surrender_charge = closing * a.surrender_charges(k)
    return ContractMonth(
        month,
        account,
        premium,
        load,
        fee,
        risk,
        coi_rate,
        coi,
        due,
        paid,
        shortfall,
        before_credit,
        credit.declared,
        credit.annual,
        credit.monthly,
        credit.floor_binds,
        before_credit * (credit.monthly - credit.unfloored),
        interest,
        closing,
        guarantee,
        guarantee_load,
        guarantee_fee,
        guarantee_risk,
        guarantee_coi_rate,
        guarantee_coi,
        guarantee_before_credit,
        guarantee_interest,
        guarantee_before_credit + guarantee_interest,
        holds,
        grace,
        p.death_benefit(closing, age),
        surrender_charge,
        closing - surrender_charge,
    )


def _monthly_probability(yearly: float) -> float:
    return 1 - (1 - min(1.0, yearly)) ** (1 / 12)


def _basis_month(
    p: Policy,
    a: Assumptions,
    settings: Parameters,
    contract: ContractMonth,
    lives: float,
    t: int,
    *,
    reserving: bool,
) -> BasisMonth:
    month = contract.policy_month
    k = (month - 1) // 12 + 1
    q = a.us_mortality(p.age(month)) * p.mortality_rating
    if reserving:
        q *= 1 + settings.prudent_margin_mortality
    q = _monthly_probability(q)
    guaranteed_lapse = contract.guarantee_holds and contract.surrender_value == 0
    if guaranteed_lapse:
        lapse = a.guarantee_lapses(k)
        margin = settings.prudent_margin_guarantee_lapse
    else:
        lapse = a.surrender_rates(k)
        margin = settings.prudent_margin_lapse
    if reserving:
        lapse *= 1 + margin
    lapse = _monthly_probability(lapse)

    deaths = lives * q
    survivors = lives - deaths
    surrenders = depletion = maturities = 0.0
    if month == 12 * p.policy_term:
        maturities = survivors
    elif contract.grace_months >= settings.grace_period_months:
        depletion = survivors
    elif settings.lapses_after_payment_term or k <= p.premium_payment_term:
        surrenders = survivors * lapse

    premiums = lives * contract.premium
    commissions = premiums * a.commissions(k)
    initial = renewal = 0.0
    if month == 1:
        initial = lives * a.initial_expense(p.face_amount)
    elif k >= 2:
        renewal = lives * a.renewal_fixed / 12 * (1 + settings.inflation) ** (t / 12)
        renewal += a.renewal_premium_share * premiums
        if reserving:
            renewal *= 1 + settings.prudent_margin_expense
    death = deaths * contract.death_benefit
    surrender = surrenders * contract.surrender_value
    maturity = maturities * contract.closing_account
    claim = (death + maturity) * a.claim_expense_share
    lives_end = survivors - surrenders - depletion - maturities
    return BasisMonth(
        lives,
        q,
        lapse,
        deaths,
        surrenders,
        depletion,
        maturities,
        lives_end,
        premiums,
        commissions,
        initial,
        renewal,
        death,
        surrender,
        maturity,
        claim,
        commissions + initial + renewal - premiums,
        death + surrender + maturity + claim,
        lives * contract.opening_account,
        lives * contract.charges_paid,
        lives * contract.interest,
        lives * contract.floor_credit,
        (deaths + surrenders + depletion + maturities) * contract.closing_account,
        lives_end * contract.closing_account,
    )


def _contract_path(
    policy: Policy, assumptions: Assumptions, parameters: Parameters, annual_returns: list[float]
) -> list[ContractMonth]:
    p = policy
    account, guarantee, grace = p.account_value, p.guarantee_account, p.grace_months_elapsed
    result = []
    for t, month in enumerate(range(p.completed_months + 1, 12 * p.policy_term + 1)):
        row = _contract_month(
            p, assumptions, parameters, month, annual_returns[t], account, guarantee, grace
        )
        result.append(row)
        account, guarantee, grace = (
            row.closing_account,
            row.closing_guarantee_account,
            row.grace_months,
        )
    return result


def _basis_path(
    policy: Policy,
    assumptions: Assumptions,
    parameters: Parameters,
    path: list[ContractMonth],
    *,
    reserving: bool,
) -> list[BasisMonth]:
    lives = 1.0
    result = []
    for t, contract in enumerate(path):
        row = _basis_month(policy, assumptions, parameters, contract, lives, t, reserving=reserving)
        result.append(row)
        lives = row.lives_end
    return result


def project(
    policy: Policy, assumptions: Assumptions, parameters: Parameters, monthly_returns: list[float]
) -> list[ProjectedMonth]:
    """Project both bases from returns indexed from the first month after valuation."""
    annual_returns = [(1 + rate) ** 12 - 1 for rate in monthly_returns]
    contract = _contract_path(policy, assumptions, parameters, annual_returns)
    reserving = _basis_path(policy, assumptions, parameters, contract, reserving=True)
    be = _basis_path(policy, assumptions, parameters, contract, reserving=False)
    return [ProjectedMonth(c, r, b) for c, r, b in zip(contract, reserving, be, strict=True)]


def gross_premium_value(months: list[BasisMonth], monthly_returns: list[float]) -> float:
    """Value one basis using its monthly investment returns (VROI or ROI)."""
    growth = [1 + monthly_returns[t] for t in range(len(months))]
    projection = Projection(
        premiums=[row.premiums for row in months],
        commissions=[row.commissions for row in months],
        initial_expense=[row.initial_expense for row in months],
        renewal_expenses=[row.renewal_expenses for row in months],
        death_benefits=[row.death_benefits for row in months],
        surrender_benefits=[row.surrender_benefits for row in months],
        maturity_benefits=[row.maturity_benefits for row in months],
        claim_expenses=[row.claim_expenses for row in months],
        net_outgo=[
            row.start_outgo * g + row.end_outgo for row, g in zip(months, growth, strict=True)
        ],
    )
    return _gross_premium_value(projection, growth)


@dataclass(frozen=True)
class BookPolicy:
    policy: Policy
    assumptions: Assumptions
    parameters: Parameters


@dataclass(frozen=True)
class Scenario:
    """The Treasury coupon yields have index zero at the valuation date."""

    coupon_1: list[float]
    coupon_n: list[float]


@dataclass(frozen=True)
class ReserveParameters:
    starting_yield: float
    asset_term_years: int
    reinvestment_spread: float
    alternative_spread: float | None = None
    starting_assets: float | None = None
    interest_maintenance_reserve: float = 0.0
    additional_amount: float = 0.0
    exclude_deterministic_reserve: bool = False
    hedging_programme: bool = False


@dataclass(frozen=True)
class ScenarioProjection:
    cashflows: Cashflows
    rates: list[float]
    alternative_rates: list[float] | None
    coupon_1: list[float]


@dataclass(frozen=True)
class SpreadReserve:
    starting_assets: float
    scenario_reserves: dict[int, float]
    worst_average: float
    reserve: float
    inside_range: bool


@dataclass(frozen=True)
class BookReserve:
    policy_npr: dict[str, NetPremiumReserve]
    npr: float
    exclusion_scenarios: dict[int, ScenarioProjection]
    stochastic_scenarios: dict[int, ScenarioProjection]
    exclusion_values: dict[int, float]
    baseline_benefits: float
    exclusion_ratio: float | None
    passes_exclusion: bool
    deterministic_primary: float
    deterministic_alternative: float | None
    deterministic: float
    stochastic_primary: SpreadReserve | None
    stochastic_alternative: SpreadReserve | None
    stochastic: float | None
    minimum_reserve: float | None
    policy_shares: dict[str, float] | None


def project_book(
    policies: list[BookPolicy], scenario: Scenario, settings: ReserveParameters
) -> ScenarioProjection:
    months = max(
        (12 * item.policy.policy_term - item.policy.completed_months for item in policies),
        default=0,
    )
    horizon = 12 * ((months + 11) // 12)
    rates = earned_rates(
        scenario.coupon_n,
        settings.starting_yield,
        settings.asset_term_years,
        settings.reinvestment_spread,
        horizon,
    )
    alternative = None
    if settings.alternative_spread is not None:
        alternative = earned_rates(
            scenario.coupon_n,
            settings.starting_yield,
            settings.asset_term_years,
            settings.alternative_spread,
            horizon,
        )
    rows = []
    for item in policies:
        parameters = replace(item.parameters, crediting_floor_applies=True)
        path = _contract_path(item.policy, item.assumptions, parameters, rates)
        rows.append(_basis_path(item.policy, item.assumptions, parameters, path, reserving=True))
    start, end, benefits = [], [], []
    for t in range(months):
        active = [policy_rows[t] for policy_rows in rows if t < len(policy_rows)]
        start.append(math.fsum(row.start_outgo for row in active))
        end.append(math.fsum(row.end_outgo for row in active))
        benefits.append(math.fsum(row.benefits for row in active))
    return ScenarioProjection(
        Cashflows(start, end, benefits), rates, alternative, scenario.coupon_1
    )


def _stochastic(
    scenarios: dict[int, ScenarioProjection],
    settings: ReserveParameters,
    npr: float,
    *,
    alternative: bool,
) -> SpreadReserve:
    inputs = {}
    for key, scenario in scenarios.items():
        rates = scenario.alternative_rates if alternative else scenario.rates
        assert rates is not None
        cf = scenario.cashflows
        last = len(cf.start)
        while last and cf.start[last - 1] == cf.end[last - 1] == 0:
            last -= 1
        inputs[key] = Cashflows(cf.start[:last], cf.end[:last], cf.benefits[:last]), rates

    def reserves(assets: float) -> dict[int, float]:
        return {
            key: scenario_reserve(cf, rates, scenarios[key].coupon_1, assets)
            for key, (cf, rates) in inputs.items()
        }

    assets = settings.starting_assets
    if assets is None:
        assets = _first_sufficient(
            lambda x: worst_average(list(reserves(x).values())) <= x, max(1.0, npr)
        )
    individual = reserves(assets)
    tail = worst_average(list(individual.values()))
    imr = settings.interest_maintenance_reserve
    reserve = tail + settings.additional_amount - imr
    return SpreadReserve(
        assets, individual, tail, reserve, inside_range(assets - imr, reserve, npr)
    )


def book_reserve(
    policies: list[BookPolicy],
    exclusion_scenarios: dict[int, Scenario],
    parameters: ReserveParameters,
    stochastic_scenarios: dict[int, Scenario] | None = None,
) -> BookReserve:
    if parameters.exclude_deterministic_reserve:
        raise ValueError("Universal life always includes the deterministic reserve")
    policy_npr = {
        item.policy.policy_number: net_premium_reserve(
            item.policy, item.assumptions, item.parameters
        )
        for item in policies
    }
    if len(policy_npr) != len(policies):
        raise ValueError("Policy numbers must be unique")
    npr = math.fsum(reserve.npr for reserve in policy_npr.values())
    exclusion = {
        key: project_book(policies, scenario, parameters)
        for key, scenario in exclusion_scenarios.items()
    }
    stochastic = (
        {}
        if stochastic_scenarios is None
        else {
            key: project_book(policies, scenario, parameters)
            for key, scenario in stochastic_scenarios.items()
        }
    )
    imr = parameters.interest_maintenance_reserve
    values = {
        key: path_value(scenario.cashflows, scenario.rates) for key, scenario in exclusion.items()
    }
    baseline = exclusion[9]
    benefits = benefit_value(baseline.cashflows, baseline.rates)
    ratio = exclusion_ratio(values, benefits)
    passes = ratio is not None and ratio < 0.06 and not parameters.hedging_programme
    primary_dr = values[12] - imr
    scenario_12 = exclusion[12]
    alt_dr = None
    if scenario_12.alternative_rates is not None:
        alt_dr = path_value(scenario_12.cashflows, scenario_12.alternative_rates) - imr
    dr = max(primary_dr, alt_dr) if alt_dr is not None else primary_dr

    primary_sr = alt_sr = None
    sr = total = None
    if stochastic_scenarios is not None:
        primary_sr = _stochastic(stochastic, parameters, npr, alternative=False)
        sr = primary_sr.reserve
        if alt_dr is not None:
            alt_sr = _stochastic(stochastic, parameters, npr, alternative=True)
            sr = max(sr, alt_sr.reserve)
        if parameters.starting_assets is not None or (
            primary_sr.inside_range and (alt_sr is None or alt_sr.inside_range)
        ):
            total = minimum_reserve(npr, 0.0, dr, sr, False)
    elif passes:
        total = minimum_reserve(npr, 0.0, dr, None, False)

    shares = None
    if total is not None and npr > 0:
        shares = {number: total * (reserve.npr / npr) for number, reserve in policy_npr.items()}
    return BookReserve(
        policy_npr,
        npr,
        exclusion,
        stochastic,
        {k: v - imr for k, v in values.items()},
        benefits,
        ratio,
        passes,
        primary_dr,
        alt_dr,
        dr,
        primary_sr,
        alt_sr,
        sr,
        total,
        shares,
    )
