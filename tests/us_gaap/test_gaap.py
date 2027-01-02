"""Hand values and two successive month ends on invented books."""

import csv
import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import numpy as np
import polars as pl
import pytest
from numba import get_num_threads, set_num_threads

from avk.api import ConfigError, InputError, OutputError, check, run
from avk.demo.generate import generate
from avk.runs.capabilities import support
from avk.runs.readiness import run_kernels
from avk.runs.us_gaap_inputs import check_gaap

TERM, LIFE, INCOME = "US_TERM", "US_WHOLE_LIFE", "US_INCOME_ANNUITY"
CLOSE = "us_gaap_closing.csv"
HISTORY = "invented_gaap_history.csv"


def demo(folder: Path, code=TERM, count=8):
    generate(folder, code, count, 209)
    return folder / "us_gaap.json"


def change(file, **updates):
    cfg = json.loads(file.read_text())
    block = cfg["US_GAAP"]
    for key, value in updates.items():
        if key in cfg or key == "Cases":
            cfg[key] = value
        elif value is None:
            block.pop(key, None)
        else:
            block[key] = value
    file.write_text(json.dumps(cfg))


def value(file, destination="values"):
    folder = file.parent / destination
    result = run(file, output=folder)
    assert "premium deficiency" in result.notes[0]
    return pl.read_csv(folder / CLOSE).row(0, named=True)


def term(folder):
    file = demo(folder, count=1)
    path = folder / "policies.csv"
    row = pl.read_csv(path).row(0, named=True)
    row.update(
        {
            "Policy Start Date": "2024-12-01",
            "Premium Frequency": 12,
            "Premium Amount": 1000,
            "Sum Assured": 100000,
            "Mortality Rating": 1,
            "Policy Term (Years)": 10,
            "Premium Payment Term": 10,
            "Level Period (Years)": 10,
        }
    )
    pl.DataFrame([row]).write_csv(path)
    for name, rate in (("us_mortality", 0.012), ("lapse_rates_us_term", 0.0)):
        path = folder / "basis" / f"{name}.csv"
        pl.read_csv(path).with_columns(pl.lit(rate).alias("value")).write_csv(path)
    history = dict(
        Product=TERM, Issue_Year=2024, Group="All", Date="2025-12-31", AccB=200, AccP=2000, DAC=300
    )
    pl.DataFrame([history]).write_csv(folder / HISTORY)
    change(file, Locked_Rates={"2024": 0.03}, Projection_Term=10, Current_Curve=[0.05] * 10)
    return file


def test_level_mortality(tmp_path):
    file = term(tmp_path)
    row = value(file)
    # 13 complete months. 107 monthly premiums left, then no survival payment.
    survival = 0.988 ** (1 / 12)
    for label, i in (("Locked", 0.03), ("Current", 0.05)):
        v = (1 + i) ** (-1 / 12)
        annuity = (1 - (survival * v) ** 107) / (1 - survival * v)
        b = annuity * 100000 * 1.001 * (1 - survival) * v
        p = annuity * 87.5
        assert row["PVB_" + label] == pytest.approx(b, rel=1e-12)
        assert row["PVP_" + label] == pytest.approx(p, rel=1e-12)
        if label == "Locked":
            ratio = (200 + b) / (2000 + p)
            assert 0 < ratio < 1
            assert row["Net_Premium_Ratio"] == pytest.approx(ratio, rel=1e-12)
        assert row["LFPB_" + label] == pytest.approx(b - ratio * p)
    assert row["AOCI"] == row["LFPB_Current"] - row["LFPB_Locked"]
    assert row["DPL"] == 0
    for limit in ("Excess exit", "sales", "L0"):
        assert limit in row["Note"]


def test_cap_floor_and_transition(tmp_path):
    file = term(tmp_path)
    path = tmp_path / HISTORY
    base = pl.read_csv(path)
    base.with_columns(pl.lit(10000).alias("AccB")).write_csv(path)
    capped = value(file)
    assert capped["Net_Premium_Ratio"] == 1
    assert capped["LFPB_Locked"] == capped["PVB_Locked"] - capped["PVP_Locked"] > 0
    base.drop("AccB", "AccP").with_columns(pl.lit(1200).alias("L0")).write_csv(path)
    assert value(file)["LFPB_Locked"] == pytest.approx(1200)
    base.drop("AccB", "AccP").with_columns(pl.lit(20000).alias("L0")).write_csv(path)
    with pytest.raises(InputError, match="L0"):
        value(file)
    policy = tmp_path / "policies.csv"
    pl.read_csv(policy).with_columns(pl.lit(2000).alias("Premium Amount")).write_csv(policy)
    base.with_columns(pl.lit(5000).alias("AccB")).write_csv(path)
    row = value(file)
    assert row["LFPB_Locked"] == row["LFPB_Current"] == 0
    base.drop("AccB", "AccP").with_columns(pl.lit(1).alias("L0")).write_csv(path)
    change(file, Current_Curve=[0.2] * 10)
    row = value(file)
    assert row["LFPB_Locked"] == pytest.approx(1)
    assert row["LFPB_Current"] == 0


def test_spot_curve_does_not_change_income(tmp_path):
    file = term(tmp_path)
    flat = value(file)
    change(file, Current_Curve=[0.0] + [0.05] * 9)
    row = value(file, "curve")
    for name in ("Net_Premium_Ratio", "LFPB_Locked", "DAC", "DPL"):
        assert row[name] == flat[name]
    # No discount in year one. Over year two the discount falls to 1/1.05².
    survival = 0.988 ** (1 / 12)
    v = [1.05 ** (-max(0, min(t, 2 * (t - 12))) / 12) for t in range(108)]
    b = 100100 * (1 - survival) * sum(survival**t * v[t + 1] for t in range(107))
    p = 87.5 * sum(survival**t * v[t] for t in range(107))
    assert row["PVB_Current"] == pytest.approx(b, rel=1e-12)
    assert row["PVP_Current"] == pytest.approx(p, rel=1e-12)


def test_cap_is_applied_after_grouping(tmp_path):
    file = term(tmp_path)
    path = tmp_path / "policies.csv"
    policy = pl.read_csv(path).row(0, named=True)
    pl.DataFrame(
        [
            policy | {"Segment": "A"},
            policy | {"Segment": "B", "Policy Number": "B", "Premium Amount": 3000},
        ]
    ).write_csv(path)
    path = tmp_path / HISTORY
    history = pl.read_csv(path).row(0, named=True)
    pl.DataFrame([history | {"AccB": 5000}]).write_csv(path)
    pooled = value(file)
    assert pooled["Net_Premium_Ratio"] < 1
    assert pooled["LFPB_Locked"] == 0
    change(file, Group_Field="Segment")
    pl.DataFrame(
        [
            history | {"Group": "A", "AccB": 5000, "AccP": 1000},
            history | {"Group": "B", "AccB": 0, "AccP": 1000},
        ]
    ).write_csv(path)
    split = value(file, "segments")
    assert split["Group"] == "A"
    assert split["Net_Premium_Ratio"] == 1
    assert split["LFPB_Locked"] > 0


@pytest.mark.parametrize("advance", [True, False])
def test_single_premium(tmp_path, advance):
    file = demo(tmp_path, INCOME, 1)
    path = tmp_path / "policies.csv"
    row = pl.read_csv(path).row(0, named=True)
    row.update(
        {
            "Policy Start Date": "2026-12-01",
            "Annuitant Status": "Deceased",
            "Guarantee Period (Months)": 4,
            "Single Premium": 500,
            "Monthly Income": 100,
            "Payment Timing": "Advance" if advance else "Arrears",
        }
    )
    pl.DataFrame([row]).write_csv(path)
    actual = dict(
        Product=INCOME,
        Issue_Year=2026,
        Group="All",
        Date="2026-12-31",
        First_Sale="2026-12-31",
        Premiums=500,
        Advance=100 if advance else 0,
        Benefits=0 if advance else 100,
        Units=100,
        Deferrable=40,
    )
    pl.DataFrame([actual]).write_csv(tmp_path / "paid.csv")
    change(file, Opening_Table=None, Actuals="paid.csv", Locked_Rates={"2026": 0.06})
    result = value(file)
    g = 1.06 ** (1 / 12)
    paid = 100 * g if advance else 100
    pv = paid * (g**-1 + g**-2 + g**-3)
    ratio = (paid + pv) / (500 * g)
    assert result["Net_Premium_Ratio"] == pytest.approx(ratio, rel=1e-12)
    assert result["LFPB_Locked"] == pytest.approx(pv)
    assert result["DPL"] == pytest.approx((1 - ratio) * 500 * g * pv / (pv + paid))
    assert result["DAC"] == 30


def actuals(folder, dates):
    data = [
        dict(
            Product=TERM,
            Issue_Year=2024,
            Group="All",
            Date=d,
            Premiums=87.5,
            Advance=0,
            Benefits=20,
            Units=100000,
            Deferrable=15,
        )
        for d in dates
    ]
    pl.DataFrame(data).write_csv(folder / "actuals.csv")


def reconcile(folder):
    with (folder / "us_gaap_movement.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert {r["Balance"] for r in rows} == {"LFPB", "DPL", "DAC"}
    for row in rows:
        amounts = [Decimal(n) for n in list(row.values())[4:]]
        assert sum(amounts[:-3]) == amounts[-3]
        assert amounts[-3] + amounts[-2] == amounts[-1]
    return rows


def test_split_and_movement(tmp_path):
    file = term(tmp_path)
    dates = ["2026-01-31", "2026-02-28"]
    actuals(tmp_path, dates)
    change(file, Valuation_Date=dates[1], Actuals="actuals.csv")
    both = value(file)
    actuals(tmp_path, dates[:1])
    change(file, Valuation_Date=dates[0])
    first = value(file, "prior")
    actuals(tmp_path, dates[1:])
    change(file, Valuation_Date=dates[1], Opening_Table=None, Opening_Folder="prior")
    split = value(file, "later")
    change(file, Opening_Folder=None, Opening_Table=f"prior/{CLOSE}")
    assert value(file, "from_table") == split
    assert not (tmp_path / "from_table/us_gaap_movement.csv").exists()
    change(file, Opening_Folder="prior", Opening_Table=None)
    for name in ("AccB", "AccP", "Net_Premium_Ratio", "LFPB_Locked", "LFPB_Current"):
        assert split[name] == both[name]
    g = 1.03 ** (1 / 12)
    assert split["AccB"] == pytest.approx((200 * g + 20) * g + 20)
    assert split["AccP"] == pytest.approx(((2000 + 87.5) * g + 87.5) * g)
    rows = reconcile(tmp_path / "later")
    assert all(float(r["Assumptions"]) == 0 for r in rows)
    assert float(rows[0]["Opening"]) == round(first["LFPB_Locked"], 2)
    assert float(rows[0]["Benefits"]) == -20
    assert float(rows[2]["Deferrable"]) == 15
    basis = tmp_path / "basis/us_mortality.csv"
    pl.read_csv(basis).with_columns(pl.lit(0.02).alias("value")).write_csv(basis)
    value(file, "changed")
    rows = reconcile(tmp_path / "changed")
    assert float(rows[0]["Assumptions"]) > 0
    assert float(rows[2]["Assumptions"]) == 0


@pytest.mark.parametrize("code", [TERM, LIFE, INCOME])
def test_threads_and_batches(tmp_path, code):
    file = demo(tmp_path, code, 24)
    assert support(code, "USGAAP", basis="be", output="LFPB_Current").supported
    assert len(run_kernels(file)) == 1
    if code == TERM:
        # Cross the 1024 policy reduction boundary in one issue year.
        path = tmp_path / "policies.csv"
        one = pl.read_csv(path).head(1)
        pl.concat([one] * 1030).with_row_index("id").with_columns(
            pl.col("id").cast(pl.String).alias("Policy Number")
        ).write_csv(path)
        path = tmp_path / HISTORY
        pl.read_csv(path).filter(
            pl.col("Issue_Year") == int(one["Policy Start Date"][0][:4])
        ).write_csv(path)
    original = get_num_threads()
    results = []
    try:
        for threads, batch in ((1, 8), (3, 8), (3, 4096)):
            set_num_threads(threads)
            change(file, Batch_Size=batch)
            result = run(file, output=tmp_path / f"out-{threads}-{batch}")
            results.append({p.name: p.read_bytes() for p in result.files})
        assert results[0] == results[1] == results[2]
        if code == LIFE:
            rows = pl.read_csv(tmp_path / "out-1-8" / CLOSE)
            assert rows["DPL"].max() > 0
            assert rows.filter(pl.col("AccLP") == 0)["DPL"].sum() == 0
    finally:
        set_num_threads(original)


@pytest.mark.parametrize(
    ("code", "supported"),
    [
        ("US_FIXED_ANNUITY", True),
        ("US_UNIVERSAL_LIFE", True),
        ("TERM", False),
        ("PARTICIPATING", False),
    ],
)
def test_products(code, supported):
    assert support(code, "USGAAP").supported is supported


def test_traditional_liabilities_require_a_deterministic_scenario(tmp_path):
    file = term(tmp_path)
    report = check(file)
    report.scenarios = replace(report.scenarios, measure="real_world")
    with pytest.raises(ConfigError, match="deterministic"):
        check_gaap(report, tmp_path)


def test_check_rejects_an_unsupported_product(tmp_path):
    file = demo(tmp_path)
    change(file, Products_to_run=["TERM"])
    with pytest.raises(ConfigError, match=r"USGAAP does not value TERM\b"):
        check(file)


def test_accumulation_must_stay_finite(tmp_path):
    file = term(tmp_path)
    path = tmp_path / HISTORY
    pl.read_csv(path).with_columns(pl.lit(1.79e308).alias("AccP")).write_csv(path)
    actuals(tmp_path, ["2026-01-31"])
    change(file, Locked_Rates={"2024": 0.12}, Valuation_Date="2026-01-31", Actuals="actuals.csv")
    with np.errstate(over="ignore"), pytest.raises(InputError, match="not finite"):
        value(file)


def test_write_failure(tmp_path):
    file = term(tmp_path)
    with patch("avk.runs.us_gaap.CsvSink.write_table", side_effect=OSError("disk full")):
        with pytest.raises(OutputError, match="Cannot write the US GAAP results"):
            value(file)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"Opening_Table": None}, "AccB and AccP or L0"),
        ({"Opening_Folder": "prior"}, "Choose one"),
        ({"Opening_Table": "absent.csv"}, "Cannot read"),
        ({"Group_Field": "Missing"}, "Group_Field"),
        ({"Locked_Rates": {}}, "Locked_Rates"),
        ({"Locked_Rates": {"2024": -1}}, "Locked_Rates"),
        ({"Current_Curve": [0.05]}, "Current_Curve"),
        ({"Current_Curve": [-1] * 10}, "Current_Curve"),
        ({"Current_Curve": [float("inf")] * 10}, "Current_Curve"),
        ({"Valuation_Date": "2025-12-30"}, "month end"),
        ({"Valuation_Date": "2026-01-31"}, "monthly Actuals"),
        ({"Cases": []}, "Remove Cases"),
        ({"US_GAAP": None}, "requires US_GAAP"),
        ({"Run_Type": "Valuation"}, "requires US_GAAP"),
        ({"Group_By": ["Gender"]}, "Group_By"),
        ({"Opening_Date": "2024-12-31"}, "Choose one"),
        ({"Opening_Table": None, "Opening_Date": "2024-12-20"}, "month end"),
    ],
)
def test_settings(tmp_path, settings, message):
    file = term(tmp_path)
    change(file, **settings)
    with pytest.raises((ConfigError, InputError), match=message):
        check(file)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"AccP": -1}, "AccP"),
        ({"AccB": "nan"}, "AccB"),
        ({"AccP": None}, "number in AccP"),
        ({"DAC": -2}, "DAC"),
        ({"AccLP": 1}, "limited payments"),
        ({"L0": 1}, "never both"),
        ({"Issue_Year": 2026}, "Keep issue years separate"),
        ({"Issue_Year": "all"}, "Issue_Year"),
        ({"Locked_Rate": 0.5}, "unchanged"),
        ({"Date": "2026-02-28"}, "earlier month"),
        ({"Group": ""}, "nonblank"),
        ({"Product": "US_WHOLE_LIFE"}, "opening group|Opening_Table"),
        ({"Date": "2025-12-15"}, "month ends"),
    ],
)
def test_opening(tmp_path, updates, message):
    file = term(tmp_path)
    path = tmp_path / HISTORY
    row = pl.read_csv(path).row(0, named=True)
    pl.DataFrame([row | updates]).write_csv(path)
    with pytest.raises(InputError, match=message):
        check(file)


def test_same_label_never_pools_years(tmp_path):
    file = term(tmp_path)
    path = tmp_path / "policies.csv"
    row = pl.read_csv(path).row(0, named=True)
    pl.DataFrame([row, row | {"Policy Number": "B", "Policy Start Date": "2023-12-01"}]).write_csv(
        path
    )
    change(file, Locked_Rates={"2023": 0.04, "2024": 0.03}, Group_Field="Gender")
    path = tmp_path / HISTORY
    history = pl.read_csv(path).row(0, named=True) | {"Group": row["Gender"]}
    pl.DataFrame([history]).write_csv(path)
    with pytest.raises(InputError, match="Keep issue years separate"):
        check(file)
    pl.DataFrame([history, history]).write_csv(path)
    with pytest.raises(InputError, match="one opening row"):
        check(file)
    pl.DataFrame([history, history | {"Issue_Year": 2023}]).write_csv(path)
    value(file)
    assert pl.read_csv(tmp_path / "values" / CLOSE)["Issue_Year"].to_list() == [2023, 2024]


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"Issue_Year": 2023}, "Match Actuals"),
        ({"Date": "2026-02-28"}, "Check Date"),
        ({"New": 1}, "Check Date"),
        ({"Advance": 1}, "Advance"),
        ({"Deferrable": -1}, "Deferrable"),
        ({"Limited_Units": 5}, "Limited_Units"),
        ({"Premiums": None}, "number in Premiums"),
    ],
)
def test_actuals_refused(tmp_path, updates, message):
    file = term(tmp_path)
    when = "2026-01-31"
    actuals(tmp_path, [when])
    change(file, Valuation_Date=when, Actuals="actuals.csv")
    path = tmp_path / "actuals.csv"
    pl.DataFrame([pl.read_csv(path).row(0, named=True) | updates]).write_csv(path)
    with pytest.raises(InputError, match=message):
        check(file)


def test_wrong_dates_and_blank_group(tmp_path):
    file = term(tmp_path)
    path = tmp_path / "policies.csv"
    pl.read_csv(path).with_columns(pl.lit(" ").alias("Segment")).write_csv(path)
    change(file, Group_Field="Segment")
    with pytest.raises(InputError, match="Fill Group_Field"):
        check(file)
    change(
        file,
        Valuation_Date="2024-10-31",
        Opening_Table=None,
        Projection_Term=11,
        Current_Curve=[0.05] * 11,
    )
    with pytest.raises(InputError, match="in force"):
        check(file)


def test_settled_and_missing_groups(tmp_path):
    file = term(tmp_path)
    path = tmp_path / HISTORY
    frame = pl.read_csv(path)
    frame.clear().write_csv(path)
    with pytest.raises(InputError, match="Supply group rows"):
        check(file)
    pl.concat([frame, frame.with_columns(pl.lit("Other").alias("Group"))]).write_csv(path)
    with pytest.raises(InputError, match="final settlement"):
        check(file)
    frame.with_columns(pl.lit("Other").alias("Group")).write_csv(path)
    change(file, Group_Field="Gender")
    with pytest.raises(InputError, match="opening group|Opening_Table"):
        check(file)


def test_mixed_sales_and_termination(tmp_path):
    file = term(tmp_path)
    path = tmp_path / "policies.csv"
    life = pl.read_csv(path).row(0, named=True)
    life["Policy Start Date"] = "2025-01-01"
    pl.DataFrame([life]).write_csv(path)
    history = tmp_path / HISTORY
    pl.read_csv(history).with_columns(
        pl.lit(2025).alias("Issue_Year"), pl.lit("2025-10-31").alias("Date")
    ).write_csv(history)
    change(file, Valuation_Date="2025-10-31", Locked_Rates={"2025": 0.03, "2026": 0.04})
    value(file, "oct")
    sale = life | {"Policy Number": "B", "Policy Start Date": "2025-11-01"}
    pl.DataFrame([life, sale]).write_csv(path)
    change(
        file,
        Opening_Table=None,
        Opening_Folder="oct",
        Actuals="actuals.csv",
        Valuation_Date="2025-11-30",
    )
    actuals(tmp_path, ["2025-11-30"])
    paid = tmp_path / "actuals.csv"
    actual = pl.read_csv(paid).row(0, named=True) | {"Issue_Year": 2025}
    pl.DataFrame([actual]).write_csv(paid)
    with pytest.raises(InputError, match="New"):
        check(file)
    pl.DataFrame(
        [
            actual | {"New": 0, "First_Sale": None},
            actual | {"New": 1, "Deferrable": 200, "First_Sale": actual["Date"]},
        ]
    ).write_csv(paid)
    value(file, "nov")
    rows = reconcile(tmp_path / "nov")
    assert float(rows[2]["New_Business"]) > 0
    rates = tmp_path / "basis/invented_us_valuation_rates.csv"
    table = pl.read_csv(rates)
    pl.concat([table, table.tail(3).with_columns((pl.col("year") + 1).alias("year"))]).write_csv(
        rates
    )
    sale["Policy Number"] = "C"
    sale["Policy Start Date"] = "2026-01-01"
    pl.DataFrame([sale]).write_csv(path)
    dec = actual | {"Date": "2025-12-31"}
    jan = actual | {"Date": "2026-01-31"}
    pl.DataFrame([dec, jan, jan | {"Issue_Year": 2026, "First_Sale": jan["Date"]}]).write_csv(paid)
    change(file, Opening_Folder="nov", Valuation_Date=jan["Date"])
    result = value(file, "jan")
    assert result["Policies"] == result["DAC"] == result["LFPB_Locked"] == 0
    rows = reconcile(tmp_path / "jan")
    assert len(rows) == 6
    assert float(rows[2]["Exit_Write_Off"]) < 0
    change(file, Opening_Folder="jan", Valuation_Date="2026-02-28")
    pl.DataFrame([jan | {"Date": "2026-02-28", "Issue_Year": 2026}]).write_csv(paid)
    carried = value(file, "feb")
    assert carried["Issue_Year"] == 2025
    assert carried["AccP"] == pytest.approx(result["AccP"] * 1.03 ** (1 / 12))


def test_swapped_groups_and_optional_cells(tmp_path):
    file = term(tmp_path)
    for name in ("policies.csv", HISTORY):
        path = tmp_path / name
        row = pl.read_csv(path).row(0, named=True)
        pl.DataFrame(
            [
                row
                | (
                    {"Group": label, "AccLP": None, "AccU": None}
                    if name == HISTORY
                    else {"Policy Number": label, "Segment": label, "Other": other}
                )
                for label, other in (("A", "B"), ("B", "A"))
            ]
        ).write_csv(path)
    change(file, Group_Field="Segment")
    value(file, "prior")
    actuals(tmp_path, ["2026-01-31"])
    paid = tmp_path / "actuals.csv"
    row = pl.read_csv(paid).row(0, named=True)
    pl.DataFrame(
        [
            row | {"Group": label, "New": flag, "Limited_Units": None}
            for label, flag in (("A", 0), ("B", None))
        ]
    ).write_csv(paid)
    change(
        file,
        Opening_Table=None,
        Opening_Folder="prior",
        Actuals=paid.name,
        Valuation_Date=row["Date"],
    )
    check(file)
    change(file, Group_Field="Other")
    with pytest.raises(InputError, match="Group_Field"):
        check(file)
    change(file, Group_Field="Segment")
    path = tmp_path / "policies.csv"
    pl.read_csv(path).with_columns(pl.col("Other").alias("Segment")).write_csv(path)
    with pytest.raises(InputError, match="group"):
        check(file)


def test_sales_before_first_survivor(tmp_path):
    file = term(tmp_path)
    path = tmp_path / "policies.csv"
    pl.read_csv(path).with_columns(
        pl.lit("2025-02-01").alias("Policy Start Date"), pl.lit("All").alias("Segment")
    ).write_csv(path)
    change(
        file,
        Group_Field="Segment",
        Opening_Table=None,
        Opening_Date="2024-12-31",
        Valuation_Date="2025-02-28",
        Locked_Rates={"2025": 0},
        Actuals="actuals.csv",
        Projection_Term=11,
        Current_Curve=[0] * 11,
    )
    actuals(tmp_path, ["2025-01-31", "2025-02-28"])
    paid = tmp_path / "actuals.csv"
    data = pl.read_csv(paid).with_columns(
        Issue_Year=pl.lit(2025),
        First_Sale=pl.lit("2025-01-31"),
        Premiums=pl.lit(500),
        Benefits=pl.lit(400),
    )
    data.tail(1).write_csv(paid)
    with pytest.raises(InputError, match="monthly Actuals"):
        check(file)
    pl.concat([data, data.with_columns(Group=pl.lit("Exited"))]).write_csv(paid)
    row = value(file)
    assert (row["AccP"], row["AccB"]) == (1000, 800)
    exited = pl.read_csv(tmp_path / "values" / CLOSE).row(1, named=True)
    assert exited["AccP"] == 1000 and exited["Policies"] == exited["DAC"] == 0
    # A March sale under the settled key must still use January and February.
    book = pl.read_csv(path, schema_overrides={"Policy Number": pl.String})
    pl.concat(
        [
            book,
            book.with_columns(
                Segment=pl.lit("Exited"),
                **{"Policy Start Date": pl.lit("2025-03-01"), "Policy Number": pl.lit("C")},
            ),
        ]
    ).write_csv(path)
    march = data.tail(1).with_columns(
        Date=pl.lit("2025-03-31"), First_Sale=pl.lit(None, dtype=pl.String)
    )
    pl.concat(
        [march, march.with_columns(Group=pl.lit("Exited"), First_Sale=pl.col("Date"))]
    ).write_csv(paid)
    change(file, Opening_Date=None, Opening_Folder="values", Valuation_Date="2025-03-31")
    value(file, "march")
    reopened = pl.read_csv(tmp_path / "march" / CLOSE).row(1, named=True)
    assert (reopened["AccP"], reopened["AccB"]) == (1500, 1200)


def test_small_arrears_are_kept(tmp_path):
    from avk.runs.check import run_factory
    from avk.runs.us_gaap import _future, gaap_kernel

    file = demo(tmp_path, INCOME, 1)
    path = tmp_path / "policies.csv"
    policy = pl.read_csv(path).row(0, named=True) | {
        "Policy Start Date": "2026-01-01",
        "Annuitant Status": "Deceased",
        "Guarantee Period (Months)": 24,
    }
    pl.DataFrame(
        [
            policy | {"Policy Number": timing, "Payment Timing": timing, "Monthly Income": amount}
            for timing, amount in (("Advance", 1e15), ("Arrears", 0.01))
        ]
    ).write_csv(path)
    pl.DataFrame(
        [dict(Product=INCOME, Issue_Year=2026, Group="All", Date="2026-12-31", AccB=0, AccP=0)]
    ).write_csv(tmp_path / HISTORY)
    change(file, Locked_Rates={"2026": 0})
    report = check(file)
    kernel = gaap_kernel(run_factory(report.config), report.config.device).load()
    flows = _future(report, kernel, report.gaap_groups[0].policies)
    assert flows.benefits[0] == 0.01


def test_exit_and_replacement_movements(tmp_path):
    file = demo(tmp_path, INCOME, 1)
    path = tmp_path / "policies.csv"
    policy = pl.read_csv(path).row(0, named=True) | {
        "Policy Start Date": "2026-01-01",
        "Annuitant Status": "Deceased",
        "Guarantee Period (Months)": 3,
        "Monthly Income": 101,
        "Payment Timing": "Advance",
        "Policy Number": "A",
    }
    pl.DataFrame([policy]).write_csv(path)
    key = dict(Product=INCOME, Issue_Year=2026, Group="All")
    pl.DataFrame([dict(key, Date="2026-01-31", AccB=99, AccP=600, DAC=100)]).write_csv(
        tmp_path / HISTORY
    )
    years = json.loads(file.read_text())["Projection_Term"]
    change(
        file,
        Valuation_Date="2026-01-31",
        Locked_Rates={"2026": 1.01**12 - 1},
        Current_Curve=[0] * years,
    )
    value(file, "prior")
    pl.DataFrame([policy | {"Policy Start Date": "2026-02-01", "Policy Number": "B"}]).write_csv(
        path
    )
    actual = dict(key, Date="2026-02-28", Advance=101, Benefits=0, Units=101)
    change(
        file,
        Opening_Table=None,
        Opening_Folder="prior",
        Actuals="paid.csv",
        Valuation_Date=actual["Date"],
    )
    for cost in (0, 90):
        pl.DataFrame(
            [
                dict(actual, New=0, Premiums=0, Deferrable=20, First_Sale=None),
                dict(actual, New=1, Premiums=600, Deferrable=cost, First_Sale=actual["Date"]),
            ]
        ).write_csv(tmp_path / "paid.csv")
        assert value(file)["DAC"] == pytest.approx(cost * 2 / 3)
    # Opening PV is 101 + 100. Release is one per unit. Each roll earns 1 on 100.
    # Closing DPL is 201 * (1212 / 505.01 - 1). Half the expected service elapsed.
    rows = reconcile(tmp_path / "values")
    assert [[float(x) for x in list(r.values())[4:]] for r in rows] == [
        [201, 0, -101, 201, 1, 0, -101, 0, 0, 0, 0, 201, 1, 202],
        [201, 0, -101, 281.39, 1, 0, 0, -101, 0, 0, 0, 281.39, 0, 281.39],
        [100, 0, 0, 60, 0, 0, 0, 0, 20, -60, -60, 60, 0, 60],
    ]
    snapshot = tmp_path / "prior/US_INCOME_ANNUITY_us_gaap_policies.csv"
    saved = pl.read_csv(snapshot)
    past_cutoff = saved.with_columns(
        Annuitant_Alive=pl.lit(1),
        Age_at_Entry=pl.col("Terminal_Age").cast(pl.Int64) - 1,
        Duration_in_Months=pl.lit(13),
        Issue_Year=pl.lit(2025),
        Guarantee_Months=pl.lit(24),
    )
    past_cutoff.write_csv(snapshot)
    with pytest.raises(InputError, match="terminal"):
        check(file)
    for name, amount in (("Guarantee_Months", 1), ("Terminal_Age", 71)):
        saved.with_columns(pl.lit(amount).alias(name)).write_csv(snapshot)
        with pytest.raises(InputError, match="terminal|guarantee"):
            check(file)


def test_excess_exits(tmp_path):
    file = term(tmp_path)
    table = tmp_path / "basis/us_mortality.csv"
    pl.read_csv(table).with_columns(pl.lit(0.0).alias("value")).write_csv(table)
    path = tmp_path / "policies.csv"
    policy = pl.read_csv(path).row(0, named=True)
    ten = pl.DataFrame([policy | {"Policy Number": f"T{i}"} for i in range(10)])
    ten.write_csv(path)
    change(file, Valuation_Date="2025-12-31")
    value(file, "prior")
    ten.head(4).write_csv(path)
    row = dict(Product=TERM, Issue_Year=2024, Group="All", Date="2026-01-31")
    row.update(Premiums=10000, Advance=0, Benefits=0, Units=1_000_000, Deferrable=21)
    pl.DataFrame([row]).write_csv(tmp_path / "paid.csv")
    change(file, Valuation_Date=row["Date"], Actuals="paid.csv")
    # 13 of 120 months are complete at opening. An opening table alone pools the cost.
    assert value(file)["DAC"] == pytest.approx(321 * 424 / 434)
    change(file, Opening_Table=None, Opening_Folder="prior")
    # On schedule 321 falls by 3 to 318. Four of ten expected policies remain.
    assert value(file)["DAC"] == pytest.approx(127.2)
    dac = reconcile(tmp_path / "values")[2]
    steps = ("Deferrable", "Amortisation", "Exit_Write_Off", "Experience", "Closing_Locked")
    assert [float(dac[name]) for name in steps] == [21, -3, -190.8, 0, 127.2]
    # With all ten in force, nothing is written off.
    ten.write_csv(path)
    assert value(file)["DAC"] == pytest.approx(318)
    assert float(reconcile(tmp_path / "values")[2]["Exit_Write_Off"]) == 0


def test_opening_folder_checks(tmp_path):
    file = term(tmp_path)
    value(file, "prior")
    change(file, Opening_Table=None, Opening_Folder="prior")
    with pytest.raises(InputError, match="earlier month"):
        check(file)
    change(file, Valuation_Date="2026-01-31")
    path = tmp_path / "prior/US_TERM_us_gaap_policies.csv"
    frame = pl.read_csv(path)
    for name, number, message in [
        ("Issue_Year", 2023, "issue years"),
        ("Duration_in_Months", 0, "issue years"),
        ("Premium_Amount", None, "complete policy"),
        ("Policy_Term", 100, "Increase Projection"),
        ("Group", "Other", "Match the opening"),
    ]:
        frame.with_columns(pl.lit(number).alias(name)).write_csv(path)
        with pytest.raises(InputError, match=message):
            check(file)
    frame.drop("Policy_Term").write_csv(path)
    with pytest.raises(InputError, match="Restore"):
        check(file)


def test_income_movement_and_no_expenses(tmp_path):
    file = demo(tmp_path, INCOME, 1)
    path = tmp_path / "policies.csv"
    policy = pl.read_csv(path).row(0, named=True)
    policy.update(
        {
            "Policy Start Date": "2026-01-01",
            "Annuitant Status": "Deceased",
            "Guarantee Period (Months)": 24,
            "Monthly Income": 100,
            "Payment Timing": "Advance",
        }
    )
    pl.DataFrame([policy]).write_csv(path)
    history = dict(
        Product=INCOME,
        Issue_Year=2026,
        Group="All",
        Date="2026-12-31",
        AccB=1200,
        AccP=3000,
        AccU=1200,
        DAC=120,
    )
    pl.DataFrame([history]).write_csv(tmp_path / HISTORY)
    change(file, Locked_Rates={"2026": 0.0})
    opening = value(file, "prior")
    assert opening["DPL"] == pytest.approx(300)
    # The same payments are the annuity's release units.
    pl.DataFrame([history]).drop("AccU").write_csv(tmp_path / HISTORY)
    assert value(file, "inferred") == opening
    pl.DataFrame([history | {"AccLP": 2500}]).write_csv(tmp_path / HISTORY)
    with pytest.raises(InputError, match="AccLP"):
        check(file)
    pl.DataFrame([history | {"AccP": 0, "AccU": 0}]).write_csv(tmp_path / HISTORY)
    paid_up = value(file, "paid_up")
    assert paid_up["Net_Premium_Ratio"] == 1
    assert paid_up["DPL"] == 0
    actual = dict(
        Product=INCOME,
        Issue_Year=2026,
        Group="All",
        Date="2027-01-31",
        Premiums=0,
        Advance=100,
        Benefits=0,
        Units=100,
    )
    paid = tmp_path / "paid.csv"
    pl.DataFrame([actual | {"Units": 1}]).write_csv(paid)
    change(
        file,
        Valuation_Date=actual["Date"],
        Opening_Table=None,
        Opening_Folder="prior",
        Actuals="paid.csv",
    )
    with pytest.raises(InputError, match="Advance plus Benefits"):
        check(file)
    pl.DataFrame([actual]).write_csv(paid)
    closing = value(file)
    assert closing["DPL"] == pytest.approx(275)
    assert closing["LFPB_Locked"] == 1100
    assert closing["DAC"] == 110
    rows = reconcile(tmp_path / "values")
    assert all(float(r["Experience"]) == float(r["Assumptions"]) == 0 for r in rows)
    assert float(rows[1]["Release"]) == -25
    assert float(rows[2]["Amortisation"]) == -10


def test_whole_life_limited_service(tmp_path):
    file = demo(tmp_path, LIFE, 1)
    path = tmp_path / "policies.csv"
    policy = pl.read_csv(path).row(0, named=True)
    policy.update(
        {
            "Policy Start Date": "2024-01-01",
            "Age at Policy Start": 118,
            "Policy Term (Years)": 3,
            "Premium Payment Term": 1,
            "Sum Assured": 10000,
            "Premium Amount": 15000,
            "Premium Frequency": 1,
            "Mortality Rating": 1,
        }
    )
    pl.DataFrame([policy]).write_csv(path)
    for name in ("us_mortality", "surrender_rates_us_whole_life"):
        path = tmp_path / "basis" / f"{name}.csv"
        pl.read_csv(path).with_columns(pl.lit(0.0).alias("value")).write_csv(path)
    history = dict(
        Product=LIFE,
        Issue_Year=2024,
        Date="2025-12-31",
        Group="All",
        AccP=15000,
        AccB=0,
        AccLP=15000,
        AccU=240000,
        DAC=120,
    )
    pl.DataFrame([history]).write_csv(tmp_path / HISTORY)
    change(file, Locked_Rates={"2024": 0.0})
    row = value(file)
    assert row["LFPB_Locked"] == pytest.approx(10010)
    assert row["PVU"] == 120000
    snapshot = pl.read_csv(tmp_path / "values/US_WHOLE_LIFE_us_gaap_policies.csv")
    assert "Modified_Net_Premium" not in snapshot
    assert row["DPL"] == pytest.approx((15000 - 10010) / 3)
    assert row["PVP_Locked"] == 0
    pl.DataFrame([history]).drop("AccU").write_csv(tmp_path / HISTORY)
    with pytest.raises(InputError, match="AccLP and AccU"):
        check(file)
    change(
        file,
        Opening_Table=None,
        Opening_Folder="values",
        Valuation_Date="2026-01-31",
        Actuals="actuals.csv",
    )
    actual = dict(
        Product=LIFE,
        Issue_Year=2024,
        Group="All",
        Date="2026-01-31",
        Premiums=0,
        Advance=0,
        Benefits=0,
        Units=10000,
    )
    paid = tmp_path / "actuals.csv"
    pl.DataFrame([actual]).write_csv(paid)
    with pytest.raises(InputError, match="Limited_Premiums and Limited_Units"):
        check(file)
    pl.DataFrame([actual | {"Limited_Premiums": None, "Limited_Units": 10000}]).write_csv(paid)
    with pytest.raises(InputError, match="Limited_Premiums and Limited_Units"):
        check(file)
    pl.DataFrame([actual | {"Limited_Premiums": 0, "Limited_Units": 10000}]).write_csv(paid)
    closing = value(file, "later")
    assert closing["DPL"] == pytest.approx((15000 - 10010) * 11 / 36)
    assert closing["DAC"] == 110
    rows = reconcile(tmp_path / "later")
    assert all(float(r["Assumptions"]) == 0 for r in rows)
    assert float(rows[1]["Release"]) == -138.61
