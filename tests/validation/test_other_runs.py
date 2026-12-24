"""Technical provisions, named cases and policy order, for the products each run offers."""

import json
from pathlib import Path

import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate

from . import gmm
from .book import CODES, OPENING, RA, RI_RA, Book, agree

STEP = ("Projection_Step",)


def output(files, name: str) -> pl.DataFrame:
    return pl.read_csv(next(f for f in files if f.name == name), infer_schema_length=None)


def moved(config: dict, folder: Path, change, name: str) -> None:
    """Use a changed copy of one input file, wherever the run file names it."""
    for entry in config["Inputs"]["Replace"].values():
        if Path(entry["Path"]).name == name:
            target = folder / f"changed_{name}"
            change(pl.read_csv(entry["Path"])).write_csv(target)
            entry["Path"] = str(target)


@pytest.mark.parametrize("code", CODES)
def test_technical_provisions_of_each_group(tmp_path, code):
    book = Book(tmp_path, code)
    config = book.config("capital") | {
        "Run_Type": "TechnicalProvisions",
        "Technical_Provisions": {
            "Basis_Version": "illustrative-2026.1",
            "Currency": "INR",
            "Current_Curve": "reference_forward",
            "Group_Field": "IFRS_Profitability",
        },
    }
    actual = output(run(book.write("provisions", config)).files, "technical_provisions.csv")
    number = "Policy ID" if code == "CREDIT_LIFE" else "Policy Number"
    policies = pl.read_csv(tmp_path / "policies.csv")
    label = dict(policies.select(number, "IFRS_Profitability").iter_rows())
    forward, amounts = book.forward(), {}
    for name, policy in book.project(OPENING).items():
        m = gmm.measure(policy.values, forward, RA, RI_RA)
        for group in (label[name], "Total"):
            for item, value in (
                ("gross_best_estimate", m.bel),
                ("reinsurance_recoverables", -m.ri_bel),
            ):
                amounts[group, item] = amounts.get((group, item), 0.0) + value
    expected = pl.DataFrame([{"Group": g, "Item": i, "AMOUNT": v} for (g, i), v in amounts.items()])
    chosen = actual.filter(pl.col("Item").is_in(expected["Item"].unique().implode()))
    agree(tmp_path, chosen, expected, ("Group", "Item"))


@pytest.mark.parametrize("code", ["TERM", "PARTICIPATING"])
def test_a_named_case_equals_a_run_on_the_changed_table(tmp_path, code):
    config = json.loads(generate(tmp_path, code, 12, 41).read_text())
    case = {"Name": "deaths", "Shocks": {"mortality": {"Multiplicative": 1.15}}}
    shocked = {**config, "Cases": [case]}
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(shocked))
    files = run(path, output=tmp_path / "cases").files
    changed = json.loads(json.dumps(config))
    # A mortality case moves the reinsurer's rate as well.
    for name in ("mortality.csv", "reinsurance_mortality.csv"):
        moved(changed, tmp_path, lambda t: t.with_columns(pl.col("value") * 1.15), name)
    path = tmp_path / "plain.json"
    path.write_text(json.dumps(changed))
    plain = run(path, output=tmp_path / "plain").files
    name = f"{code}_Base_aggregate_output.csv"
    in_case = [f for f in files if f.name.endswith("aggregate_output.csv") and "deaths" in str(f)]
    assert len(in_case) == 1, [str(f) for f in files]
    actual, expected = pl.read_csv(in_case[0]), output(plain, name)
    base = output([f for f in files if "deaths" not in str(f)], name)
    assert not base.equals(expected)
    if code == "PARTICIPATING":
        # Here a case leaves the reserving basis alone, and all that rests on the reserve.
        moving = ("DECREMENTS_", "OUTGO", "PREMIUM_INCOME", "LIABILITY_IF")
        columns = [
            c
            for c in expected.columns
            if c.endswith(("_BE", "_MC")) and any(name in c for name in moving)
        ]
        expected = expected.select(*STEP, *columns)
        assert len(columns) > 40
    agree(tmp_path, actual, expected, STEP)


@pytest.mark.parametrize("mode", ["measurement", "capital"])
@pytest.mark.parametrize("code", [*CODES, "PARTICIPATING", "UNIT_LINKED"])
def test_the_order_of_the_policies_changes_no_group_or_total(tmp_path, code, mode):
    generate(tmp_path, code, 24, 41)
    config = json.loads((tmp_path / f"{mode}.json").read_text())
    names = {
        "measurement": (
            f"{code}_IFRS17_group_output.csv",
            ("portfolio", "cohort", "profitability"),
        ),
        "capital": (f"{code}_StressCapital_aggregate_output.csv", STEP),
    }
    tables = []
    for turn in ("given", "reversed"):
        if turn == "reversed":
            for name in ("policies.csv", "ifrs_policies.csv"):
                moved(config, tmp_path, pl.DataFrame.reverse, name)
        path = tmp_path / f"{turn}.json"
        path.write_text(json.dumps(config))
        tables.append(output(run(path, output=tmp_path / turn).files, names[mode][0]))
    agree(tmp_path, tables[1], tables[0], names[mode][1])
