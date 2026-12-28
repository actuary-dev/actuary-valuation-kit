"""The two proofs of a described reserving basis, written with the package.

The second calculation (`avk.extend.second_basis`) is copied with the settings of the description.
The hand calculation is for one invented policy with two months left, one month after the valuation
date, so that anyone can repeat it with the tables of the example.
"""

import csv
import inspect
import json
import pprint
from pathlib import Path
from typing import Any

from avk.extend import annuity_basis, second_annuity, second_basis
from avk.extend.bases import ANNUITY, Basis, read_basis
from avk.extend.packages import read_package
from avk.runtime.errors import ConfigError

HAND = "HAND"
# A policy of one year with a single premium, which ends two months after the valuation date.
TERMS: dict[str, dict[str, str]] = {
    "TERM": {"Premium Amount": "300", "Sum Assured": "100000", "Smoking Status": "NS"},
    "NONPAR_SAVINGS": {
        "Premium Amount": "50000",
        "Maturity Sum Assured": "51000",
        "Death Sum Assured": "62500",
        "Premiums Paid to Date": "50000",
    },
}
COMMON = {
    "Policy Term (Years)": "1",
    "Premium Payment Term": "1",
    "Age at Policy Start": "45",
    "Gender": "M",
    "Premium Frequency": "1",
}


def settings(basis: Basis, base: str) -> dict[str, Any]:
    """What the second calculation needs to know of the description."""
    zero = ("mortality_margin", "lapse_margin", "expense_margin", "expense_inflation")
    values = {name.removeprefix(f"{basis.key}_"): v for name, v in basis.parameters.items()}
    return {
        **dict.fromkeys(zero, 0.0),
        "base": base,
        "key": basis.key,
        "method": basis.method,
        "floor": basis.floor,
        "held": basis.held,
        "curve": basis.curve,
        "lapses": basis.lapses,
        "expenses": basis.expenses,
        "commission": basis.commission,
        "reinsurance": basis.reinsurance,
        "capital": basis.capital,
        **values,
    }


def write_basis_checks(folder: Path) -> None:
    """Add the hand policy to the example, and write everything in `checks/`."""
    package = read_package(folder)
    basis = read_basis(folder / "basis.toml", package.base)
    if basis.benefits:
        raise ConfigError("A basis with its own [benefits] formulas needs its own checks")
    known = settings(basis, package.base)
    known = {"name": basis.name, **known}
    annuity, checks = package.base == ANNUITY, folder / "checks"
    source = inspect.getsource(second_annuity if annuity else second_basis)
    empty = "BASIS: dict[str, Any] = {}\n"
    assert empty in source
    shown = f"BASIS: dict[str, Any] = {pprint.pformat(known, sort_dicts=False)}\n"
    _write(checks / "independent.py", source.replace(empty, shown))

    example = folder / "example"
    run = json.loads((example / "run.json").read_text(encoding="utf-8"))
    policies = _rows(example / "policies.csv")
    year, month = (int(part) for part in run["Valuation_Date"].split("-")[:2])
    start = f"{year}-{month - 9:02d}-01" if month > 9 else f"{year - 1}-{month + 3:02d}-01"
    tables = {p.stem: _rows(p) for p in (example / "basis").glob("*.csv")}
    own = annuity_basis.hand_policy(tables) if annuity else {**COMMON, **TERMS[package.base]}
    hand = {**policies[0], **own, "Policy Number": HAND, "Policy Start Date": start}
    with (example / "policies.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, list(policies[0]), lineterminator="\n")
        writer.writeheader()
        extra = [{**hand, **annuity_basis.GUARANTEE}] if annuity else []
        own_rows = [hand, *extra]
        numbers = {row["Policy Number"] for row in own_rows}
        writer.writerows([*own_rows, *(r for r in policies if r["Policy Number"] not in numbers)])
    if annuity:
        figures, text = annuity_basis.by_hand(known, hand, tables)
    else:
        figures, text = by_hand(basis, package.base, hand, tables)
    lines = [
        f"CASHFLOWS_{name}_{basis.key.upper()},1,{figure:.6f},0.0005,{HAND}\n"
        for name, figure in figures.items()
    ]
    _write(checks / "hand.csv", "Column,Step,Value,Tolerance,Policy\n" + "".join(lines))
    _write(checks / "hand.md", text)


def by_hand(
    basis: Basis, base: str, hand: dict[str, str], tables: dict[str, list[dict[str, str]]]
) -> tuple[dict[str, float], str]:
    """The results one month after the valuation date, when one month is left, step by step."""

    def value(table: str, column: str = "value", **where: str) -> float:
        rows = [r for r in tables[table] if all(_same(r[k], v) for k, v in where.items())]
        if len(rows) != 1:
            raise ConfigError(f"The hand calculation finds {len(rows)} rows of {table}")
        return float(rows[0][column])

    known, savings = settings(basis, base), base == "NONPAR_SAVINGS"
    steps: list[str] = []
    rate = value("mortality", age="45", field="male")
    margin = known["mortality_margin"]
    loaded = min(rate * (1 + margin), 1.0)
    q = 1 - (1 - loaded) ** (1 / 12)
    steps.append(
        f"Death rate at age 45: {rate:.9f} a year. With the margin of {margin:.4g}: "
        f"{loaded:.9f}. For one month: 1 - (1 - {loaded:.9f})^(1/12) = {q:.10f}."
    )
    paid = float(hand["Premium Amount"])
    surrender = 0.0
    if savings:
        surrender = paid * value("surrender_values_nonpar_savings", year="1", key="1")
        multiple = value("product_parameters", parameter="death_benefit_premium_multiple")
        amount = float(hand["Death Sum Assured"])
        death = max(amount, multiple * paid, surrender)
        survivor = float(hand["Maturity Sum Assured"])
        steps.append(
            f"A death pays the largest of {amount:,.0f}, {multiple:g} x {paid:,.0f} and the "
            f"surrender value {surrender:,.0f}: {death:,.2f}. A survivor is paid {survivor:,.0f}."
        )
    else:
        death, survivor = float(hand["Sum Assured"]), 0.0
        steps.append(f"A death pays {death:,.0f}. A survivor is paid nothing.")
    benefit = q * death + (1 - q) * survivor
    steps.append(
        f"Expected at the end of the month: {q:.10f} x {death:,.2f} + {1 - q:.10f} x "
        f"{survivor:,.0f} = {benefit:.6f}."
    )
    settle = 1.0
    if basis.expenses:
        table = "expenses_nonpar_savings" if savings else "expenses_term"
        cost = value(table, section="renewal", field="claim_expenses") / (1 if savings else 100)
        settle = 1 + cost
        benefit *= settle
        steps.append(f"With {cost:.6g} of each claim to settle it: {benefit:.6f}.")
    if basis.curve is None:
        annual = known["interest_rate"]
        told = f"Interest: {annual:.6g} a year."
    else:
        curve = value("interest_rates", year="1", field=basis.curve)
        annual = max(curve + known["interest_margin"], known["interest_minimum"])
        told = (
            f"Interest: {curve:.6g} from the curve, plus {known['interest_margin']:.6g}, at "
            f"least {known['interest_minimum']:.6g}: {annual:.6g} a year."
        )
    back = (1 + annual) ** (1 / 12)
    before = benefit / back
    steps.append(
        f"{told} One month back: {benefit:.6f} / (1 + {annual:.6g})^(1/12) = {before:.6f}."
    )
    steps.append(
        "No premium is due any more"
        + (", and the renewal expenses start in the second year." if basis.expenses else ".")
    )

    def floored(reserve: float, what: str) -> float:
        if basis.floor == "surrender value":
            reserve = max(reserve, surrender)
            steps.append(f"The reserve is at least the surrender value, {surrender:,.2f}.")
        elif basis.floor == "zero":
            reserve = max(reserve, 0.0)
        steps.append(f"The reserve{what} is **{reserve:.4f}**.")
        return reserve

    figures: dict[str, float] = {}
    reserve = gross = floored(before, " before reinsurance" if basis.reinsurance else "")
    cede = not savings and (basis.reinsurance or basis.capital)
    limit = share = 0.0
    if cede:
        limit = value("product_parameters", parameter="Reinsurance Retention Limit abs")
        share = value("product_parameters", parameter="Reinsurance Retention Limit proportion")
    if basis.reinsurance:
        figures["GROSS_RESERVE_PP"] = gross
        above = max(death - limit - max(gross, 0.0), 0.0)
        ceded = above * share
        steps.append(
            f"The cover ceded in the last month is a share of {share:g} of what is above the "
            f"retention and this reserve: ({death:,.0f} - {limit:,.0f} - {gross:.4f}) x {share:g} "
            f"= {ceded:.4f}."
        )
        own = value("reinsurance_mortality", age="45", field="male")
        premium = 1 - (1 - own) ** (1 / 12)
        steps.append(
            f"The reinsurer's death rate at age 45 is {own:.9f} a year, {premium:.10f} for one "
            f"month. Its premium less the recovery expected on this basis: {ceded:.4f} x "
            f"({premium:.10f} - {q:.10f}) = {ceded * (premium - q):.6f}. One month back: "
            f"{ceded * (premium - q) / back:.6f}."
        )
        reserve = floored(before + ceded * (premium - q) / back, " after reinsurance")
    figures["RESERVE_PP"] = reserve
    if basis.capital:
        usual = 1 - (1 - rate) ** (1 / 12)
        leaves = 0.0
        if savings:
            channel = hand["Distribution Channel"]
            yearly = value("surrender_rates_nonpar_savings", year="1", channel=channel)
            leaves = 1 - (1 - yearly) ** (1 / 12)
        lives = (1 - usual) * (1 - leaves)
        steps.append(
            f"Capital needs the policies left after one month on best estimate: "
            f"(1 - {usual:.10f}) x (1 - {leaves:.10f}) = {lives:.10f}."
        )
        ceded = 0.0
        if cede:
            first = max((q * death * settle + (1 - q) * before) / back, 0.0)
            ceded = max(death - limit - first, 0.0) * share
            steps.append(
                f"The cover ceded in the first month uses the reserve at the valuation date: "
                f"({q:.10f} x {death:,.2f} x {settle:.6g} + {1 - q:.10f} x {before:.6f}) / "
                f"(1 + {annual:.6g})^(1/12) = {first:.6f}. So ({death:,.0f} - {limit:,.0f} - "
                f"{first:.6f}) x {share:g} = {ceded:.4f} is ceded."
            )
        held = max(reserve * lives, 0.0)
        risk = max(death * lives - held, 0.0)
        kept = max((death - ceded) * lives - held, 0.0)
        steps.append(
            f"The reserve of these policies is {held:.4f}. The sum at risk is {risk:.4f}, and "
            f"{kept:.4f} after reinsurance."
        )
        rule = {
            name: value("product_parameters", parameter=name)
            for name in (
                "reserve_capital_factor",
                "sum_at_risk_capital_factor",
                "reserve_reinsurance_credit_floor",
                "sum_at_risk_reinsurance_credit_floor",
                "target_capital_ratio",
            )
        }
        floors = (
            rule["reserve_reinsurance_credit_floor"],
            rule["sum_at_risk_reinsurance_credit_floor"],
        )
        credit = min(max(min(reserve / (gross + 1e-6), 1.0) if gross else 1.0, floors[0]), 1.0)
        share = max(min(kept / (risk + 1e-6), 1.0) if risk else 1.0, floors[1])
        steps.append(
            f"The share kept is {credit:.8f} of the reserve (at least {floors[0]:g}) and "
            f"{share:.8f} of the sum at risk (at least {floors[1]:g})."
        )
        a, b = rule["reserve_capital_factor"], rule["sum_at_risk_capital_factor"]
        ratio = rule["target_capital_ratio"]
        need = max((held * a * credit + risk * b * share) * ratio, 0.0)
        steps.append(
            f"The required capital is ({held:.4f} x {a:g} x {credit:.8f} + {risk:.4f} x {b:g} x "
            f"{share:.8f}) x {ratio:g} = **{need:.4f}**."
        )
        figures["REQUIRED_CAPITAL"] = need
    lines = [
        f"# {basis.name}: the figures by hand",
        "",
        f"Policy `{HAND}` of the example: one year, one premium, from "
        f"{hand['Policy Start Date']} to two months after the valuation date. The figures are "
        "for the end of the first month, when one month is left.",
        "",
        *(f"{number}. {step}" for number, step in enumerate(steps, 1)),
        "",
        "`checks/independent.py` works out every other policy and month a second time.",
    ]
    return figures, "\n".join(lines) + "\n"


def _same(held: str, wanted: str) -> bool:
    try:
        return float(held) == float(wanted)
    except ValueError:
        return held == wanted


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
