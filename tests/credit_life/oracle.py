"""An independent credit life calculator in plain Python (standard library only).

It reads the run's CSV inputs itself and follows one loan month by month: the outstanding
loan, the people still insured, the cash flows, and then the reserves from the last month
back to the valuation date. It shares no code with the engine and knows nothing about shocks.
"""

import csv
import math
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from pathlib import Path

FEMALE = {"F", "Female"}
SMOKER = {"S", "Smoker"}
ITEMS = (
    "premiums",
    "commissions",
    "initial_expense",
    "renewal_expenses",
    "claim_expenses",
    "death_benefits",
    "surrender_benefits",
    "interest_on_cashflows",
    "net_cashflows",
    "sv",
    "reins_sum_assured",
    "reins_premiums",
    "reins_recoveries",
)


def _rows(path: Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


class Rates(dict[tuple[int, str], float]):
    """Rates by age or year and column."""

    @cached_property
    def ends(self) -> dict[str, tuple[int, int]]:
        """Each column's first and last row."""
        rows: dict[str, list[int]] = {}
        for number, name in self:
            rows.setdefault(name, []).append(number)
        return {name: (min(numbers), max(numbers)) for name, numbers in rows.items()}


def _lookup(table: Rates, row: int, column: str) -> float:
    """A rate by age or year; the first and last rows also serve what lies outside."""
    first, last = table.ends[column]
    return table[(min(max(row, first), last), column)]


@dataclass(frozen=True)
class Basis:
    mortality: Rates
    ceded: Rates
    loading: Rates
    lapse: Rates
    commission: Rates
    curves: Rates
    initial: dict[str, list[float]]  # sa, of_prem, fixed, of_sa by band
    renewal: dict[str, float]
    parameters: dict[str, float]

    @classmethod
    def read(cls, folder: Path) -> "Basis":
        def table(name: str, row: str, column: str) -> Rates:
            rows = _rows(folder / name)
            return Rates({(int(r[row]), r[column]): float(r["value"]) for r in rows})

        expenses = _rows(folder / "expenses_credit_life.csv")
        initial: dict[str, list[float]] = {}
        for r in expenses:
            if r["section"] == "initial":
                initial.setdefault(r["field"], []).append(float(r["value"]))
        return cls(
            table("mortality.csv", "age", "field"),
            table("reinsurance_mortality_credit_life.csv", "age", "field"),
            table("mortality_loadings_credit_life.csv", "age", "field"),
            table("lapse_rates_credit_life.csv", "year", "channel"),
            table("commissions_credit_life.csv", "year", "channel"),
            table("interest_rates.csv", "year", "field"),
            initial,
            {r["field"]: float(r["value"]) for r in expenses if r["section"] == "renewal"},
            {
                r["parameter"]: float(r["value"])
                for r in _rows(folder / "product_parameters.csv")
                if r["product"] == "CREDIT_LIFE"
            },
        )

    def monthly_curves(self, months: int) -> dict[str, list[float]]:
        """The expected return and the market curve, month by month."""
        return {
            name: [
                (1 + self.curves[((t - 1) // 12 + 1, name)]) ** (1 / 12) - 1 if t else 0.0
                for t in range(months)
            ]
            for name in ("roi", "reference_forward_rates")
        }

    def initial_rate(self, field: str, cover: float) -> float:
        """A straight line between two bands, level outside them."""
        bands, values = self.initial["sa"], self.initial[field]
        if cover <= bands[0]:
            return values[0]
        for i in range(1, len(bands)):
            if cover <= bands[i]:
                share = (cover - bands[i - 1]) / (bands[i] - bands[i - 1])
                return values[i - 1] + share * (values[i] - values[i - 1])
        return values[-1]


@dataclass(frozen=True)
class Policy:
    number: str
    duration: int  # policy months at the valuation date, the valuation month included
    age: int
    months: int
    loan: float
    instalment: float
    premium: float
    rate: float
    holiday: int
    accrue: bool
    reducing: bool
    loaded_table: bool
    channel: str
    sex: str
    smoker: bool

    @classmethod
    def read_all(cls, path: Path, valuation: date) -> list["Policy"]:
        policies = []
        for r in _rows(path):
            start = date.fromisoformat(r["Policy start date"])
            policies.append(
                cls(
                    r["Policy ID"],
                    (valuation.year - start.year) * 12 + valuation.month - start.month + 1,
                    int(r["Age at Policy Start"]),
                    int(float(r["Policy Term (Years)"]) * 12),
                    float(r["Loan Amount"]),
                    float(r["EMI amount"]),
                    float(r["Premium"]),
                    float(r["Interest Rate"]),
                    int(r["Moratorium Period (months)"]),
                    r["Interest Accrue"] == "1",
                    r["Reducing SA"] == "1",
                    r["Mortality Table Loading Flag"] == "1",
                    r["Distribution Channel"],
                    "female" if r["Gender"] in FEMALE else "male",
                    r["Smoker"] in SMOKER,
                )
            )
        return policies

    def balance(self, month: int) -> float:
        """The insured loan after `month` policy months. Repayment starts in the month the
        payment holiday names, or in the first month."""
        if not self.reducing:
            return self.loan
        known = self._balances
        for m in range(len(known), month + 1):
            interest = known[-1] * self.rate / 12 if self.accrue else 0.0
            paid = self.instalment if m >= self.holiday else 0
            known.append(max(known[-1] + interest - paid, 0.0))
        return known[max(month, 0)]

    @cached_property
    def _balances(self) -> list[float]:
        """The loan after each month so far worked out, from the start."""
        return [self.loan]


def project(policy: Policy, basis: Basis, months: int) -> dict[str, dict[str, list[float]]]:
    """Monthly values on both bases. The best estimate needs the reserving reserve, because
    the cession of a month is set by the reserve held at the end of the month before."""
    reserving = _cashflows(policy, basis, months, "re", None)
    _reserves(policy, basis, reserving)
    best = _cashflows(policy, basis, months, "be", reserving["ceding"])
    held = [
        reserve * (end + matured)
        for reserve, end, matured in zip(
            reserving["net_reserve_pp"], best["lives_end"], best["maturities"], strict=True
        )
    ]
    # A loan in force brings its reserve. One that starts later sets it up in month 1.
    opening = reserving["opening"][0] * (best["lives_end"][0] + best["maturities"][0])
    best["be_reserves"] = [opening if policy.duration > 0 else 0.0, *held[1:]]
    return {"reserving": reserving, "BE": best}


def _monthly(annual: float) -> float:
    return 1 - (1 - annual) ** (1 / 12)


def _cashflows(
    policy: Policy, basis: Basis, months: int, name: str, ceding: list[float] | None
) -> dict[str, list[float]]:
    p = basis.parameters
    reserving = name == "re"
    curve = "vroi" if reserving else "roi"
    margin = {
        risk: p[f"prudent_margin_{risk}"] if reserving else 0.0 for risk in ("lapse", "expense")
    }
    loading = f"{name}_{'f' if policy.sex == 'female' else 'm'}_{'s' if policy.smoker else 'ns'}"
    opening = policy.balance(policy.duration)
    out: dict[str, list[float]] = {}
    lives = 1.0
    for t in range(months):
        month = policy.duration + t
        year, age = (month - 1) // 12 + 1, policy.age + (month - 1) // 12
        started = month > 0
        # Rates. The flat rate is prescribed for each basis and takes no loading.
        if policy.loaded_table:
            table = min(max(_lookup(basis.mortality, age, policy.sex), 0.0), 1.0)
            death = min(table * _lookup(basis.loading, age, loading), 1.0)
        else:
            death = p["flat_mortality_reserving" if reserving else "flat_mortality_be"]
        q = _monthly(death) if t > 0 and started else 0.0
        leaving = _lookup(basis.lapse, year, policy.channel) * (1 + margin["lapse"])
        may_lapse = p["lapses_after_payment_term"] == 1 or month <= 1
        w = _monthly(leaving) if t > 0 and may_lapse else 0.0
        if t == 1 and started:
            w += (1 - w) * p.get("mass_lapse", 0.0)
        begin = lives
        deaths = begin * q
        lapses = (begin - deaths) * w
        matured = begin - deaths - lapses if month == policy.months else 0.0
        lives = max(begin - deaths - lapses - matured, 0.0)
        # The cover of a month is the loan at the end of the month before.
        cover = policy.balance(month - 1) if t > 0 else 0.0
        issue = month == 1
        premiums = policy.premium * begin if issue else 0.0
        commissions = premiums * _lookup(basis.commission, year, policy.channel)
        initial = (
            (
                basis.initial_rate("fixed", opening)
                + basis.initial_rate("of_prem", opening) * policy.premium
                + basis.initial_rate("of_sa", opening) * opening
            )
            * begin
            if issue
            else 0.0
        )
        prices = (1 + p["Inflation"]) ** ((t - 1) / 12)
        fixed = basis.renewal["fixed_expenses"] / 12 * prices * (1 + margin["expense"])
        renewal = fixed * begin if month > 1 else 0.0
        claim_expenses = cover * basis.renewal["claim_expenses"] / 100 * deaths
        benefits = cover * deaths if month <= policy.months else 0.0
        left = max(policy.months - month, 0) / policy.months
        surrender_value = 0.0
        if month > 0:  # nothing is paid before the start
            surrender_value = 0.5 * policy.premium * left * min(cover / policy.loan, 1.0)
        surrenders = surrender_value * lapses
        ceded_rate = _lookup(basis.ceded, age, policy.sex) if started else 0.0
        ceded_cover = 0.0
        if ceding is not None and t > 0:
            surplus = cover - p["Reinsurance Retention Limit abs"] - ceding[t - 1]
            ceded_cover = max(surplus, 0.0) * p["Reinsurance Retention Limit proportion"]
        ceded_premium = _monthly(min(ceded_rate, 1.0)) * ceded_cover * begin
        annual = basis.curves[((t - 1) // 12 + 1, curve)] if t > 0 else 0.0
        i = (1 + annual) ** (1 / 12) - 1
        earning = premiums - commissions - initial - renewal
        interest = (earning - (0.0 if reserving else ceded_premium)) * i
        net = claim_expenses + benefits + surrenders - earning - interest
        values = {
            "lives_begin": begin,
            "deaths": deaths,
            "lapses": lapses,
            "maturities": matured,
            "lives_end": lives,
            "premiums": premiums,
            "commissions": commissions,
            "initial_expense": initial,
            "renewal_expenses": renewal,
            "claim_expenses": claim_expenses,
            "death_benefits": benefits,
            "surrender_benefits": surrenders,
            "interest_on_cashflows": interest,
            "net_cashflows": net,
            "sv": surrender_value,
            "cover": cover,
            "ceded_rate": _monthly(min(ceded_rate, 1.0)),
            "reins_sum_assured": ceded_cover,
            "reins_premiums": ceded_premium,
            "reins_recoveries": ceded_cover * deaths,
            "i": i,
        }
        for key, value in values.items():
            out.setdefault(key, []).append(value)
    return out


def _present_values(cashflows: list[float], rates: list[float]) -> list[float]:
    """At the end of each month: the value of every later cash flow, paid at month ends."""
    values, later = [0.0] * len(cashflows), 0.0
    for t in range(len(cashflows) - 1, 0, -1):
        later = (later + cashflows[t]) / (1 + rates[t])
        values[t - 1] = later
    return values


def _reserves(policy: Policy, basis: Basis, v: dict[str, list[float]]) -> None:
    """Gross reserve, the cession it sets, and the net reserve, all on the reserving basis."""
    p, months = basis.parameters, len(v["net_cashflows"])
    lives = [e + m + 1e-8 for e, m in zip(v["lives_end"], v["maturities"], strict=True)]
    # The unearned premium counts for short terms only. Commission is deducted only for a loan
    # that starts in the month after the valuation date.
    commission = 0.0
    if policy.duration == 0:
        commission = policy.premium * _lookup(basis.commission, 1, policy.channel)
    opening = policy.balance(policy.duration)
    earned = policy.premium - commission - basis.initial_rate("of_sa", opening) * policy.loan
    short = policy.months <= p["Max term for which UPR to be held (months)"]

    def unearned(t: int) -> float:
        share = (policy.months - (policy.duration + t) + 0.5) / policy.months
        return max(earned * share, 0.0) if short and policy.duration + t > 0 else 0.0

    def floor(t: int) -> float:
        return max(v["sv"][t], unearned(t) if t else 0.0)

    gross = _present_values(v["net_cashflows"], v["i"])
    v["ceding"] = [max(floor(t), gross[t] / lives[t], 0.0) for t in range(months)]
    v["discounted_cf_reserving"] = [0.0, *gross[1:]]
    v["gross_reserve_pp"] = [0.0, *v["ceding"][1:]]
    for t in range(1, months):
        surplus = v["cover"][t] - p["Reinsurance Retention Limit abs"] - v["ceding"][t - 1]
        ceded = max(surplus, 0.0) * p["Reinsurance Retention Limit proportion"]
        v["reins_sum_assured"][t] = ceded
        v["reins_premiums"][t] = v["ceded_rate"][t] * ceded * v["lives_begin"][t]
        v["reins_recoveries"][t] = ceded * v["deaths"][t]
    with_cession = [
        n + a - b
        for n, a, b in zip(
            v["net_cashflows"], v["reins_premiums"], v["reins_recoveries"], strict=True
        )
    ]
    v["net_cf_with_reinsurance"] = with_cession
    net = _present_values(with_cession, v["i"])
    v["discounted_cf_with_reins"] = net
    v["net_reserve_pp"] = [max(floor(t), net[t] / lives[t], 0.0) for t in range(months)]
    # What a loan in force brings: the same reserve and floors on the loan of the valuation date.
    left = max(policy.months - policy.duration, 0) / policy.months
    surrender = 0.5 * policy.premium * left * min(opening / policy.loan, 1.0)
    v["opening"] = [max(net[0] / lives[0], surrender, unearned(0), 0.0)]
    assert all(math.isfinite(x) for x in v["net_reserve_pp"])
