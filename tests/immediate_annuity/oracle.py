"""An independent immediate annuity calculator in plain Python (standard library only).

It reads the run's CSV inputs itself and values each policy at the valuation date as a sum
over its future payments: payment x probability the payment is made x discount factor. The
probability is 1 for a guaranteed payment and otherwise the annuitant's survival to the
payment date, with no survival past the terminal age. It shares no code with the engine.
"""

import csv
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

BASES = {"reserving": "vroi", "be": "reference_forward_rates"}


@dataclass(frozen=True)
class Policy:
    number: str
    months_in_force: int
    entry_age: int
    female: bool
    income: float
    guarantee: int
    advance: bool
    alive: bool


@dataclass(frozen=True)
class Basis:
    mortality: dict[tuple[int, bool], float]  # (age, female) -> annual rate
    annual_rates: dict[str, list[float]]  # field -> rate by projection year
    parameters: dict[str, float]


def _rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load(run_file: Path) -> tuple[date, list[Policy], Basis]:
    config = json.loads(Path(run_file).read_text())
    valuation = date.fromisoformat(config["Valuation_Date"])
    tables = config["Inputs"]["Replace"]
    policies = []
    for row in _rows(tables["policies_immediate_annuity"]["Path"]):
        start = date.fromisoformat(row["Policy Start Date"])
        policies.append(
            Policy(
                row["Policy Number"],
                (valuation.year - start.year) * 12 + valuation.month - start.month + 1,
                int(row["Age at Policy Start"]),
                row["Gender"] in ("F", "Female"),
                float(row["Monthly Income"]),
                int(row["Guarantee Period (Months)"]),
                row["Payment Timing"] == "Advance",
                row["Annuitant Status"] == "Alive",
            )
        )
    mortality = {
        (int(row["age"]), row["field"] == "female"): float(row["value"])
        for row in _rows(tables["annuitant_mortality"]["Path"])
    }
    annual: dict[str, list[float]] = {}
    for row in sorted(_rows(tables["interest_rates"]["Path"]), key=lambda r: int(r["year"])):
        annual.setdefault(row["field"], []).append(float(row["value"]))
    parameters = {
        row["parameter"]: float(row["value"])
        for row in _rows(tables["product_parameters"]["Path"])
        if row["product"] == "IMMEDIATE_ANNUITY"
    }
    return valuation, policies, Basis(mortality, annual, parameters)


def annual_mortality(basis: Basis, age: int, female: bool, margin: float, scale: float) -> float:
    last = max(a for a, _ in basis.mortality)
    rate = min(max(basis.mortality[(min(age, last), female)] * scale, 0.0), 1.0)
    return min(max(rate * (1 + margin), 0.0), 1.0)


def present_value(policy: Policy, basis: Basis, name: str, *, mortality_scale=1.0) -> float:
    """The policy's payments and expenses still to come, valued at the valuation date."""
    p = basis.parameters
    margin = p["prudent_margin_mortality"] if name == "reserving" else 0.0
    expense_margin = p["prudent_margin_expense"] if name == "reserving" else 0.0
    rates = basis.annual_rates[BASES[name]]
    terminal = int((p["annuity_terminal_age"] - policy.entry_age) * 12)
    survival = 1.0 if policy.alive else 0.0  # annuitant alive at the end of month m
    discount = 1.0  # discount factor to the end of the previous step
    total = 0.0
    month = policy.months_in_force  # the policy month at the valuation date
    step = 0
    while month < max(terminal, policy.guarantee):
        step += 1
        month += 1
        monthly_rate = (1 + rates[(step - 1) // 12]) ** (1 / 12) - 1
        start_discount = discount
        discount /= 1 + monthly_rate
        alive_at_start = survival if month <= terminal else 0.0
        age = policy.entry_age + (month - 1) // 12
        q = 1 - (1 - annual_mortality(basis, age, policy.female, margin, mortality_scale)) ** (
            1 / 12
        )
        survival = alive_at_start * (1 - q)
        guaranteed = month <= policy.guarantee
        if policy.advance:
            probability = 1.0 if guaranteed else alive_at_start
            factor = start_discount
        else:
            probability = 1.0 if guaranteed else survival
            factor = discount
        expense = p["expense_per_payment"] * (1 + p["Inflation"]) ** ((step - 1) / 12)
        total += (policy.income + expense * (1 + expense_margin)) * probability * factor
    return total
