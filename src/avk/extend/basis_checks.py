"""The two proofs of a described reserving basis, written with the package.

The second calculation (`avk.extend.second_basis`) is copied with the settings of the description.
The hand calculation is for one invented policy that has a single month left, so that anyone can
repeat it with the tables of the example.
"""

import csv
import json
import pprint
from pathlib import Path
from typing import Any

from avk.extend import second_basis
from avk.extend.bases import Basis, read_basis
from avk.extend.packages import read_package
from avk.runtime.errors import ConfigError

HAND = "HAND"
# A new policy of one year with a single premium, 11 months before the valuation month.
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
    "Policy Number": HAND,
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
        **values,
    }


def write_basis_checks(folder: Path) -> None:
    """Add the hand policy to the example, and write everything in `checks/`."""
    package = read_package(folder)
    basis = read_basis(folder / "basis.toml")
    if basis.benefits:
        raise ConfigError("A basis with its own [benefits] formulas needs its own checks")
    if package.base not in TERMS:
        raise ConfigError(f"A basis for {package.base} needs its own checks")
    known = settings(basis, package.base)
    source = Path(second_basis.__file__).read_text(encoding="utf-8")
    empty = "BASIS: dict[str, Any] = {}\n"
    assert empty in source
    shown = f"BASIS: dict[str, Any] = {pprint.pformat(known, sort_dicts=False)}\n"
    checks = folder / "checks"
    _write(checks / "independent.py", source.replace(empty, shown))

    example = folder / "example"
    run = json.loads((example / "run.json").read_text(encoding="utf-8"))
    policies = _rows(example / "policies.csv")
    year, month = (int(part) for part in run["Valuation_Date"].split("-")[:2])
    start = f"{year}-{month - 10:02d}-01" if month > 10 else f"{year - 1}-{month + 2:02d}-01"
    hand = {**policies[0], **COMMON, **TERMS[package.base], "Policy Start Date": start}
    with (example / "policies.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, list(policies[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows([hand, *(row for row in policies if row["Policy Number"] != HAND)])
    tables = {p.stem: _rows(p) for p in (example / "basis").glob("*.csv")}
    figure, text = by_hand(basis, package.base, hand, tables)
    column = f"CASHFLOWS_RESERVE_PP_{basis.key.upper()}"
    _write(
        checks / "hand.csv",
        f"Column,Step,Value,Tolerance,Policy\n{column},0,{figure:.6f},0.0005,{HAND}\n",
    )
    _write(checks / "hand.md", text)


def by_hand(
    basis: Basis, base: str, hand: dict[str, str], tables: dict[str, list[dict[str, str]]]
) -> tuple[float, str]:
    """The reserve at the valuation date of the policy with one month left, step by step."""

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
    if basis.expenses:
        table = "expenses_nonpar_savings" if savings else "expenses_term"
        cost = value(table, section="renewal", field="claim_expenses") / (1 if savings else 100)
        benefit *= 1 + cost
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
    reserve = benefit / (1 + annual) ** (1 / 12)
    steps.append(
        f"{told} One month back: {benefit:.6f} / (1 + {annual:.6g})^(1/12) = {reserve:.6f}."
    )
    steps.append(
        "No premium is due any more"
        + (", and the renewal expenses start in the second year." if basis.expenses else ".")
    )
    if basis.floor == "surrender value":
        reserve = max(reserve, surrender)
        steps.append(f"The reserve is at least the surrender value, {surrender:,.2f}.")
    steps.append(f"The reserve is **{reserve:.4f}**.")
    lines = [
        f"# {basis.name}: one reserve by hand",
        "",
        f"Policy `{HAND}` of the example: one year, one premium, {hand['Policy Start Date']} to "
        "one month after the valuation date. So one month is left.",
        "",
        *(f"{number}. {step}" for number, step in enumerate(steps, 1)),
        "",
        "`checks/independent.py` works out every other policy and month a second time.",
    ]
    return reserve, "\n".join(lines) + "\n"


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
