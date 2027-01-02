"""Compare public run files with an independent projection from the same inputs."""

import json
from itertools import count
from unittest import defaultTestLoader

import polars as pl
import pytest
import second_examples
from second_us_gaap import second
from test_gaap import CLOSE, HISTORY, INCOME, LIFE, TERM, change, demo

from avk.api import run
from avk.testing.parity import CLASS_RULES
from tests.us.engine import CLASS, Tables

MOVEMENT = "us_gaap_movement.csv"
RATES = {"Locked_Rate", "Net_Premium_Ratio", "Release_Rate", "Benefit_Ratio"}
KEY = ("Product", "Issue_Year", "Group")
CLASSES = tuple(CLASS.values())


def compare(folder, expected):
    actual = pl.read_csv(folder / CLOSE).sort(*KEY).to_dicts()
    movements = []
    for row, ref in zip(actual, expected, strict=True):
        movements.extend(ref.get(MOVEMENT, []))
        assert row.keys() == ref.keys() - {MOVEMENT}
        for note in (row["Note"], ref["Note"]):
            assert "premium deficiency" in note and "DAC impairment" in note
        exact = {*KEY, "Policies", "Date"}
        if "Paths" in ref:
            exact.add("Paths")
        for name in exact:
            assert row[name] == ref[name]
        for name in row.keys() - exact - {"Note"}:
            rel, scaled = CLASS_RULES["rate" if name in RATES else "value"]
            scale = max(abs(group[name]) for group in expected)
            tolerance = rel * abs(ref[name]) + scaled * scale
            assert abs(row[name] - ref[name]) <= tolerance, (row["Issue_Year"], name, row, ref)
    assert (folder / MOVEMENT).exists() == bool(movements)
    if movements:
        assert pl.read_csv(folder / MOVEMENT).sort("Balance").to_dicts() == sorted(
            movements, key=lambda row: row["Balance"]
        )
    return actual


def demo_basis(folder, code, years):
    tables = Tables(folder)

    def by_age(name, fields=CLASSES):
        table = tables.read(name)
        return {age: [table[age, field] for field in fields] for age, _ in table}

    if code == INCOME:
        return dict(
            annuitant_mortality=by_age("annuitant_mortality", ("male", "female")),
            annuity_terminal_age=tables.parameter(code, "annuity_terminal_age"),
            future_mortality_improvement=tables.parameter(code, "future_mortality_improvement"),
        )
    lapse = "lapse_rates_us_term" if code == TERM else "surrender_rates_us_whole_life"
    rates = tables.read(lapse)
    expense = f"expenses_{code.lower()}"
    basis = {
        "us_mortality": by_age("us_mortality"),
        "premium_frequency_factors": {
            f: value
            for (f, field), value in tables.read("premium_frequency_factors").items()
            if field == code.lower()
        },
        expense: tables.read(expense)["renewal", 0, "claim_expenses"],
        lapse: {k: [rates[k, 0], rates[k, 1]] for k, _ in rates},
    }
    if code == LIFE:
        basis.update(
            us_valuation_mortality=by_age("invented_us_valuation_mortality"),
            us_valuation_rates={y: [tables.statutory(y, n) for n in (10, 20, 30)] for y in years},
            cash_value_interest_floor=tables.parameter(code, "cash_value_interest_floor"),
            lapses_after_payment_term=tables.parameter(code, "lapses_after_payment_term"),
        )
    else:
        basis["renewal_premiums_us_term"] = by_age("renewal_premiums_us_term")
        for name in ("level_end_lapses_us_term", "level_end_mortality_us_term"):
            basis[name] = {}
            for (year, level, _), value in tables.read(name).items():
                basis[name].setdefault(year, {})[level] = value
    return basis


@pytest.mark.parametrize("code", [TERM, LIFE, INCOME])
def test_demo(tmp_path, code):
    file = demo(tmp_path, code, 100)
    config = json.loads(file.read_text())
    history = pl.read_csv(tmp_path / HISTORY).sort("Issue_Year")
    basis = demo_basis(tmp_path, code, history["Issue_Year"])
    policies = pl.read_csv(tmp_path / "policies.csv").to_dicts()
    for row in policies:
        row["Gender"] = ("M", "F").index(row["Gender"])
        if code != INCOME:
            row["Smoking Status"] = ("NS", "S").index(row["Smoking Status"])
    expected = []
    for opening in history.to_dicts():
        year = opening["Issue_Year"]
        inputs = dict(
            basis,
            Locked_Rates=config["US_GAAP"]["Locked_Rates"],
            Current_Curve=config["US_GAAP"]["Current_Curve"],
            Opening_Table=opening,
            Product=code,
            Issue_Year=year,
            Group="All",
            Date=config["Valuation_Date"],
            Projection_Term=config["Projection_Term"],
            Policies=[p for p in policies if int(p["Policy Start Date"][:4]) == year],
            Actuals=[],
        )
        expected.append(second(inputs))
    run(file, output=tmp_path / "values")
    compare(tmp_path / "values", expected)


def life_basis(folder, inputs, level, extra):
    """Expand the single-class examples into the demo table layouts."""
    code = inputs["Product"]

    def write(name, value, condition=True):
        path = folder / "basis" / f"{name}.csv"
        frame = pl.read_csv(path)
        frame.with_columns(
            pl.when(condition).then(value).otherwise("value").alias("value")
        ).write_csv(path)

    mortality = inputs["us_mortality"]
    write(
        "us_mortality",
        pl.col("age").replace_strict(
            {age: float(row[0]) for age, row in mortality.items()},
            default=0.0,
        ),
    )
    expense = f"expenses_{code.lower()}"
    write(expense, inputs[expense], pl.col("field") == "claim_expenses")
    for f, value in inputs["premium_frequency_factors"].items():
        write(
            "premium_frequency_factors",
            value,
            (pl.col("frequency") == f) & (pl.col("field") == code.lower()),
        )
    if code == TERM:
        write("lapse_rates_us_term", inputs["lapse_rates_us_term"][1][0])
        write("renewal_premiums_us_term", inputs["renewal_premiums_us_term"][40][0])
        for name in ("level_end_lapses_us_term", "level_end_mortality_us_term"):
            value = inputs[name][1][level]
            path = folder / "basis" / f"{name}.csv"
            pl.read_csv(path).filter(pl.col("key") == 10).with_columns(
                key=pl.lit(level + extra), value=pl.lit(float(value))
            ).write_csv(path)
    else:
        write("surrender_rates_us_whole_life", inputs["surrender_rates_us_whole_life"][1][0])
        write("invented_us_valuation_mortality", 0.0)
        # Positive for the statutory solver, still zero after cash-value rounding.
        write("invented_us_valuation_rates", 0.0001)
        for parameter in ("cash_value_interest_floor", "lapses_after_payment_term"):
            write("product_parameters", float(inputs[parameter]), pl.col("parameter") == parameter)


def income_basis(folder, inputs):
    """Give every age the example's only mortality rate."""
    [[rate]] = inputs["annuitant_mortality"].values()
    path = folder / "basis/annuitant_mortality.csv"
    pl.read_csv(path).with_columns(value=pl.lit(float(rate))).write_csv(path)
    path = folder / "basis/product_parameters.csv"
    frame = pl.read_csv(path)
    for name in ("annuity_terminal_age", "future_mortality_improvement"):
        chosen = pl.col("parameter") == name
        frame = frame.with_columns(
            value=pl.when(chosen).then(float(inputs[name])).otherwise("value")
        )
    frame.write_csv(path)


def example(folder, inputs, expected):
    code = inputs["Product"]
    file = demo(folder, code, 1)
    policies = [dict(row, Gender="M") for row in inputs["Policies"]]
    key = {name: inputs[name] for name in KEY}
    opening = inputs.get("Opening_Table")
    prior = inputs.get("Opening_Folder")
    if code != INCOME:
        row = policies[0]
        for policy in policies:
            policy["Smoking Status"] = "NS"
        # Term needs six level years and whole life needs entry age below 120.
        # Prepend completed years, keeping attained age, anniversaries, remaining
        # term and all supplied accumulators. No surrender precedes age 121 in
        # the one-year maturity example, so its adjusted premium is unused.
        level = row["Level Period (Years)"]
        extra = max(0, 6 - level) if code == TERM else int(row["Age at Policy Start"] == 120)
        life_basis(folder, inputs, level, extra)
        if extra:
            key["Issue_Year"] -= extra
            row["Policy Start Date"] = f"{key['Issue_Year']}-01-01"
            row["Age at Policy Start"] -= extra
            for name in ("Policy Term (Years)", "Premium Payment Term", "Level Period (Years)"):
                row[name] += extra
            if not prior and not opening:
                opening = dict(Date="2024-12-31", AccP=0, AccB=0)
    else:
        for row in policies:
            if row["Annuitant Status"] == "Alive":
                income_basis(folder, inputs)
            else:
                row["Annuitant Status"] = "Deceased"
            row["Single Premium"] = 300
    year = key["Issue_Year"]
    rates = {str(year): inputs["Locked_Rates"][str(inputs["Issue_Year"])]}
    actuals = [{**key, **row} for row in inputs["Actuals"]]
    settings = dict(Opening_Table=None, Locked_Rates=rates, Current_Curve=inputs["Current_Curve"])
    if prior:
        settings["Opening_Folder"] = "previous"
        previous = folder / "previous"
        previous.mkdir()
        pl.DataFrame([{**key, **prior[CLOSE]}]).write_csv(previous / CLOSE)
        name = f"{code}_us_gaap_policies.csv"
        saved = [
            dict(key, **p, Group_Field="", Policy_Number=f"EX{i}")
            for i, p in enumerate(prior[name])
        ]
        if code == INCOME:
            for snapshot in saved:
                snapshot["Terminal_Age"] = Tables(folder).parameter(code, "annuity_terminal_age")
        for snapshot in saved if code == TERM else []:
            snapshot.update(
                Age_at_Entry=row["Age at Policy Start"],
                Duration_in_Months=snapshot["Duration_in_Months"] + 12 * extra,
                Policy_Term=row["Policy Term (Years)"],
                Premium_Payment_Term=row["Premium Payment Term"],
                Level_Period=row["Level Period (Years)"],
                Mortality_Rating=1,
                Policy_Fee=10,
            )
        pl.DataFrame(saved).write_csv(previous / name)
    elif opening:
        settings["Opening_Table"] = HISTORY
        history = [{**key, **opening}]
        if not policies:
            # A final settlement needs another group in force in this product.
            other = dict(key, Issue_Year=2024)
            rates["2024"] = 0
            policies.append(
                {
                    "Policy Start Date": "2024-12-01",
                    "Age at Policy Start": 70,
                    "Gender": "M",
                    "Single Premium": 600,
                    "Monthly Income": 100,
                    "Payment Timing": "Arrears",
                    "Guarantee Period (Months)": 6,
                    "Annuitant Status": "Deceased",
                }
            )
            history.append({**opening, **other, "Policies": 1})
            actuals.extend([{**r, **other} for r in actuals])
            control = dict(policies[0], Gender=0)
            expected = [
                second(
                    dict(
                        inputs,
                        **other,
                        Policies=[control],
                        Locked_Rates=rates,
                        Opening_Table=history[-1],
                    )
                ),
                expected,
            ]
        pl.DataFrame(history).write_csv(folder / HISTORY)
    for i, row in enumerate(policies):
        sold = prior and row["Policy Start Date"] > prior[CLOSE]["Date"]
        row["Policy Number"] = f"{'NEW' if sold else 'EX'}{i}"
    pl.DataFrame(policies).write_csv(folder / "policies.csv")
    if actuals:
        for entry in actuals:
            if entry.get("New", not (prior or opening)):
                entry["First_Sale"] = entry["Date"]
        settings["Actuals"] = "actuals.csv"
        pl.DataFrame(actuals).write_csv(folder / "actuals.csv")
    change(
        file, Valuation_Date=inputs["Date"], Projection_Term=inputs["Projection_Term"], **settings
    )
    run(file, output=folder / "values")
    if isinstance(expected, dict):
        expected = [
            {**expected, **key, MOVEMENT: [{**r, **key} for r in expected.get(MOVEMENT, [])]}
        ]
    compare(folder / "values", expected)


@pytest.mark.parametrize("name", defaultTestLoader.getTestCaseNames(second_examples.SecondExamples))
def test_examples(tmp_path, monkeypatch, name):
    # Run each intermediate valuation before the hand example changes its inputs.
    sequence = count()

    def both(inputs):
        result = second(inputs)
        example(tmp_path / str(next(sequence)), inputs, result)
        return result

    monkeypatch.setattr(second_examples, "second", both)
    second_examples.SecondExamples(name).debug()
