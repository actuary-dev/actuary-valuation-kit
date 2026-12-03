"""UNIT_LINKED VFA settings validation and declared groups."""

import csv
import json

import polars as pl
import pytest
from test_stress_capital import PRESETS

from avk.api import ConfigError, InputError, check
from avk.demo.generate import generate


def measurement_config(folder, count=12):
    base = generate(folder, "UNIT_LINKED", count, 209)
    config = json.loads(base.read_text())
    config.update(Run_Type="IFRS17", Output_path=str(folder / "output/measurement"))
    config["IFRS17"] = {
        "Reporting_Months": 12,
        "Current_Curve": "reference_forward",
        "RA_Method": "ratio",
        "RA_Ratio": 0.08,
        "RI_RA_Ratio": 0.0,
    }
    return config


def write_run(folder, cfg):
    path = folder / "measurement.json"
    path.write_text(json.dumps(cfg))
    return path


def test_vfa_groups_without_locked_rates(tmp_path):
    config = measurement_config(tmp_path)
    path = tmp_path / "policies.csv"
    policies = pl.read_csv(path).with_columns(
        (pl.int_range(0, pl.len()) % 3).alias("Profitability Group")
    )
    policies.write_csv(path)
    report = check(write_run(tmp_path, config))
    assert report.measurement.measurement_model == "VFA"
    assert report.points.frame["Portfolio"].to_list() == policies["Portfolio"].to_list()
    assert report.points.frame["Issue Cohort"].cast(pl.String).to_list() == (
        report.measurement.groups["cohort"].to_list()
    )
    assert report.measurement.groups["profitability"].to_list() == (
        ["onerous", "no_significant_possibility", "other"] * 4
    )
    assert any("transition simplification" in note for note in report.notes)


@pytest.mark.parametrize(
    ("invalid", "message"),
    [
        ("policy", "policies_ul: Measurement Model must be VFA for IFRS17"),
        ("curve", "UNIT_LINKED: IFRS17.Current_Curve must be reference_forward"),
        ("source", "UNIT_LINKED: IFRS17 requires mc_fund_return_source = 0"),
        ("risk", "UNIT_LINKED: IFRS17 cost-of-capital RA excludes equity and interest shocks"),
    ],
)
def test_vfa_rejects_ineligible_inputs(tmp_path, invalid, message):
    config = measurement_config(tmp_path)
    settings = config["IFRS17"]
    if invalid == "policy":
        path = tmp_path / "policies.csv"
        pl.read_csv(path).with_columns(pl.lit("GMM").alias("Measurement Model")).write_csv(path)
    elif invalid == "curve":
        settings["Current_Curve"] = "roi"
    elif invalid == "source":
        path = tmp_path / "basis/product_parameters.csv"
        with path.open(newline="") as file:
            rows = list(csv.DictReader(file))
        parameter = next(
            row
            for row in rows
            if row["product"] == "UNIT_LINKED" and row["parameter"] == "mc_fund_return_source"
        )
        parameter["value"] = "1"
        with path.open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    else:
        settings.pop("RA_Ratio")
        settings.update(
            RA_Method="cost_of_capital", Stress_Set=str(PRESETS / "solvency_ii_unit_linked.yaml")
        )
    with pytest.raises((InputError, ConfigError)) as error:
        check(write_run(tmp_path, config))
    assert str(error.value) == message
