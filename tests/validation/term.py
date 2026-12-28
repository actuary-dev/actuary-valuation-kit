"""An independent Term calculator in plain Python (standard library only).

It reads the run's CSV inputs itself and follows one policy month by month on both bases,
from the documented timing (docs/term-validation-scope.md and docs/output-conventions.md).
It shares no code with the engine. Premiums, commission and running expenses fall at the
start of a month, claims at its end, and month 0 is the valuation date with no cash flow.
"""

import csv
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

SEX = {"M": "male", "F": "female"}
SMOKER = {"NS": "0", "S": "1"}


@dataclass(frozen=True)
class Shock:
    """A change of one rate in some projection months: add, multiply, then keep it in range."""

    add: float = 0.0
    multiply: float = 1.0
    first: int = 0
    last: int = 10**9
    largest_fall: float = 1.0

    def on(self, month: int) -> bool:
        return self.first <= month <= self.last

    def rate(self, value: float, month: int) -> float:
        """A yearly death or surrender rate after the shock."""
        if not self.on(month):
            return min(max(value, 0.0), 1.0)
        moved = (value + self.add) * self.multiply
        return min(max(moved, 0.0, value - self.largest_fall), 1.0)


NONE = Shock()


@dataclass(frozen=True)
class Shocks:
    mortality: Shock = NONE
    lapse: Shock = NONE
    expense: Shock = NONE
    inflation: Shock = NONE


NO_SHOCKS = Shocks()


@dataclass
class Tables:
    """Every table the calculator needs, keyed as in the CSV files."""

    folder: Path
    code: str = "TERM"
    values: dict[str, dict[str, dict[int, float]]] = field(default_factory=dict)
    parameters: dict[str, float] = field(default_factory=dict)

    def rows(self, name: str) -> list[dict[str, str]]:
        with open(self.folder / f"{name}.csv", newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def get(self, name: str, row: str, column: str) -> dict[str, dict[int, float]]:
        """One table as columns, each a row number and its value."""
        if name not in self.values:
            table: dict[str, dict[int, float]] = {}
            for r in self.rows(name):
                table.setdefault(r[column], {})[int(float(r[row]))] = float(r["value"])
            self.values[name] = table
        return self.values[name]

    def by_year(self, name: str, year: int, column: str, key: str = "field") -> float:
        """The first and last years of a table also serve the years outside it."""
        table = self.get(name, "year", key)[column]
        return table[min(max(year, min(table)), max(table))]

    def by_age(self, name: str, age: int, sex: str) -> float:
        table = self.get(name, "age", "field")[sex]
        return table[min(age, max(table))]

    def parameter(self, name: str) -> float:
        if not self.parameters:
            rows = [r for r in self.rows("product_parameters") if r["product"] == self.code]
            self.parameters.update({r["parameter"]: float(r["value"]) for r in rows})
        return self.parameters[name]

    def loading(self, name: str, smoker: str, cover: float) -> float:
        bands = [r for r in self.rows(name) if r["smoker"] == smoker]
        return float(
            max((r for r in bands if float(r["lower"]) <= cover), key=lambda r: float(r["lower"]))[
                "value"
            ]
        )

    def initial(self, cover: float) -> dict[str, float]:
        """Shares and amounts at issue: a straight line between two bands, level outside."""
        rows = [r for r in self.rows("expenses_term") if r["section"] == "initial"]
        columns: dict[str, list[float]] = {}
        for r in sorted(rows, key=lambda r: float(r["index"])):
            columns.setdefault(r["field"], []).append(float(r["value"]))
        bands = columns.pop("sa")
        return {name: between(cover, bands, values) for name, values in columns.items()}

    def running(self) -> dict[str, float]:
        rows = self.rows("expenses_term")
        return {r["field"]: float(r["value"]) for r in rows if r["section"] == "renewal"}

    def schedule(self, column: str, year: int) -> float:
        """The IFRS 17 running expense of one policy year; nothing outside the table."""
        return self.get("ifrs17_renewal_expenses_term", "index", "field")[column].get(year, 0.0)


def between(x: float, points: list[float], values: list[float]) -> float:
    if x <= points[0]:
        return values[0]
    for i in range(1, len(points)):
        if x <= points[i]:
            share = (x - points[i - 1]) / (points[i] - points[i - 1])
            return values[i - 1] + share * (values[i] - values[i - 1])
    return values[-1]


def monthly(annual: float) -> float:
    return 1 - (1 - annual) ** (1 / 12)


def growth(annual: float) -> float:
    return float((1 + annual) ** (1 / 12) - 1)


@dataclass(frozen=True)
class Policy:
    number: str
    start: date
    duration: int
    age: int
    months: int
    paying_months: int
    cover: float
    premium: float
    frequency: int
    channel: str
    sex: str
    smoker: str

    @classmethod
    def read(cls, row: dict[str, str], valuation: date) -> "Policy":
        start = date.fromisoformat(row["Policy Start Date"])
        return cls(
            row["Policy Number"],
            start,
            12 * (valuation.year - start.year) + valuation.month - start.month + 1,
            int(row["Age at Policy Start"]),
            12 * int(row["Policy Term (Years)"]),
            12 * int(row["Premium Payment Term"]),
            float(row["Sum Assured"]),
            float(row["Premium Amount"]),
            int(row["Premium Frequency"]),
            row["Distribution Channel"],
            SEX[row["Gender"]],
            SMOKER[row["Smoking Status"]],
        )

    @classmethod
    def read_all(cls, path: Path, valuation: date) -> list["Policy"]:
        with open(path, newline="", encoding="utf-8") as handle:
            return [cls.read(row, valuation) for row in csv.DictReader(handle)]


Columns = dict[str, list[float]]


def curve(tables: Tables, name: str, column: str, months: int, lag: int = 1) -> list[float]:
    """Monthly rates of a yearly curve. Projection month 1 is the first month of year 1."""
    return [
        growth(tables.by_year(name, (t - lag) // 12 + 1, column)) if t >= lag else 0.0
        for t in range(months)
    ]


def _lives(p: Policy, tables: Tables, months: int, shocks: Shocks, prudent: bool) -> Columns:
    load = {
        risk: tables.parameter(f"prudent_margin_{risk}") if prudent else 0.0
        for risk in ("mortality", "lapse")
    }
    impaired = tables.loading("mortality_loadings_term", p.smoker, p.cover)
    out: Columns = {n: [] for n in ("begin", "deaths", "lapses", "maturities", "end")}
    lives, period = 1.0, 12 // p.frequency
    for t in range(months):
        month = p.duration + t
        q = w = 0.0
        if t and month > 0:
            year = (month - 1) // 12
            table = tables.by_age("mortality", p.age + year, p.sex)
            q = shocks.mortality.rate(table, t) * impaired * (1 + load["mortality"])
            q = monthly(min(q, 1.0))
            # A policy lapses by not paying the next instalment: in the last month it paid for.
            if month % period == 0 and month <= p.paying_months:
                w = shocks.lapse.rate(
                    tables.by_year("lapse_rates_term", year + 1, p.channel, "channel"), t
                )
                w = 1 - (1 - w * (1 + load["lapse"])) ** (1 / p.frequency)
        deaths = lives * q
        lapses = (lives - deaths) * w
        left = lives - deaths - lapses
        matured = left if month == p.months else 0.0
        for name, value in zip(out, (lives, deaths, lapses, matured, left - matured), strict=True):
            out[name].append(value)
        lives = left - matured
    return out


def _prices(tables: Tables, months: int, shock: Shock) -> list[float]:
    """The price level: a month under shock grows at the shocked rate, and the level stays."""
    usual = tables.parameter("Inflation")
    level, out = 1.0, []
    for t in range(months):
        if t >= 2:
            rate = (usual + shock.add) * shock.multiply if shock.on(t) else usual
            level *= (1 + rate) ** (1 / 12)
        out.append(level)
    return out


def _amounts(
    p: Policy, tables: Tables, v: Columns, shocks: Shocks, prices: list[float], prudent: bool
) -> None:
    factors = tables.get("premium_frequency_factors", "frequency", "field")[tables.code.lower()]
    instalment = p.premium * factors[p.frequency]
    issue, running = tables.initial(p.cover), tables.running()
    margin = tables.parameter("prudent_margin_expense") if prudent else 0.0
    for name in ("premiums", "commission", "initial", "renewal", "settling", "claims"):
        v[name] = []
    for t, lives in enumerate(v["begin"]):
        month, e = p.duration + t, shocks.expense
        times, plus = (e.multiply, e.add) if e.on(t) else (1.0, 0.0)
        live = t > 0 and month > 0
        due = live and month <= p.paying_months and (month - 1) % (12 // p.frequency) == 0
        year = (month - 1) // 12 + 1
        premium = instalment * lives if due else 0.0
        rate = tables.by_year("commissions_term", year, p.channel, "channel")
        at_issue = (issue["fixed"] + plus) + issue["of_prem"] * p.premium + issue["of_sa"] * p.cover
        share = running["of_prem"] * p.premium if month <= p.paying_months else 0.0
        yearly = (running["fixed_expenses"] + plus + share) * times * prices[t] * (1 + margin)
        v["premiums"].append(premium)
        v["commission"].append(premium * rate)
        v["initial"].append(at_issue * times * lives if live and month == 1 else 0.0)
        v["renewal"].append(yearly / 12 * lives if live and year > 1 else 0.0)
        v["settling"].append(p.cover * running["claim_expenses"] / 100 * times * v["deaths"][t])
        v["claims"].append(p.cover * v["deaths"][t])


def later(cashflows: list[float], rates: list[float]) -> list[float]:
    """Value at the end of each month of every later amount, each paid at a month's end."""
    out, value = [0.0] * len(cashflows), 0.0
    for t in range(len(cashflows) - 1, 0, -1):
        value = (value + cashflows[t]) / (1 + rates[t])
        out[t - 1] = value
    return out


def _outgo(v: Columns, rates: list[float], ceded: list[float]) -> list[float]:
    """Month-end outgo less income. What is paid at the start of the month carries interest."""
    out = []
    for t, i in enumerate(rates):
        start = v["premiums"][t] - v["commission"][t] - v["initial"][t] - v["renewal"][t]
        out.append(v["claims"][t] + v["settling"][t] - start - (start - ceded[t]) * i)
    return [0.0, *out[1:]]


def _cession(p: Policy, tables: Tables, v: Columns, ceded: list[float], shocks: Shocks) -> None:
    """The reinsurer's own death rate gives the premium; the recovery follows our deaths."""
    loading = tables.loading("reinsurance_mortality_loadings_term", p.smoker, p.cover)
    v["ceded_cover"], v["ri_premiums"], v["ri_recoveries"] = ceded, [], []
    for t, cover in enumerate(ceded):
        month, q = p.duration + t, 0.0
        if month > 0:
            age = p.age + (month - 1) // 12
            q = shocks.mortality.rate(tables.by_age("reinsurance_mortality", age, p.sex), t)
        v["ri_premiums"].append(monthly(min(q * loading, 1.0)) * cover * v["begin"][t])
        v["ri_recoveries"].append(cover * v["deaths"][t])


def reserves(p: Policy, tables: Tables, months: int, shocks: Shocks = NO_SHOCKS) -> Columns:
    """The prudent projection with the reserve for each policy, before and after reinsurance."""
    return _reserving(p, tables, months, shocks, _prices(tables, months, shocks.inflation))


def _reserving(
    p: Policy, tables: Tables, months: int, shocks: Shocks, prices: list[float]
) -> Columns:
    v = _lives(p, tables, months, shocks, True)
    _amounts(p, tables, v, shocks, prices, True)
    vroi = curve(tables, "interest_rates", "vroi", months)
    lives = [max(end + out, 1e-6) for end, out in zip(v["end"], v["maturities"], strict=True)]

    def held(outgo: list[float]) -> list[float]:
        return [max(x / n, 0.0) for x, n in zip(later(outgo, vroi), lives, strict=True)]

    v["net_outgo"] = _outgo(v, vroi, [0.0] * months)
    v["gross_reserve"] = held(v["net_outgo"])
    # The month's cession covers what the retention and last month's reserve do not.
    kept = tables.parameter("Reinsurance Retention Limit abs")
    share = tables.parameter("Reinsurance Retention Limit proportion")
    ceded = [0.0, *(share * max(p.cover - kept - x, 0.0) for x in v["gross_reserve"][:-1])]
    _cession(p, tables, v, ceded, shocks)
    v["net_reserve"] = held(
        [
            outgo + premium - recovery
            for outgo, premium, recovery in zip(
                v["net_outgo"], v["ri_premiums"], v["ri_recoveries"], strict=True
            )
        ]
    )
    return v


def project(p: Policy, tables: Tables, months: int, shocks: Shocks | None = None) -> Columns:
    """Best-estimate cash flows of one policy with its reinsurance and IFRS 17 expenses."""
    shocks = shocks or Shocks()
    prices = _prices(tables, months, shocks.inflation)
    prudent = _reserving(p, tables, months, shocks, prices)
    v = _lives(p, tables, months, shocks, False)
    _amounts(p, tables, v, shocks, prices, False)
    _cession(p, tables, v, prudent["ceded_cover"], shocks)
    usual = tables.parameter("Inflation")
    for name in ("acquisition", "maintenance", "claim_expense", "coverage"):
        v[name] = []
    percent = tables.parameter("ifrs_initial_expense_multiplier")
    for t in range(months):
        month, e = p.duration + t, shocks.expense
        times, plus = (e.multiply, e.add) if e.on(t) else (1.0, 0.0)
        year = (month - 1) // 12 + 1
        # A case moves prices only against the inflation the yearly schedules already hold.
        price = prices[t] / (1 + usual) ** ((t - 1) / 12) if t else 1.0
        anniversary = t > 0 and month > 0 and (month - 1) % 12 == 0
        fixed = (tables.schedule("fixed_expenses", year) + plus) * v["begin"][t]
        share = tables.schedule("of_prem", year)
        v["acquisition"].append(v["initial"][t] * percent * price)
        v["maintenance"].append(
            v["commission"][t]
            + ((fixed if anniversary else 0.0) + share * v["premiums"][t]) * times * price
        )
        v["claim_expense"].append(
            tables.schedule("claim_expenses", year) * v["deaths"][t] * times * price
        )
        v["coverage"].append(p.cover * v["end"][t] if t else 0.0)
    v["lives"] = [end + out for end, out in zip(v["end"], v["maturities"], strict=True)]
    # What the capital run compares: claims and expenses less premiums, after reinsurance, on
    # the forward curve. Nothing is held for a policy more than a month before it starts.
    forward = curve(tables, "interest_rates", "reference_forward_rates", months)
    v["liability"] = later(
        [
            outgo + rp - rr
            for outgo, rp, rr in zip(
                _outgo(v, forward, v["ri_premiums"]),
                v["ri_premiums"],
                v["ri_recoveries"],
                strict=True,
            )
        ],
        forward,
    )
    v["liability"] = [x if p.duration + t >= 0 else 0.0 for t, x in enumerate(v["liability"])]
    return v
