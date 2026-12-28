"""An independent calculator for the three riders in plain Python (standard library only).

It reads the run's CSV inputs itself and follows one rider month by month, then works back
from the last month for the reserves. It shares no code with the engine and knows nothing
about shocks.

Accidental death pays on top of the base policy's death benefit, so the event removes nobody.
Critical illness and disability remove the life from the active group: it receives the sum
assured once, then has its base premium waived while it lives, until the rider ends.
"""

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cached_property
from pathlib import Path

MORBIDITY = {
    "ACCIDENTAL_DEATH_RIDER": "accidental_death",
    "CRITICAL_ILLNESS_RIDER": "critical_illness",
    "DISABILITY_RIDER": "disability_rider",
}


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


def _monthly(annual: float) -> float:
    return 1 - (1 - annual) ** (1 / 12)


@dataclass(frozen=True)
class Basis:
    code: str
    mortality: Rates
    morbidity: Rates
    ceded: Rates
    lapse: Rates
    commission: Rates
    curves: Rates
    modal: dict[int, float]
    initial: dict[str, list[float]]
    renewal: dict[str, float]
    parameters: dict[str, float]

    @classmethod
    def read(cls, folder: Path, code: str) -> "Basis":
        def table(name: str, row: str, column: str) -> Rates:
            rows = _rows(folder / f"{name}.csv")
            return Rates({(int(r[row]), r[column]): float(r["value"]) for r in rows})

        expenses = _rows(folder / "expenses_rider.csv")
        initial: dict[str, list[float]] = {}
        for r in expenses:
            if r["section"] == "initial":
                initial.setdefault(r["field"], []).append(float(r["value"]))
        return cls(
            code,
            table("mortality", "age", "field"),
            table("morbidity", "age", "field"),
            table("reinsurance_morbidity", "age", "field"),
            table("lapse_rates_term", "year", "channel"),
            table("commissions_term", "year", "channel"),
            table("interest_rates", "year", "field"),
            {
                int(r["frequency"]): float(r["value"])
                for r in _rows(folder / "premium_frequency_factors.csv")
                if r["field"] == code.lower()
            },
            initial,
            {r["field"]: float(r["value"]) for r in expenses if r["section"] == "renewal"},
            {
                r["parameter"]: float(r["value"])
                for r in _rows(folder / "product_parameters.csv")
                if r["product"] == code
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
    duration: int
    age: int
    months: int
    paying_months: int
    cover: float
    premium: float
    base_premium: float
    frequency: int
    channel: str
    sex: str

    @classmethod
    def read_all(cls, path: Path, valuation: date) -> list["Policy"]:
        policies = []
        for r in _rows(path):
            start = date.fromisoformat(r["Policy Start Date"])
            months = (valuation.year - start.year) * 12 + valuation.month - start.month
            last_day = (valuation + timedelta(days=1)).day == 1
            policies.append(
                cls(
                    r["Policy Number"],
                    # The month under way counts, unless its day has not come yet. Its last day
                    # stands for the days it does not have.
                    months + 1 - (valuation.day < start.day and not last_day),
                    int(r["Age at Policy Start"]),
                    int(r["Policy Term (Years)"]) * 12,
                    int(r["Premium Payment Term"]) * 12,
                    float(r["Sum Assured"]),
                    float(r["Rider Premium"]),
                    float(r["Base Premium"]),
                    int(r["Premium Frequency"]),
                    r["Distribution Channel"],
                    "female" if r["Gender"] in ("F", "Female") else "male",
                )
            )
        return policies

    def due(self, month: int) -> bool:
        """An instalment falls due at the start of each payment period, while premiums are paid."""
        return 1 <= month <= self.paying_months and (month - 1) % (12 // self.frequency) == 0


Columns = dict[str, list[float]]


def project(policy: Policy, basis: Basis, months: int) -> dict[str, Columns]:
    """Monthly values on both bases. A month's cession depends on the reserving reserve held
    at the end of the month before, on both bases."""
    p = basis.parameters
    waived = [
        policy.base_premium * basis.modal[policy.frequency]
        if t > 0 and policy.due(policy.duration + t) and policy.duration + t <= policy.months
        else 0.0
        for t in range(months)
    ]
    waiver_rate = (1 + p["Int rate to calculate PV of WOP"]) ** (1 / 12) - 1
    waiver_value = _present_values(waived, [waiver_rate] * months)
    claimants = basis.code != "ACCIDENTAL_DEATH_RIDER"
    ceded_benefit = [
        policy.cover + (v if claimants and t else 0.0) for t, v in enumerate(waiver_value)
    ]

    def ceded_cover(ceding: Columns, t: int) -> float:
        before = ceding["ceding"][t - 1] if t else 0.0
        surplus = ceded_benefit[t] - p["Reinsurance Retention Limit abs"] - before
        return max(surplus, 0.0) * p["Reinsurance Retention Limit proportion"]

    reserving = _states(policy, basis, months, True)
    _cashflows(policy, basis, reserving, waived, True, [0.0] * months)
    lives = [max(x, 1e-6) for x in reserving["covered"]]
    gross = _present_values(reserving["net_cashflows"], reserving["i"])
    upr = reserving["upr"]
    if claimants:  # they pay no more rider premium: the unearned part is that of the active
        upr = [
            amount * active / (active + claimed) if claimed else amount
            for amount, active, claimed in zip(
                upr, reserving["lives_end"], reserving["stock"], strict=True
            )
        ]
    reserving["ceding"] = [max(gross[t] / lives[t], 0.0, upr[t]) for t in range(months)]
    reserving["discounted_cf_reserving"] = [0.0, *gross[1:]]
    reserving["gross_reserve_pp"] = [0.0, *reserving["ceding"][1:]]
    _cession(reserving, [ceded_cover(reserving, t) for t in range(months)])
    after = [
        outgo + premium - recovery
        for outgo, premium, recovery in zip(
            reserving["net_cashflows"],
            reserving["reins_premiums"],
            reserving["reins_recoveries"],
            strict=True,
        )
    ]
    reserving["net_cf_with_reinsurance"] = after
    net = _present_values(after, reserving["i"])
    reserving["discounted_cf_with_reins"] = net
    reserving["net_reserve_pp"] = [max(net[t] / lives[t], 0.0, upr[t]) for t in range(months)]
    best = _states(policy, basis, months, False)
    _cession(best, [ceded_cover(reserving, t) for t in range(months)])
    _cashflows(policy, basis, best, waived, False, best["reins_premiums"])
    held = [r * n for r, n in zip(reserving["net_reserve_pp"], best["covered"], strict=True)]
    # A rider in force brings its reserve, floored at the unearned premium of the valuation date.
    # One that starts later sets it up in month 1.
    opening = max(net[0] / lives[0], 0.0, reserving["unearned"][0]) * best["covered"][0]
    best["be_reserves"] = [opening if policy.duration > 0 else 0.0, *held[1:]]
    return {"reserving": reserving, "BE": best}


def _states(policy: Policy, basis: Basis, months: int, reserving: bool) -> Columns:
    """Active lives, claimants, and the month's interest and reinsurance rates."""
    p, out = basis.parameters, {}
    margin = {
        risk: p[f"prudent_margin_{risk}"] if reserving else 0.0
        for risk in ("mortality", "morbidity", "lapse")
    }
    field = f"{MORBIDITY[basis.code]}_{policy.sex}"
    claimants = basis.code != "ACCIDENTAL_DEATH_RIDER"
    active, stock = 1.0, 0.0
    for t in range(months):
        month = policy.duration + t
        year, age = (month - 1) // 12 + 1, policy.age + (month - 1) // 12
        table = min(max(_lookup(basis.mortality, age, policy.sex), 0.0), 1.0)
        table = min(table * p["Qx Mortality Proportion"], 1.0)
        q = _monthly(min(table * (1 + margin["mortality"]), 1.0)) if t and month > 0 else 0.0
        ill = min(max(_lookup(basis.morbidity, age, field), 0.0), 1.0)
        incidence = _monthly(ill * (1 + margin["morbidity"])) if t and month > 0 else 0.0
        # A policy lapses when it does not pay: in the month before the next instalment.
        period = 12 // policy.frequency
        may_lapse = month > 1 and month % period == 0
        if p["lapses_after_payment_term"] != 1 and month > policy.paying_months:
            may_lapse = False
        leaving = _lookup(basis.lapse, year, policy.channel) * (1 + margin["lapse"])
        w = 1 - (1 - leaving) ** (1 / policy.frequency) if t and may_lapse else 0.0
        if t == 1 and month > 0:
            w += (1 - w) * p.get("mass_lapse", 0.0)
        begin, opening_stock = active, stock
        deaths = begin * q
        event = (begin - deaths) * incidence if claimants else begin * incidence
        staying = begin - deaths - (event if claimants else 0.0)
        lapses = staying * w
        matured = staying - lapses if month == policy.months else 0.0
        active = max(staying - lapses - matured, 0.0)
        stock_deaths = opening_stock * q
        stock = opening_stock + event - stock_deaths if claimants else 0.0
        eligible = stock if month <= policy.months else 0.0
        curve = "vroi" if reserving else "roi"
        annual = basis.curves[((t - 1) // 12 + 1, curve)] if t else 0.0
        ceded = min(max(_lookup(basis.ceded, age, field), 0.0), 1.0) if month > 0 else 0.0
        # What the last instalment still pays for: half of this month and the months to come.
        instalment = policy.premium * basis.modal[policy.frequency]
        unearned = instalment * (period - (month - 1) % period - 0.5) / period
        if not (1 <= month <= policy.paying_months and month < policy.months):
            unearned = 0.0
        values = {
            "month": float(month),
            "lives_begin": begin,
            "deaths": deaths,
            "event": event,
            "lapses": lapses,
            "maturities": matured,
            "lives_end": active,
            "cumulative_claims": opening_stock + event if claimants else 0.0,
            "stock_deaths": stock_deaths,
            "stock": eligible,
            "covered": active + matured + eligible,
            "i": (1 + annual) ** (1 / 12) - 1,
            "ceded_rate": _monthly(ceded),
            "unearned": unearned,
            "upr": unearned if t else 0.0,
        }
        for name, value in values.items():
            out.setdefault(name, []).append(value)
    return out


def _cession(v: Columns, cover: list[float]) -> None:
    months = range(len(cover))
    v["reins_sum_assured"] = cover
    v["reins_premiums"] = [
        v["ceded_rate"][t] * cover[t] * v["lives_begin"][t] if t else 0.0 for t in months
    ]
    v["reins_recoveries"] = [cover[t] * v["event"][t] for t in months]


def _cashflows(
    policy: Policy,
    basis: Basis,
    v: Columns,
    waived: list[float],
    reserving: bool,
    ceded_premiums: list[float],
) -> None:
    """Premiums, expenses, benefits, interest, and outgo less income."""
    p = basis.parameters
    margin = p["prudent_margin_expense"] if reserving else 0.0
    out: Columns = {}
    for t in range(len(waived)):
        month, begin, event = int(v["month"][t]), v["lives_begin"][t], v["event"][t]
        year = (month - 1) // 12 + 1
        stock_before = v["stock"][t - 1] if t else 0.0
        instalment = policy.premium * basis.modal[policy.frequency]
        premiums = instalment * begin if t and policy.due(month) else 0.0
        commissions = premiums * _lookup(basis.commission, year, policy.channel)
        initial = 0.0
        if t and month == 1:
            initial = begin * (
                basis.initial_rate("fixed", policy.cover)
                + basis.initial_rate("of_prem", policy.cover) * policy.premium
                + basis.initial_rate("of_sa", policy.cover) * policy.cover
            )
        share = basis.renewal["of_prem"] * policy.premium
        if p["renewal_premium_expense_after_payment_term"] != 1 and month > policy.paying_months:
            share = 0.0
        prices = (1 + p["Inflation"]) ** ((t - 1) / 12) * (1 + margin)
        people = begin + v["stock"][t]
        renewal = 0.0
        if year > 1:
            renewal = (basis.renewal["fixed_expenses"] + share) / 12 * prices * people
        claims = policy.cover * basis.renewal["claim_expenses"] / 100 * event
        lump_sum = policy.cover * event
        waiver = stock_before * waived[t]
        earning = premiums - commissions - initial - renewal
        interest = (earning - ceded_premiums[t]) * v["i"][t]
        outgo = claims + lump_sum + waiver - earning - interest
        values = {
            "premiums": premiums,
            "commissions": commissions,
            "initial_expense": initial,
            "renewal_expenses": renewal,
            "claim_expenses": claims,
            "surrender_benefits": 0.0,
            "interest_on_cashflows": interest,
            "net_cashflows": outgo if t else 0.0,
            "lump_sum": lump_sum,
            "waiver": waiver,
        }
        for name, value in values.items():
            out.setdefault(name, []).append(value)
    v.update(out)


def _present_values(cashflows: list[float], rates: list[float]) -> list[float]:
    """At the end of each month: the value of every later cash flow, paid at month ends."""
    values, later = [0.0] * len(cashflows), 0.0
    for t in range(len(cashflows) - 1, 0, -1):
        later = (later + cashflows[t]) / (1 + rates[t])
        values[t - 1] = later
    return values
