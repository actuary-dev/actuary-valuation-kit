"""Compare US GAAP account files with the independent calculation and hand examples."""

import json
from copy import deepcopy
from itertools import count

import polars as pl
import pytest
import second_accounts_examples as examples
from second_us_gaap_accounts import second_accounts
from test_accounts import FIXED, UL
from test_gaap import CLOSE, HISTORY, change, demo
from test_second_us_gaap import MOVEMENT, compare

from avk.api import InputError, run
from avk.runs.scenarios import generate_scenarios
from avk.testing.parity import CLASS_RULES
from tests.us.engine import Tables


def demo_tables(folder, code):
    tables = Tables(folder)
    rates = tables.read("interest_rates")
    basis = {
        "interest_rates": {"roi": [rates[y, f] for y, f in sorted(rates) if f == "roi"]},
        "product_parameters": {
            name: v for (p, name), v in tables.read("product_parameters").items() if p == code
        },
    }
    names = [f"surrender_{kind}_{code.lower()}" for kind in ("rates", "charges")]
    if code == UL:
        basis["premium_frequency_factors"] = {
            f: v
            for (f, field), v in tables.read("premium_frequency_factors").items()
            if field == code.lower()
        }
        names.extend(
            (
                "us_mortality",
                "coi_rates_us_universal_life",
                "guarantee_coi_rates_us_universal_life",
                "premium_patterns_us_universal_life",
                "guarantee_lapses_us_universal_life",
            )
        )
    else:
        names.extend(("annuitant_mortality", "guarantee_end_surrenders_us_fixed_annuity"))
    for name in names:
        basis[name] = {}
        for (index, key, *_), value in tables.read(name).items():
            basis[name].setdefault(key, {})[index] = value
    return basis


def compare_accounts(file, groups, hand=None):
    expected = []
    for inputs in groups:
        result = second_accounts(inputs)
        expected.append({**result["Closing"], MOVEMENT: result.get("Movement", [])})
    if hand:
        # Check that the adapter preserved the hand example, including its cent roll.
        row = expected[0]
        for field, amount in hand["Closing"].items():
            if field == "Account_Balance" and row["Product"] == FIXED:
                assert row[field] == round(amount * 100) / 100
            elif field == "DAC" and row["Product"] == FIXED:
                # Converting the same rate gap back to monthly returns can round.
                assert row[field] == pytest.approx(amount, rel=CLASS_RULES["rate"][0], abs=0)
            elif field not in ("Issue_Year", "Date"):
                assert row[field] == amount
        assert row[MOVEMENT] == [
            dict(step, Issue_Year=row["Issue_Year"]) for step in hand.get("Movement", [])
        ]
    output = file.parent / "values"
    run(file, output=output)
    actual = compare(output, expected)
    for data, row, saved in zip(groups, expected, actual, strict=True):
        omitted = data["Product"] == UL and "Earned_Rate" not in data
        for note in (saved["Note"], row["Note"]):
            assert "market risk benefits" in note and "unearned revenue" in note
            assert ("range of outcomes" in note) == (row["Paths"] == 1)
            assert ("interest margin" in note) == omitted


@pytest.mark.parametrize("code", [UL, FIXED])
def test_demo(tmp_path, code):
    file = demo(tmp_path, code, 100)
    tables = demo_tables(tmp_path, code)
    policies = pl.read_csv(tmp_path / "policies.csv").to_dicts()
    groups = []
    for opening in pl.read_csv(tmp_path / HISTORY).sort("Issue_Year").to_dicts():
        year = opening["Issue_Year"]
        groups.append(
            dict(
                Product=code,
                Issue_Year=year,
                Date=opening["Date"],
                Tables=tables,
                Policies=[p for p in policies if int(p["Policy Start Date"][:4]) == year],
                Opening_Table=opening,
            )
        )
    compare_accounts(file, groups)


def example_tables(folder, tables):
    """Expand the single-class examples across the demo ages, years and channels."""
    for name, data in tables.items():
        path = folder / "basis" / f"{name}.csv"
        frame = pl.read_csv(path)
        if name == "product_parameters":
            value = pl.col("parameter").replace_strict(
                {k: float(v) for k, v in data.items()}, default=pl.col("value")
            )
        elif name == "interest_rates":
            value = pl.when(pl.col("field") == "roi").then(data["roi"][0]).otherwise("value")
        elif name == "premium_frequency_factors":
            value = pl.lit(data[12])
        elif name == "annuitant_mortality":
            rates = data["male"]
            value = pl.col("age").replace_strict(rates, default=rates[max(rates)])
        else:
            if name == "guarantee_end_surrenders_us_fixed_annuity":
                frame = frame.head(1).with_columns(key=pl.lit(1))
            (column,) = data.values()
            (constant,) = column.values()
            value = pl.lit(constant)
        frame.with_columns(value=value).write_csv(path)
    if "us_mortality" in tables:
        path = folder / "basis/maximum_coi_rates_us_universal_life.csv"
        pl.read_csv(path).with_columns(value=pl.lit(0.12)).write_csv(path)


def eligible(inputs):
    """Give both calculations equivalent contracts accepted by the public run."""
    data = deepcopy(inputs)
    life = data["Product"] == UL
    prior = data.get("Opening_Folder")
    opening = prior["Closing"] if prior else data["Opening_Table"]
    if life:
        opening["Margin_Included"] = int("Earned_Rate" in data)
    data["Issue_Year"] = 2025
    # For the sale and exit examples keep all events in the issue year.
    # Otherwise prepend five completed life policy years, preserving attained age.
    extra = 5 if life and not prior else 0
    if not extra:
        for row in (data, opening, *data["Actuals"]):
            for field in ("Date", "First_Sale"):
                if field in row:
                    row[field] = row[field].replace("2030", "2025")
    for row in data["Policies"] + (prior["Policies"] if prior else []):
        row["Policy Start Date"] = row["Policy Start Date"].replace("2030", "2025")
        row["Policy Number"] = "EX" + row["Policy Start Date"]
        if life:
            # Both lives in the sales example die in the first projected month.
            # A negative shadow account leaves the new sale unprotected.
            if not row["Guarantee Term (Years)"]:
                row["Guarantee Account"] = -1
            elif not row["Guarantee Monthly Charge"]:
                row["Guarantee Account"] = 100
            if not row["Guarantee Monthly Charge"]:
                row["Guarantee Monthly Charge"] = 1
            row["Age at Policy Start"] -= extra
            row["Premium Payment Term"] = max(1, row["Premium Payment Term"] + extra)
            for field in ("Policy Term (Years)", "Guarantee Term (Years)"):
                row[field] = max(6, row[field] + extra)
        else:
            row["Credited Rate"] = row["Minimum Rate"]
    if not prior:
        for i, row in enumerate(data["Policies"]):
            row["Policy Number"] = f"EX{i}"
    elif not life:
        # Both snapshots use cents. The hand calculation still checks half-cent rounding.
        balance = round(opening["Account_Balance"] * 100) / 100
        opening["Account_Balance"] = prior["Policies"][0]["Account Value"] = balance
        data["Actuals"][0]["Account_Exits"] = balance
        current = data["Policies"][0]
        current["Account Value"] = round(current["Account Value"] * 100) / 100
    if not life and "Scenarios" in data:
        # Preserve the gap above the credited rate until the first reset.
        for path in data["Scenarios"]["roi"]:
            for t in (1, 2):
                path[t] = ((1 + path[t]) ** 12 + 0.12) ** (1 / 12) - 1
    return data


def write_paths(file, paths):
    base = pl.read_parquet(generate_scenarios(file, file.parent / "base.parquet"))
    frames = []
    for i, path in enumerate(paths, 1):
        path.extend([0.0] * (base.height - len(path)))
        frames.append(
            base.with_columns(
                Scenario=pl.lit(i, dtype=pl.Int64),
                Seed=pl.lit(i, dtype=pl.Int64),
                roi=pl.Series(path),
            )
        )
    pl.concat(frames).write_parquet(file.parent / "paths.parquet")
    cfg = json.loads(file.read_text())
    cfg["Inputs"]["Scenarios"] = dict(
        Source="parquet", Path="paths.parquet", Settings={"Measure": "real_world"}
    )
    file.write_text(json.dumps(cfg))


def example(folder, data):
    code = data["Product"]
    file = demo(folder, code, 1)
    example_tables(folder, data["Tables"])
    groups = [data]
    key = dict(Product=code, Group="All", Issue_Year=data["Issue_Year"])
    prior = data.get("Opening_Folder")
    settings = dict(Valuation_Date=data["Date"], Projection_Term=7)
    if prior:
        previous = folder / "previous"
        previous.mkdir()
        settings.update(Opening_Table=None, Opening_Folder="previous")
        old = prior["Policies"][0]
        snapshot = dict(
            **key,
            Group_Field="",
            Policy_Number=old["Policy Number"],
            Age_at_Entry=old["Age at Policy Start"],
            Duration_in_Months=10,
            Gender_Code=int(old["Gender"] == "F"),
            Distribution_Channel=1,
            Account_Value=old["Account Value"],
        )
        if code == FIXED:
            snapshot.update(
                Credited_Rate=old["Credited Rate"],
                Minimum_Rate=old["Minimum Rate"],
                Guarantee_Years=1,
                Contract_Years=1,
            )
        else:
            snapshot.update(
                Policy_Term=6,
                Premium_Payment_Term=1,
                Planned_Premium=0,
                Premium_Frequency=12,
                Premium_Pattern=1,
                Face_Amount=1000,
                Death_Benefit_Option=0,
                Minimum_Credited_Rate=0,
                Grace_Months=0,
                Risk_Class=1,
                Mortality_Rating=1,
                Guarantee_Term=6,
                Guarantee_Monthly_Charge=old["Guarantee Monthly Charge"],
                Guarantee_Account=old["Guarantee Account"],
            )
        pl.DataFrame([snapshot]).write_csv(previous / f"{code}_us_gaap_policies.csv")
        pl.DataFrame([{**key, **prior["Closing"], "Policies": 1}]).write_csv(previous / CLOSE)
    else:
        if not data["Policies"]:
            # Keep a second group in force during the final settlement.
            control = examples.life_policy(
                **{
                    "Policy Start Date": "2026-01-01",
                    "Policy Number": "Control",
                    "Policy Term (Years)": 6,
                    "Guarantee Term (Years)": 6,
                    "Guarantee Monthly Charge": 1,
                    "Guarantee Account": 100,
                    "Premium Payment Term": 1,
                }
            )
            groups.append(
                dict(
                    data,
                    Issue_Year=2026,
                    Policies=[control],
                    Opening_Table=dict(data["Opening_Table"], AccA=100),
                )
            )
        pl.DataFrame(
            [{**key, "Issue_Year": g["Issue_Year"], **g["Opening_Table"]} for g in groups]
        ).write_csv(folder / HISTORY)
    pl.DataFrame([p for g in groups for p in g["Policies"]]).write_csv(folder / "policies.csv")
    if data.get("Actuals"):
        settings["Actuals"] = "actuals.csv"
        pl.DataFrame(
            [{**key, "Issue_Year": g["Issue_Year"], **r} for g in groups for r in g["Actuals"]]
        ).write_csv(folder / "actuals.csv")
    change(file, Earned_Rate=data.get("Earned_Rate"), **settings)
    if "Scenarios" in data:
        write_paths(file, data["Scenarios"]["roi"])
    return file, groups


@pytest.mark.parametrize("name", [n for n in vars(examples) if n.startswith("test_")])
def test_examples(tmp_path, monkeypatch, name):
    sequence = count()

    def both(inputs):
        file, groups = example(tmp_path / str(next(sequence)), eligible(inputs))
        try:
            result = second_accounts(inputs)
        except ValueError as error:
            match = (
                "market risk benefits" if "extra living" in str(error) else "Zero total assessments"
            )
            with pytest.raises(InputError, match=match):
                run(file, output=file.parent / "values")
            raise
        compare_accounts(file, groups, result)
        return result

    monkeypatch.setattr(examples, "second_accounts", both)
    getattr(examples, name)()
