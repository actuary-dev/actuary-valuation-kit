"""The VM-22 reserves of a run against the second calculation, for both products in one run."""

import json
import math
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate
from tests.us import second_vm22 as second
from tests.us.annuity_engine import FIXED, INCOME, assumptions, contract
from tests.us.engine import Tables
from tests.us.test_us_annuity import fixed_row, income_row

VALUED = date(2034, 12, 31)
MOVED = "2026-07-01"
YIELD = "US Treasury 10 Year Yield - Coupon"
START = "Policy Start Date"
MILD = "mild_exclusion.csv"

# Issued before 2026, on both sides of the date of the move, and up to the valuation month.
FIXED_BOOK: tuple[dict[str, Any], ...] = (
    {START: "2024-03-01", "Credited Rate": 0.03},
    {START: "2026-06-01", "Credited Rate": 0.03},
    {START: MOVED, "Credited Rate": 0.03},
    {START: "2029-01-01", "Gender": "F"},  # the guarantee has one year left to run
    {START: "2030-01-01"},  # the guarantee ends on the valuation date
    {START: "2029-12-01", "Credited Rate": 0.06},  # a declared rate, one month after the guarantee
    {START: "2034-12-01", "Guarantee Period (Years)": 10, "Credited Rate": 0.065},
    {START: "2032-05-01", "Guarantee Period (Years)": 3, "Distribution Channel": 1},
    {START: "2030-02-01", "Contract Period (Years)": 5},  # one month left
    {START: "2033-08-01", "Minimum Rate": 0.04, "Account Value": 25000.0},
)
INCOME_BOOK: tuple[dict[str, Any], ...] = (
    {START: "2025-12-01"},
    {START: "2026-06-01", "Payment Timing": "Advance"},
    {START: MOVED},
    {START: "2034-12-01", "Payment Timing": "Advance"},
    {START: "2029-04-01", "Guarantee Period (Months)": 0, "Gender": "M"},
    {START: "2027-02-01", "Guarantee Period (Months)": 96},  # one guaranteed payment left
    {START: "2031-10-01", "Annuitant Status": "Deceased"},
    {START: "2033-08-01", "Guarantee Period (Months)": 240, "Age at Policy Start": 85},
    {START: "2032-05-01", "Age at Policy Start": 92, "Monthly Income": 2000.0},
)


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One run folder for both products, with 14 scenarios whose numbers are not consecutive."""
    root = tmp_path_factory.mktemp("vm22")
    generate(root / FIXED, FIXED, 40, 209)
    file = generate(root / INCOME, INCOME, 40, 209).parent / "reserves.json"
    config = json.loads(file.read_text())
    inputs = config["Inputs"]["Replace"]
    other = json.loads((root / FIXED / "reserves.json").read_text())["Inputs"]["Replace"]
    parameters = pl.read_csv(other["product_parameters"]["Path"]).filter(pl.col("product") == FIXED)
    own = Path(inputs["product_parameters"]["Path"])
    pl.concat([pl.read_csv(own), parameters]).write_csv(own)
    config["Inputs"]["Replace"] = other | inputs
    config |= {"Products_to_run": [FIXED, INCOME], "Valuation_Date": VALUED.isoformat()}
    file.write_text(json.dumps(config))
    scenarios = file.parent / "invented_scenarios.csv"
    pl.read_csv(scenarios).filter(pl.col("Scen") % 7 == 3).write_csv(scenarios)
    # The same 16 test scenarios with 30% of their moves away from 4.2%, so that both products pass.
    mild = 0.042 + 0.3 * (pl.col(YIELD) - 0.042)
    tested = pl.read_csv(file.parent / "invented_exclusion.csv")
    tested.with_columns(mild.alias(YIELD)).write_csv(file.parent / MILD)
    for code, row, book in ((FIXED, fixed_row, FIXED_BOOK), (INCOME, income_row, INCOME_BOOK)):
        rows = [row(number, **changes) for number, changes in enumerate(book)]
        pl.DataFrame(rows).write_csv(root / code / "policies.csv")
    return root


def coupons(path: Path) -> second.Scenarios:
    frame = pl.read_csv(path).sort("Scen", "TIME")
    return {key[0]: part[YIELD].to_list() for key, part in frame.group_by("Scen")}


def calculate(folder: Path, chosen: dict[str, Any]) -> second.Results:
    contracts = []
    for code in (FIXED, INCOME):
        tables = Tables(folder / code)
        for row in pl.read_csv(folder / code / "policies.csv").iter_rows(named=True):
            contracts.append(
                second.Contract(
                    row["Policy Number"],
                    contract(row, VALUED),
                    assumptions(tables, code, row, "reserving", 0),
                    date.fromisoformat(row[START]),
                )
            )
    settings = second.Settings(
        VALUED,
        chosen["Starting_Yield"],
        chosen["Asset_Term_Years"],
        chosen["Reinvestment_Spread"],
        chosen.get("Alternative_Spread"),
        chosen.get("Interest_Maintenance_Reserve"),
        date.fromisoformat(chosen["Principle_Based_From"]),
        chosen["Exclusion_Test"],
        chosen.get("Exclusion_Limit"),
        chosen.get("Improvement_Change"),
        tuple(chosen.get("Single_Scenario_Products", ())),
        chosen.get("Aggregate", False),
    )
    files = [
        folder / INCOME / chosen[name] for name in ("Scenario_File", "Exclusion_Scenario_File")
    ]
    return second.calculate(contracts, settings, *map(coupons, files))


STOCHASTIC, DETERMINISTIC, LAW = "STOCHASTIC_RESERVE", "DETERMINISTIC_RESERVE", "FORMULA_RESERVE"
NO_TESTS: dict[str, Any] = {"Exclusion_Test": False}
# Settings of the run, and the rule that the contracts of each product under VM-22 end with.
OPTIONS: dict[str, tuple[dict[str, Any], tuple[str, str]]] = {
    "each product, alternative mix": (
        NO_TESTS
        | {
            "Alternative_Spread": 0.004,
            "Interest_Maintenance_Reserve": {FIXED: 7000.0, INCOME: 3000.0},
        },
        (STOCHASTIC, STOCHASTIC),
    ),
    "together, own mix": (
        NO_TESTS | {"Aggregate": True, "Alternative_Spread": 0.02},
        (STOCHASTIC, STOCHASTIC),
    ),
    "together, surrender values decide": (
        NO_TESTS | {"Aggregate": True, "Interest_Maintenance_Reserve": {INCOME: 1e6}},
        (STOCHASTIC, STOCHASTIC),
    ),
    "both pass the exclusion test": (
        {"Exclusion_Scenario_File": MILD, "Exclusion_Limit": 0.06},
        (LAW, LAW),
    ),
    "one passes each test": (
        {
            "Exclusion_Limit": 0.06,
            "Single_Scenario_Products": [INCOME],
            "Aggregate": True,
            "Alternative_Spread": 0.004,
            "Interest_Maintenance_Reserve": {FIXED: 7000.0, INCOME: 3000.0},
        },
        (LAW, DETERMINISTIC),
    ),
    "every test fails": (
        {
            "Exclusion_Limit": 0.03,
            "Improvement_Change": 0.02,
            "Single_Scenario_Products": [INCOME],
            "Alternative_Spread": None,
        },
        (STOCHASTIC, STOCHASTIC),
    ),
}


@pytest.mark.parametrize("name", OPTIONS)
def test_every_amount_matches_the_second_calculation(folder: Path, tmp_path: Path, name: str):
    changes, rules = OPTIONS[name]
    file = folder / INCOME / "reserves.json"
    config = json.loads(file.read_text())
    chosen = config["US_Annuity_Reserves"] | {"Principle_Based_From": MOVED} | changes
    chosen = {key: value for key, value in chosen.items() if value is not None}
    changed = file.with_name("changed.json")
    changed.write_text(json.dumps(config | {"US_Annuity_Reserves": chosen}))
    run(changed, output=tmp_path)
    expected = calculate(folder, chosen)

    table = pl.read_csv(tmp_path / "us_reserves.csv")
    rows = {(row[0], row[1]): row[2:] for row in table.iter_rows()}
    assert len(rows) == table.height
    assert rows.pop(("", "NOT_COVERED"))[0] is None

    def matches(code: str, item: str, amount: float | None, *notes: str) -> None:
        found, note = rows.pop((code, item))
        assert found == pytest.approx(amount, rel=1e-9, abs=1e-10), (code, item)
        assert all(text in note for text in notes), (code, item, note)

    by_scenario = pl.read_csv(tmp_path / "us_scenario_reserves.csv") if expected.groups else None
    seen = 0
    for group in expected.groups:
        code, mix = " + ".join(group.products), group.chosen
        assert mix is not None and by_scenario is not None
        spread = "Alternative_Spread" if mix is group.alternative else "Reinvestment_Spread"
        scenario = f"Scenario {mix.allocation_scenario} "
        matches(code, group.rule, mix.reserve, f"{spread} of {mix.spread:g}", scenario)
        part = by_scenario.filter(pl.col("Product") == code)
        found = dict(part.select("Scenario", "Scenario_Reserve").iter_rows())
        assert found == pytest.approx(mix.scenario_reserves, rel=1e-9, abs=1e-6)
        seen += part.height
    assert by_scenario is None or seen == by_scenario.height

    for code, result in expected.products.items():
        tests = {
            "EXCLUSION_RATIO": result.exclusion,
            "SINGLE_SCENARIO_RATIO": result.single_scenario,
        }
        for item, test in tests.items():
            if test is not None:
                shift, scenario_number = test.largest
                improvement = f"{next(iter(test.largest_improvements.values())):g}"
                matches(
                    code,
                    item,
                    test.ratio,
                    f"{'Passed' if test.passes else 'Failed'} at a limit of {test.limit:g}",
                    f"scenario {scenario_number} with mortality improvement {improvement}.",
                )
    results = expected.products
    together = chosen.get("Aggregate", False)
    for codes in [list(results)] if together else [[code] for code in results]:
        code, parts = " + ".join(codes), [results[one] for one in codes]
        why = {
            "year of issue": "issued before 2026",
            "Principle_Based_From": "issued before Principle_Based_From",
            "exclusion test": "passed the exclusion test",
        }
        counts = [
            f"{count} {one} contracts {why[reason]}"
            for one in codes
            for reason, count in results[one].formula_counts.items()
        ]
        matches(code, LAW, math.fsum(part.formula_reserve or 0.0 for part in parts), *counts)
        matches(code, "MINIMUM_RESERVE", math.fsum(part.minimum_reserve or 0.0 for part in parts))
    assert not rows

    for code, book, rule in ((FIXED, FIXED_BOOK, rules[0]), (INCOME, INCOME_BOOK, rules[1])):
        held = pl.read_csv(tmp_path / f"{code}_reserve_by_policy.csv")
        assert held.height == len(book)
        assert held["Rule"].to_list() == [LAW, LAW] + [rule] * (len(book) - 2)
        for number, amount, found_rule in held.iter_rows():
            policy = expected.policies[number]
            assert found_rule == policy.rule, number
            assert amount == pytest.approx(policy.minimum_reserve, rel=1e-9, abs=1e-5), number


def test_a_ratio_equal_to_the_limit_fails(folder: Path, tmp_path: Path):
    file = folder / INCOME / "reserves.json"
    config = json.loads(file.read_text()) | {"Products_to_run": [FIXED]}
    settings = config["US_Annuity_Reserves"] | {"Principle_Based_From": MOVED}
    changed = file.with_name("limit.json")

    def tested(limit: float) -> tuple[float, str]:
        changed.write_text(
            json.dumps(config | {"US_Annuity_Reserves": settings | {"Exclusion_Limit": limit}})
        )
        run(changed, output=tmp_path)
        table = pl.read_csv(tmp_path / "us_reserves.csv")
        return table.filter(pl.col("Item") == "EXCLUSION_RATIO").select("Amount", "Note").row(0)

    ratio, note = tested(0.06)
    assert note.startswith("Passed")
    assert tested(ratio)[1].startswith("Failed")
    assert tested(math.nextafter(ratio, 1))[1].startswith("Passed")
