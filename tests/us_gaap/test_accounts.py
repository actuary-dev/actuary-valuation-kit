"""Account values, guarantee cash flows and the movement between two month ends."""

import csv
import json
from dataclasses import replace
from decimal import Decimal

import polars as pl
import pytest
from numba import get_num_threads, set_num_threads
from test_gaap import HISTORY, TERM, change, demo, value

from avk.api import ConfigError, InputError, check, run
from avk.inputs.sources import ResolvedInputs
from avk.runs import us_gaap
from avk.runs.capabilities import support
from avk.runs.readiness import run_kernels
from avk.runs.scenarios import generate_scenarios
from avk.runs.us_gaap_inputs import check_gaap

UL, FIXED = "US_UNIVERSAL_LIFE", "US_FIXED_ANNUITY"


def book(folder, code=UL, start="2021-02-01"):
    file = demo(folder, code, 1)
    path = folder / "policies.csv"
    row = pl.read_csv(path).row(0, named=True)
    row.update({"Policy Start Date": start, "Account Value": 1000})
    if code == UL:
        row.update(
            {
                "Policy Term (Years)": 6,
                "Premium Payment Term": 6,
                "Planned Premium": 0,
                "Premium Pattern": 0,
                "Face Amount": 100000,
                "Minimum Credited Rate": 0.01,
                "Guarantee Term (Years)": 6,
                "Guarantee Account": 50000,
                "Guarantee Monthly Charge": 10,
            }
        )
        empty = row | {"Policy Number": "Empty", "Account Value": 0}
        pl.DataFrame([row, empty]).write_csv(path)
        tables = {
            "us_mortality": 1 - 0.99**12,
            "coi_rates_us_universal_life": 0.00012,
            "surrender_rates_us_universal_life": 0,
            "guarantee_lapses_us_universal_life": 0,
        }
    else:
        row.update(
            {"Guarantee Period (Years)": 5, "Contract Period (Years)": 6, "Credited Rate": 0.03}
        )
        pl.DataFrame([row]).write_csv(path)
        tables = {"annuitant_mortality": 0, "surrender_rates_us_fixed_annuity": 0}
    for name, rate in tables.items():
        table = folder / "basis" / f"{name}.csv"
        pl.read_csv(table).with_columns(value=pl.lit(rate)).write_csv(table)
    history = dict(Product=code, Issue_Year=int(start[:4]), Group="All", Date="2026-12-31", DAC=90)
    if code == UL:
        history.update(AccA=200, AccE=20, Margin_Included=0)
    pl.DataFrame([history]).write_csv(folder / HISTORY)
    change(file, Projection_Term=7)
    return file


def include_margin(file, rate):
    path = file.parent / HISTORY
    pl.read_csv(path).with_columns(Margin_Included=pl.lit(1)).write_csv(path)
    change(file, Earned_Rate=rate)


def test_scope_and_history(tmp_path):
    file = book(tmp_path)
    change(file, No_Lapse_Only=None)
    with pytest.raises(ConfigError, match="No_Lapse_Only"):
        check(file)
    change(file, No_Lapse_Only=True, Earned_Rate=0)
    with pytest.raises(InputError, match="Margin_Included"):
        check(file)
    include_margin(file, 0)
    row = value(file)
    assert row["Margin_Included"] == 1
    assert "funded" in row["Note"]
    change(file, Earned_Rate=None, Opening_Table="values/us_gaap_closing.csv")
    with pytest.raises(InputError, match="Margin_Included"):
        check(file)


def test_last_month(tmp_path):
    file = book(tmp_path)
    row = value(file)
    assert row["Account_Balance"] == 1000
    g = 1.025 ** (1 / 12)
    # Only the empty account has a protected death. Only the funded one pays charges.
    e = 1000 / g
    a = 6 + (100000 - 994) * 0.00012 / 12
    assert row["PVE"] == pytest.approx(e, rel=1e-12)
    assert row["PVA"] == pytest.approx(a, rel=1e-12)
    ratio = (20 + e) / (200 + a)
    assert row["Benefit_Ratio"] == pytest.approx(ratio, rel=1e-12)
    assert ratio > 1
    assert row["Additional_Liability"] == pytest.approx(ratio * 200 - 20)
    assert "interest margin" in row["Note"]
    include_margin(file, 0.06)
    earned = value(file, "earned")
    assert earned["PVA"] == pytest.approx(a + (1000 - a) * (1.06 ** (1 / 12) - g) / g, rel=1e-12)
    assert earned["PVE"] == row["PVE"]
    path = tmp_path / "policies.csv"
    pl.read_csv(path).with_columns(pl.lit(-100).alias("Guarantee Account")).write_csv(path)
    unprotected = value(file, "grace")
    assert unprotected["PVE"] == unprotected["Additional_Liability"] == 0


def test_load_and_surrender(tmp_path):
    file = book(tmp_path, start="2021-03-01")
    path = tmp_path / "policies.csv"
    pl.read_csv(path).head(1).with_columns(pl.lit(1000).alias("Planned Premium")).write_csv(path)
    for name, rate in (("surrender_rates", 1.0), ("surrender_charges", 0.2)):
        path = tmp_path / "basis" / f"{name}_us_universal_life.csv"
        pl.read_csv(path).with_columns(value=pl.lit(rate)).write_csv(path)
    row = value(file)
    deposit = 87.5
    fees = 6 + 0.05 * deposit
    charges = fees + (100000 - (1000 + deposit - fees)) * 0.00012 / 12
    assert row["PVA"] == pytest.approx(charges + (1000 + deposit - charges) * 0.99 * 0.2, rel=1e-12)
    assert row["PVE"] == 0
    assert row["Account_Balance"] == 1000


def test_mean_before_ratio(tmp_path):
    file = book(tmp_path)
    include_margin(file, 0.05)
    base = pl.read_parquet(generate_scenarios(file, tmp_path / "base.parquet"))
    cfg = json.loads(file.read_text())
    cfg["Inputs"]["Scenarios"] = dict(
        Source="parquet", Path="paths.parquet", Settings={"Measure": "real_world"}
    )
    file.write_text(json.dumps(cfg))
    paths = [
        base.with_columns(
            Scenario=pl.lit(i, dtype=pl.Int64),
            Seed=pl.lit(i, dtype=pl.Int64),
            roi=pl.lit((1 + rate) ** (1 / 12) - 1),
        )
        for i, rate in enumerate((0.01, 0.15), 1)
    ]
    rows = []
    for i, table in enumerate([*paths, pl.concat(paths)]):
        table.write_parquet(tmp_path / "paths.parquet")
        rows.append(value(file, f"path{i}"))
    low, high, both = rows
    assert low["PVE"] > high["PVE"]
    assert low["PVA"] > high["PVA"]
    for name in ("PVE", "PVA"):
        assert both[name] == pytest.approx((low[name] + high[name]) / 2, rel=1e-12)
    assert both["Benefit_Ratio"] == (20 + both["PVE"]) / (200 + both["PVA"])
    assert both["Paths"] == 2 and "range of outcomes" not in both["Note"]
    report = check(file)
    report.scenarios = replace(report.scenarios, measure="risk_neutral")
    with pytest.raises(ConfigError, match="real_world"):
        check_gaap(report, tmp_path)
    pl.concat(paths).with_columns(Weight=(pl.col("Scenario") - 1).cast(pl.Float64)).write_parquet(
        tmp_path / "paths.parquet"
    )
    with pytest.raises(ConfigError, match="equal"):
        check(file)


@pytest.mark.parametrize("code", [UL, FIXED])
def test_account_movement(tmp_path, code):
    file = book(tmp_path, code, start="2021-03-01")
    if code == UL:
        include_margin(file, 0.04)
    prior = value(file, "prior")
    assert prior["Account_Balance"] == 1000
    assert prior["DAC"] == 90
    assert prior["Paths"] == 1
    for text in (
        "range of outcomes",
        "unearned revenue",
        "market risk benefits",
        "policy loans",
        "partial withdrawals",
    ):
        assert text in prior["Note"]
    if code == UL:
        change(file, Earned_Rate=0.06)
        revised = value(file, "revised")
        assumption_change = (
            round(revised["Additional_Liability"] * 100)
            - round(prior["Additional_Liability"] * 100)
        ) / 100
        assert assumption_change < 0
    record = dict(
        Product=code,
        Issue_Year=2021,
        Group="All",
        Date="2027-01-31",
        Interest=5,
        Units=1,
        Deferrable=10,
    )
    if code == UL:
        record.update(
            Units=100000,
            Charges=12,
            Surrender_Charges=4,
            Excess=30,
            Deposits=12,
            Credited_Rate=0.06,
            Interest_Margin=-1,
        )
    pl.DataFrame([record]).write_csv(tmp_path / "paid.csv")
    path = tmp_path / "policies.csv"
    pl.read_csv(path).with_columns(
        (pl.col("Account Value") * 1.005).alias("Account Value")
    ).write_csv(path)
    change(
        file,
        Opening_Table=None,
        Opening_Folder="prior",
        Valuation_Date=record["Date"],
        Actuals="paid.csv",
    )
    row = value(file)
    assert row["Account_Balance"] == pytest.approx(1005)
    assert row["DAC"] == pytest.approx(100 * (2 / 3 if code == UL else 1 / 2))
    with (tmp_path / "values/us_gaap_movement.csv").open(newline="") as stream:
        rows = {r["Balance"]: r for r in csv.DictReader(stream)}
    for movement in rows.values():
        numbers = [Decimal(v) for v in list(movement.values())[4:]]
        assert sum(numbers[:-3]) == numbers[-3] == numbers[-1]
        assert numbers[-2] == 0
    assert float(rows["Account_Balance"]["Interest"]) == 5
    assert float(rows["Account_Balance"]["Experience"]) == 0
    assert float(rows["DAC"]["Deferrable"]) == 10
    if code == UL:
        g = 1.06 ** (1 / 12)
        assert row["AccE"] == pytest.approx(20 * g + 30)
        assert row["AccA"] == pytest.approx(212 * g + 3)
        extra = rows["Additional_Liability"]
        assert float(extra["Benefits"]) == -30
        assert float(extra["Assumptions"]) == assumption_change
    else:
        assert set(rows) == {"Account_Balance", "DAC"}
        # New money at 4% exceeds 3% plus the half-point threshold.
        survivors = (1 - 4 * (0.04 - 0.03 - 0.005)) ** (1 / 12)
        assert float(rows["DAC"]["Amortisation"]) == round(-100 / (1 + survivors), 2)
    snapshot = tmp_path / "prior" / f"{code}_us_gaap_policies.csv"
    bad = "Credited_Rate" if code == FIXED else "Minimum_Credited_Rate"
    pl.read_csv(snapshot).with_columns(pl.lit(-1).alias(bad)).write_csv(snapshot)
    with pytest.raises(InputError, match="Opening_Folder"):
        check(file)
    change(file, Opening_Folder=None, Opening_Table="prior/us_gaap_closing.csv")
    assert value(file, "table") == row


@pytest.mark.parametrize("code", [UL, FIXED])
@pytest.mark.parametrize(
    "column", ["Guaranteed Living Benefit", "Guaranteed Minimum Death Benefit"]
)
def test_market_risk(tmp_path, code, column):
    file = book(tmp_path, code)
    path = tmp_path / "policies.csv"
    pl.read_csv(path).with_columns(pl.lit("Yes").alias(column)).write_csv(path)
    with pytest.raises(InputError, match="market risk benefits"):
        check(file)


def test_mixed_notes(tmp_path, monkeypatch):
    file = demo(tmp_path / "life", TERM, 1)
    life = check(file)
    fixed = check(book(tmp_path / "fixed", FIXED))
    report = replace(
        life,
        products={TERM: life, FIXED: fixed},
        gaap_groups=[*life.gaap_groups, *fixed.gaap_groups],
    )
    monkeypatch.setattr(us_gaap, "check", lambda *args, **kwargs: report)
    run(file, output=tmp_path / "mixed")
    rows = pl.read_csv(tmp_path / "mixed/us_gaap_closing.csv")
    notes = dict(zip(rows["Product"], rows["Note"], strict=True))
    assert "L0" in notes[TERM] and "transition" in notes[TERM]
    assert "policy loans" in notes[FIXED]


def test_new_sales_and_split_history(tmp_path, monkeypatch):
    file = book(tmp_path, start="2026-11-01")
    change(file, Opening_Table=None, Opening_Date="2026-10-31", Actuals="paid.csv")
    row = dict(
        Product=UL,
        Issue_Year=2026,
        Group="All",
        Date="2026-11-30",
        First_Sale="2026-11-30",
        Credited_Rate=0.04,
        Charges=120,
        Surrender_Charges=1,
        Excess=12,
        Units=200000,
        Deferrable=300,
    )
    later = row | dict(Date="2026-12-31", First_Sale="", Deferrable=0, Credited_Rate=0.06)
    paid = tmp_path / "paid.csv"
    pl.DataFrame([row, later]).write_csv(paid)
    both = value(file)
    g, h = 1.04 ** (1 / 12), 1.06 ** (1 / 12)
    assert both["AccA"] == pytest.approx((120 * g + 1 + 120) * h + 1)
    assert both["AccE"] == pytest.approx(12 * h + 12)
    assert 0 < both["DAC"] < 300
    change(file, Valuation_Date=row["Date"])
    pl.DataFrame([row]).write_csv(paid)
    value(file, "prior")
    change(file, Opening_Date=None, Opening_Folder="prior", Valuation_Date=later["Date"])
    pl.DataFrame([later]).write_csv(paid)
    split = value(file, "split")
    for name in ("AccA", "AccE", "Additional_Liability", "Benefit_Ratio"):
        assert both[name] == split[name]
    path = tmp_path / "policies.csv"
    old = pl.read_csv(path)
    new = old.head(1).with_columns(
        pl.lit("Sale").alias("Policy Number"), pl.lit("2026-12-01").alias("Policy Start Date")
    )
    pl.concat([old, new]).write_csv(path)
    pl.DataFrame([later | dict(New=0), later | dict(New=1, First_Sale=later["Date"])]).write_csv(
        paid
    )
    sizes = []
    project = us_gaap.projection

    def record(child, kernel, frame, *args, **kwargs):
        sizes.append(frame.height)
        return project(child, kernel, frame, *args, **kwargs)

    monkeypatch.setattr(us_gaap, "projection", record)
    mixed = value(file, "mixed")
    assert sizes == [2, 1, 2]
    assert mixed["Account_Balance"] == 2000


def test_missing_history_and_zero_assessments(tmp_path):
    file = book(tmp_path)
    path = tmp_path / HISTORY
    history = pl.read_csv(path)
    history.with_columns(AccA=pl.lit(-200)).write_csv(path)
    with pytest.raises(InputError, match="assessments"):
        value(file, "negative")
    settled = history.with_columns(Issue_Year=pl.lit(2020), Policies=pl.lit(0), AccA=pl.lit(0))
    pl.concat(
        [settled, history.with_columns(Policies=pl.lit(2))], how="vertical_relaxed"
    ).write_csv(path)
    closed = value(file, "settled")
    assert closed["Issue_Year"] == 2020
    assert closed["Benefit_Ratio"] == closed["Additional_Liability"] == 0
    history.drop("AccE").write_csv(path)
    with pytest.raises(InputError, match="AccE"):
        check(file)
    history.with_columns(AccA=pl.lit(0)).write_csv(path)
    policies = tmp_path / "policies.csv"
    pl.read_csv(policies).tail(1).write_csv(policies)
    with pytest.raises(InputError, match="assessments"):
        value(file)
    history.with_columns(AccA=pl.lit(0), AccE=pl.lit(0)).write_csv(path)
    pl.read_csv(policies).with_columns(pl.lit(-100).alias("Guarantee Account")).write_csv(policies)
    row = value(file)
    assert row["Additional_Liability"] == row["Benefit_Ratio"] == 0


def test_different_floors_and_no_surrender_value(tmp_path):
    file = book(tmp_path, start="2021-03-01")
    path = tmp_path / "policies.csv"
    funded, empty = pl.read_csv(path).to_dicts()
    high = empty | {"Policy Number": "High", "Minimum Credited Rate": 0.09}
    pl.DataFrame([funded, empty, high]).write_csv(path)
    # The funded policy also has zero surrender value. Its death is ordinary cover.
    path = tmp_path / "basis/surrender_charges_us_universal_life.csv"
    pl.read_csv(path).with_columns(value=pl.lit(1.0)).write_csv(path)
    row = value(file)
    expected = sum(
        1000 * 0.99 ** (t - 1) / (1 + rate) ** (t / 12) for rate in (0.025, 0.09) for t in (1, 2)
    )
    assert row["PVE"] == pytest.approx(expected, rel=1e-12)


def test_excess_exits(tmp_path):
    file = book(tmp_path, FIXED, start="2021-03-01")
    path = tmp_path / "policies.csv"
    ten = (
        pl.concat([pl.read_csv(path)] * 10)
        .with_row_index("id")
        .with_columns(
            pl.col("id").cast(pl.String).alias("Policy Number"),
            pl.lit(0.04).alias("Credited Rate"),
        )
        .drop("id")
    )
    ten.write_csv(path)
    history = tmp_path / HISTORY
    pl.read_csv(history).with_columns(DAC=pl.lit(100)).write_csv(history)
    value(file, "prior")
    ten.head(1).write_csv(path)
    row = dict(Product=FIXED, Issue_Year=2021, Group="All", Date="2027-01-31", Units=10)
    pl.DataFrame([row]).write_csv(tmp_path / "paid.csv")
    change(
        file,
        Valuation_Date=row["Date"],
        Opening_Table=None,
        Opening_Folder="prior",
        Actuals="paid.csv",
    )
    assert value(file)["DAC"] == 5
    moves = pl.read_csv(tmp_path / "values/us_gaap_movement.csv")
    dac = moves.filter(pl.col("Balance") == "DAC").row(0, named=True)
    assert dac["Amortisation"] == -50
    assert dac["Exit_Write_Off"] == -45
    assert dac["Experience"] == 0


def test_replacement_gets_no_old_dac(tmp_path):
    file = book(tmp_path, FIXED, start="2026-11-01")
    path = tmp_path / HISTORY
    pl.read_csv(path).with_columns(Date=pl.lit("2026-11-30")).write_csv(path)
    change(file, Valuation_Date="2026-11-30")
    value(file, "prior")
    path = tmp_path / "policies.csv"
    pl.read_csv(path).with_columns(
        pl.lit("Replacement").alias("Policy Number"),
        pl.lit("2026-12-01").alias("Policy Start Date"),
        pl.lit(800).alias("Account Value"),
    ).write_csv(path)
    row = dict(
        Product=FIXED,
        Issue_Year=2026,
        Group="All",
        Date="2026-12-31",
        Units=1,
        First_Sale="2026-12-31",
        New=0,
        Account_Exits=1000,
    )
    pl.DataFrame([row, row | dict(New=1, Account_Exits=0)]).write_csv(tmp_path / "paid.csv")
    change(
        file,
        Valuation_Date=row["Date"],
        Opening_Table=None,
        Opening_Folder="prior",
        Actuals="paid.csv",
    )
    closing = value(file)
    assert closing["DAC"] == 0
    moves = pl.read_csv(tmp_path / "values/us_gaap_movement.csv")
    account = moves.filter(pl.col("Balance") == "Account_Balance").row(0, named=True)
    assert account["New_Business"] == closing["Account_Balance"] == 800
    assert account["Account_Exits"] == -1000
    assert account["Experience"] == 0
    path = tmp_path / "prior" / f"{FIXED}_us_gaap_policies.csv"
    pl.read_csv(path).with_columns(Account_Value=pl.lit(1)).write_csv(path)
    with pytest.raises(InputError, match="Account_Balance"):
        check(file)


@pytest.mark.parametrize("code", [UL, FIXED])
def test_account_batches(tmp_path, code, monkeypatch):
    file = book(tmp_path, code)
    one = pl.read_csv(tmp_path / "policies.csv").head(1)
    one[[0] * 1030].with_row_index("id").with_columns(
        pl.col("id").cast(pl.String).alias("Policy Number"),
        (pl.col("id") + 100).alias("Account Value"),
    ).drop("id").write_parquet(tmp_path / "policies.parquet")
    cfg = json.loads(file.read_text())
    source = next(
        v for v in cfg["Inputs"]["Replace"].values() if v["Path"].endswith("policies.csv")
    )
    source.update(Source="parquet", Path="policies.parquet")
    file.write_text(json.dumps(cfg))
    assert support(code, "USGAAP", basis="be", output="Account_Balance").supported
    assert len(run_kernels(file)) == 1
    before = get_num_threads()
    batches = []
    original = ResolvedInputs.policy_batches

    def record(self, name, size):
        for part in original(self, name, size):
            batches.append(part.height)
            yield part

    monkeypatch.setattr(ResolvedInputs, "policy_batches", record)
    outputs = []
    try:
        for threads, size in ((1, 600), (3, 2048)):
            batches.clear()
            set_num_threads(threads)
            change(file, Batch_Size=size)
            result = run(file, output=tmp_path / str(size))
            assert batches == ([600, 430] if size == 600 else [1030])
            assert pl.read_csv(tmp_path / str(size) / "us_gaap_closing.csv")[
                "Policies"
            ].to_list() == [1030]
            outputs.append({p.name: p.read_bytes() for p in result.files})
    finally:
        set_num_threads(before)
    assert outputs[0] == outputs[1]
