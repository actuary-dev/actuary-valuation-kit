"""An independent plain-Python calculator for the non-participating endowment.

It reads the basis CSV files and the policy CSV with the standard library only and projects
one policy month by month on one basis, without any engine code: the documented product
rules (docs/products/savings.md) written out as loops. Tests compare its results with the
engine's per-policy-month and aggregate outputs through `avk.testing.parity`.
"""

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

SEX = {"M": "male", "F": "female", "Male": "male", "Female": "female"}


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


@dataclass(frozen=True)
class Basis:
    """The demo basis tables and the product's parameters, read from CSV."""

    mortality: dict[tuple[int, str], float]
    surrender: dict[tuple[int, int], float]
    commission: dict[tuple[int, int], float]
    surrender_value: dict[tuple[int, int], float]
    expenses: dict[tuple[str, str], float]
    modal: dict[int, float]
    parameters: dict[str, float]
    rates: dict[tuple[str, int], float]  # annual rate by curve (roi, vroi) and year
    years: int

    @classmethod
    def read(cls, folder: Path, product: str = "NONPAR_SAVINGS") -> "Basis":
        def keyed(name: str, *keys: str) -> dict[tuple[int, int], float]:
            return {
                tuple(int(float(row[k])) for k in keys): float(row["value"])
                for row in _rows(folder / f"{name}.csv")
            }

        mortality = {
            (int(row["age"]), row["field"]): float(row["value"])
            for row in _rows(folder / "mortality.csv")
        }
        surrender_value = {
            (int(row["year"]), int(row["key"])): float(row["value"])
            for row in _rows(folder / "surrender_values_nonpar_savings.csv")
        }
        expenses = {
            (row["section"], row["field"]): float(row["value"])
            for row in _rows(folder / "expenses_nonpar_savings.csv")
            if row["section"] == "renewal" or float(row["index"]) == 0.0
        }
        modal = {
            int(row["frequency"]): float(row["value"])
            for row in _rows(folder / "premium_frequency_factors.csv")
            if row["field"] == product.lower()
        }
        parameters = {
            row["parameter"]: float(row["value"])
            for row in _rows(folder / "product_parameters.csv")
            if row["product"] == product
        }
        rates = {
            (row["field"], int(row["year"])): float(row["value"])
            for row in _rows(folder / "interest_rates.csv")
        }
        surrender = keyed("surrender_rates_nonpar_savings", "year", "channel")
        return cls(
            mortality,
            surrender,
            keyed("commissions_nonpar_savings", "year", "channel"),
            surrender_value,
            expenses,
            modal,
            parameters,
            rates,
            max(year for year, _ in surrender),
        )


@dataclass(frozen=True)
class Policy:
    number: str
    start: date
    term: int
    payment_term: int
    age: int
    sex: str
    channel: int
    premium: float
    frequency: int
    maturity_sum_assured: float
    death_sum_assured: float
    premiums_paid: float

    @classmethod
    def read_all(cls, path: Path) -> list["Policy"]:
        return [
            cls(
                row["Policy Number"],
                date.fromisoformat(row["Policy Start Date"]),
                int(float(row["Policy Term (Years)"])),
                int(float(row["Premium Payment Term"])),
                int(float(row["Age at Policy Start"])),
                row["Gender"],
                int(float(row["Distribution Channel"])),
                float(row["Premium Amount"]),
                int(float(row["Premium Frequency"])),
                float(row["Maturity Sum Assured"]),
                float(row["Death Sum Assured"]),
                float(row["Premiums Paid to Date"]),
            )
            for row in _rows(path)
        ]

    def duration(self, valuation: date) -> int:
        """Policy months elapsed at the valuation date, the valuation month included."""
        return (valuation.year - self.start.year) * 12 + valuation.month - self.start.month + 1


def project(policy: Policy, basis: Basis, valuation: date, months: int, reserving: bool):
    """Monthly columns of one policy on one basis, keyed by engine column name."""
    p = basis.parameters
    mad_q = p["prudent_margin_mortality"] if reserving else 0.0
    mad_w = p["prudent_margin_lapse"] if reserving else 0.0
    mad_e = p["prudent_margin_expense"] if reserving else 0.0
    curve = "vroi" if reserving else "roi"
    duration = policy.duration(valuation)
    sex = SEX[policy.sex]
    instalment = policy.premium * basis.modal[policy.frequency]
    period = 12 // policy.frequency
    out: dict[str, list[float]] = {}

    def put(name: str, value: float) -> None:
        out.setdefault(name, []).append(value)

    lives = 1.0
    account = policy.premiums_paid
    for t in range(months):
        month = duration + t
        year = (month - 1) // 12 + 1
        table_year = min(max(year, 1), basis.years)
        age = min(policy.age + (month - 1) // 12, 120)
        rate = basis.mortality[(age, sex)] if month > 0 else 0.0
        q_annual = min(min(max(rate, 0.0), 1.0) * (1 + mad_q), 1.0)
        q = 1 - (1 - q_annual) ** (1 / 12) if t > 0 else 0.0
        s = basis.surrender[(table_year, policy.channel)]
        surrender_allowed = (
            month > 0
            and month < policy.term * 12
            and (p["lapses_after_payment_term"] == 1 or month <= policy.payment_term * 12)
        )
        s_annual = s * (1 + mad_w) if surrender_allowed else 0.0
        w = 1 - (1 - min(s_annual, 1.0)) ** (1 / 12) if t > 0 else 0.0
        if t == 1 and month > 0:  # a share of those who would have stayed leaves at once
            w += (1 - w) * p.get("mass_lapse", 0.0)
        begin = lives
        deaths = begin * q
        surrenders = (begin - deaths) * w if q + w > 0 else 0.0
        maturities = (begin - deaths - surrenders) * (month == policy.term * 12)
        lives = max(begin - deaths - surrenders - maturities, 0.0)
        due = (
            t > 0
            and 1 <= month <= policy.payment_term * 12
            and (policy.frequency == 12 or month % period == 1)
        )
        opening = account
        deposit = instalment if due else 0.0
        account = opening + deposit
        sv_factor = basis.surrender_value[(table_year, policy.payment_term)]
        surrender_value = sv_factor * account
        death_benefit = max(
            policy.death_sum_assured,
            p["death_benefit_premium_multiple"] * account,
            surrender_value,
        )
        premiums = deposit * begin
        commission = premiums * basis.commission[(table_year, policy.channel)]
        e = basis.expenses
        initial = (
            (
                e[("initial", "fixed")]
                + e[("initial", "of_prem")] * policy.premium
                + e[("initial", "of_sa")] * policy.maturity_sum_assured
            )
            * begin
            if month == 1 and t > 0
            else 0.0
        )
        premium_expense = e[("renewal", "of_prem")] * policy.premium
        if p["renewal_premium_expense_after_payment_term"] != 1 and (
            month > policy.payment_term * 12
        ):
            premium_expense = 0.0
        renewal = (
            (e[("renewal", "fixed_expenses")] + premium_expense)
            / 12
            * (1 + p["Inflation"]) ** ((t - 1) / 12)
            * (1 + mad_e)
            * begin
            if year > 1 and t > 0
            else 0.0
        )
        live = t > 0
        death_benefits = death_benefit * deaths if live else 0.0
        surrender_benefits = surrender_value * surrenders if live else 0.0
        maturity_benefits = policy.maturity_sum_assured * maturities if live else 0.0
        claim = e[("renewal", "claim_expenses")] * (death_benefits + maturity_benefits)
        annual = basis.rates[(curve, (t - 1) // 12 + 1)] if t > 0 else 0.0
        i = (1 + annual) ** (1 / 12) - 1
        interest = (premiums - commission - initial - renewal) * i
        net = (
            -(
                premiums
                - commission
                - initial
                - renewal
                - claim
                - death_benefits
                - surrender_benefits
                - maturity_benefits
                + interest
            )
            if live
            else 0.0
        )
        for name, value in (
            ("lives_begin", begin),
            ("deaths", deaths),
            ("lapses", surrenders),
            ("maturities", maturities),
            ("lives_end", lives),
            ("premiums", premiums),
            ("commissions", commission),
            ("initial_expense", initial),
            ("renewal_expenses", renewal),
            ("claim_expenses", claim),
            ("death_benefits", death_benefits),
            ("surrender_benefits", surrender_benefits),
            ("maturity_benefits", maturity_benefits),
            ("interest_on_cashflows", interest),
            ("net_cashflows", net),
            ("rate", i),
            ("account_begin", opening),
            ("account_deposit", deposit),
            ("account_end", account),
            ("account_begin_in_force", opening * begin),
            ("account_deposit_in_force", deposit * begin),
            ("account_exits_in_force", account * (begin - lives)),
            ("account_end_in_force", account * lives),
        ):
            put(name, value)
    # Reserves: the present value at the end of each month of the net cashflows still to come.
    pv = [0.0] * (months + 1)
    for t in range(months - 1, -1, -1):
        pv[t] = (pv[t + 1] + out["net_cashflows"][t]) / (1 + out["rate"][t])
    out["discounted_net_cf"] = [pv[t + 1] if t > 0 else 0.0 for t in range(months)]
    out["opening_reserve"] = [pv[1]] * months
    out["reserve_lives"] = [
        max(out["lives_end"][t] + out["maturities"][t], 1e-6) for t in range(months)
    ]
    out["gross_reserve_pp"] = [
        max(out["discounted_net_cf"][t] / out["reserve_lives"][t], 0.0) for t in range(months)
    ]
    return out
