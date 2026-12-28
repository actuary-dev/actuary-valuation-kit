"""A product that a user makes from a built-in one gets the same figures as the original."""

import json

import polars as pl
import pytest

from avk.api import run
from avk.extend.create import new_package
from avk.extend.packages import on_trial, read_package


@pytest.mark.parametrize("base", ["UNIT_LINKED", "PARTICIPATING"])
def test_the_same_requirement_under_another_name(base, tmp_path, curve, monkeypatch):
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", str(tmp_path / "extensions.json"))
    folder = new_package(tmp_path, "made", base)
    source = folder / "example" / "run.json"
    settings = json.loads(source.read_text(encoding="utf-8"))
    settings |= {
        "Run_Type": "SolvencyII",
        "Solvency_II": {
            "Currency": "INR",
            "Curve": {"Path": str(curve)},
            "Capital": {"Bonus_Cut": 0.5 if base == "PARTICIPATING" else 0.0},
        },
    }
    tables = {}
    with on_trial(read_package(folder)):
        for code in ("MADE", base):
            if code == base:
                for table in source.parent.rglob("*.csv"):  # some name the product on each row
                    table.write_text(table.read_text("utf-8").replace("MADE", base), "utf-8")
            own = {"Products_to_run": [code], "Output_path": str(tmp_path / code)}
            source.write_text(json.dumps(settings | own), encoding="utf-8")
            run(source)
            for name in ("capital", "technical_provisions"):
                frame = pl.read_csv(tmp_path / code / f"solvency_ii_{name}.csv")
                tables[code, name] = frame.filter(Product="All").select("Item", "AMOUNT", "Remark")
    for name in ("capital", "technical_provisions"):
        mine, usual = tables["MADE", name], tables[base, name]
        assert mine["Item"].to_list() == usual["Item"].to_list()
        # Each year's change is projected on its own for MADE, and once for all years for the other.
        assert mine["AMOUNT"].to_list() == pytest.approx(usual["AMOUNT"].to_list(), rel=1e-9)
        assert mine["Remark"][0] == usual["Remark"][0].replace(base, "MADE") != ""
    items = dict(tables[base, "capital"].select("Item", "AMOUNT").iter_rows())
    assert items["solvency_capital_requirement"] > 0
