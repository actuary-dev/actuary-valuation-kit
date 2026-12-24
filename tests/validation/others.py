"""Credit life and the riders in the form the measurement calculator reads.

Cash flows come from the independent calculators of those products. This file adds the IFRS 17
expenses, the coverage units and the liability of the capital run, all from the documented
conventions. It shares no code with the engine.
"""

import csv
from datetime import date
from pathlib import Path

from credit_life import oracle as loans
from riders import oracle as riders

from .gmm import Columns, add
from .term import growth, later

Schedule = dict[tuple[str, int], float]


def _rows(path: Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _schedule(folder: Path, name: str) -> Schedule:
    rows = [r for r in _rows(folder / f"{name}.csv") if r["section"] == "schedule"]
    return {(r["field"], int(float(r["index"]))): float(r["value"]) for r in rows}


def _forward(folder: Path, months: int) -> list[float]:
    rows = _rows(folder / "interest_rates.csv")
    years = {
        int(r["year"]): float(r["value"]) for r in rows if r["field"] == "reference_forward_rates"
    }
    return [growth(years[(t - 1) // 12 + 1]) if t else 0.0 for t in range(months)]


def _common(v: Columns, claims: list[float], forward: list[float]) -> Columns:
    ceded, recovered = v["reins_premiums"], v["reins_recoveries"]
    spent = add(v["commissions"], v["initial_expense"], v["renewal_expenses"])
    outgo = [0.0]
    for t in range(1, len(claims)):
        # Paid at the start of the month, so it carries the month's interest. Claims do not.
        start = v["premiums"][t] - spent[t]
        interest = (start - ceded[t]) * forward[t]
        end = claims[t] + v["claim_expenses"][t] - recovered[t]
        outgo.append(end + ceded[t] - start - interest)
    return {
        "premiums": v["premiums"],
        "claims": claims,
        "acquisition": v["initial_expense"],
        "maintenance": [],
        "claim_expense": [],
        "ri_premiums": ceded,
        "ri_recoveries": recovered,
        "end": v["lives_end"],
        "maturities": v["maturities"],
        "ceded_cover": v["reins_sum_assured"],
        "liability": later(outgo, forward),
    }


def rider(policy: riders.Policy, folder: Path, code: str, months: int) -> Columns:
    basis = riders.Basis.read(folder, code)
    v = riders.project(policy, basis, months)["BE"]
    out = _common(v, add(v["lump_sum"], v["waiver"]), _forward(folder, months))
    yearly = _schedule(folder, "ifrs17_renewal_expenses_rider")
    for t in range(months):
        month = policy.duration + t
        year = (month - 1) // 12 + 1
        anniversary = t > 0 and month > 0 and (month - 1) % 12 == 0
        fixed = yearly.get(("fixed_expenses", year), 0.0) if anniversary else 0.0
        share = yearly.get(("of_prem", year), 0.0)
        out["maintenance"].append(
            v["commissions"][t] + fixed * v["lives_begin"][t] + share * v["premiums"][t]
        )
        # The documented rate for each death of the life insured.
        out["claim_expense"].append(yearly.get(("claim_expenses", year), 0.0) * v["deaths"][t])
    # Critical illness and disability also insure the base premium of each month it falls due.
    waived = 0.0
    if code != "ACCIDENTAL_DEATH_RIDER":
        waived = policy.base_premium * basis.modal[policy.frequency]
    out["coverage"] = [
        (policy.cover + waived * policy.due(policy.duration + t)) * n if t else 0.0
        for t, n in enumerate(v["lives_end"])
    ]
    # Claimants whose premium is waived stay on the books, and so do lives that mature today.
    out["lives"] = out["covered"] = v["covered"]
    out["cover"] = [policy.cover] * months
    return out


def loan(policy: loans.Policy, folder: Path, code: str, months: int) -> Columns:
    v = loans.project(policy, loans.Basis.read(folder), months)["BE"]
    out = _common(v, add(v["death_benefits"], v["surrender_benefits"]), _forward(folder, months))
    yearly = _schedule(folder, "ifrs17_renewal_expenses_credit_life")
    for t in range(months):
        year = (policy.duration + t - 1) // 12 + 1
        # The credit life convention: a full year at step 1, then a twelfth of the next year.
        fixed = yearly[("fixed_expenses", 1)] if t == 1 else 0.0
        if t > 1:
            block = 2 + (t - 2) // 12
            while block > 2 and not yearly.get(("fixed_expenses", block)):
                block -= 1
            fixed = yearly.get(("fixed_expenses", block), 0.0) / 12 * v["lives_begin"][t]
        share = yearly.get(("of_prem", year), 0.0)
        out["maintenance"].append(v["commissions"][t] + fixed + share * v["premiums"][t])
        out["claim_expense"].append(yearly.get(("claim_expenses", year), 0.0) * v["deaths"][t])
    out["coverage"] = [
        cover * n if t else 0.0
        for t, (cover, n) in enumerate(zip(v["cover"], v["lives_end"], strict=True))
    ]
    out["lives"], out["covered"] = add(v["lives_end"], v["maturities"]), v["lives_end"]
    out["cover"], out["surrender_value"] = v["cover"], v["sv"]
    return out


Book = dict[str, tuple[date, riders.Policy | loans.Policy]]


def read_book(code: str, path: Path, valuation: date) -> Book:
    """Each policy by its number, with its start date."""
    loan_book = code == "CREDIT_LIFE"
    number, start = (
        ("Policy ID", "Policy start date") if loan_book else ("Policy Number", "Policy Start Date")
    )
    policies = (loans if loan_book else riders).Policy.read_all(path, valuation)
    return {
        row[number]: (date.fromisoformat(row[start]), policy)
        for row, policy in zip(_rows(path), policies, strict=True)
    }
