"""Small books at the boundaries of the Solvency II calculation."""

import json
from pathlib import Path

import numba
import numpy as np
import polars as pl
import pytest
import second_calculation as second
import xlsxwriter
from projected import Projection, changes

from avk.api import ConfigError, check, run
from avk.runs import solvency_ii as sii
from avk.runs.config import load_run_config
from avk.runs.solvency_ii_assets import Asset
from avk.runs.solvency_ii_curve import Curve, run_curve
from avk.runs.solvency_ii_files import PublishedCurve
from avk.runs.solvency_ii_life import RunOff, run_off
from avk.runs.solvency_ii_requirement import Market, requirement, shared_margin
from avk.runs.solvency_ii_settings import CapitalSettings, SolvencySettings
from avk.runtime.errors import InputError

ZERO = np.zeros(120)


def policy_file(path, years, fields, *, short_book=False):
    config = json.loads(path.read_text())
    config["Projection_Term"] = years
    inputs = config["Inputs"]["Replace"]
    source = inputs["policies_" + config["Products_to_run"][0].lower()]
    row = pl.read_csv(source["Path"], n_rows=1).row(0, named=True) | fields
    rows = [row]
    if short_book:
        mortality = inputs["mortality"]
        table = pl.read_csv(mortality["Path"])
        mortality["Path"] = str(path.with_name("zero_mortality.csv"))
        table.with_columns(value=pl.lit(0.0)).write_csv(mortality["Path"])
        rows = [row | {"Policy Number": f"T{i}"} for i in range(1025)]
        rows[-1].update({"Policy Term (Years)": 2, "Premium Payment Term": 2})
    source["Path"] = str(path.with_suffix(".csv"))
    pl.DataFrame(rows).write_csv(source["Path"])
    path.write_text(json.dumps(config))
    return path


def today(book):
    return run_off(book.report, book.factory, book.kernel, ZERO, book.parameters, years=1)


def test_catastrophe_on_zero_value_policies(run_file):
    fields = {
        "Policy Start Date": "2025-02-01",
        "Policy Term (Years)": 1,
        "Premium Payment Term": 1,
        "Smoking Status": "NS",
        "Sum Assured": 40_000,
        "Premium Amount": 840,
        "Premium Frequency": 1,
    }
    path = policy_file(run_file("TERM", "zero_value"), 2, fields, short_book=True)
    book = Projection(path, ZERO)
    shocked = book.grid(changes("TERM", book.months)["catastrophe"])

    def loss(i):
        return book.value(shocked, i, 0)[1] - book.value(book.base, i, 0)[1]

    assert book.value(book.base, 0, 0) == (0, 0)
    assert loss(0) > 0
    expected = 1024 * loss(0) + loss(1024)
    previous = numba.get_num_threads()
    try:
        amounts = []
        for threads in (1, 2):
            numba.set_num_threads(threads)
            amounts.append(today(book).net["catastrophe"][0])
        assert amounts == pytest.approx([expected, expected], rel=1e-9)
    finally:
        numba.set_num_threads(previous)


def test_minimum_floor(run_file):
    capital = {"Minimum_Capital_Floor": 3_999_999}
    path = run_file("TERM", "low_floor", Currency="EUR", Capital=capital)
    with pytest.raises(ConfigError, match="Minimum_Capital_Floor.*4,000,000"):
        check(path)
    local = run_file("TERM", "local_floor", Capital={})
    notes = sii.basis(load_run_config(local), local.parent).notes
    assert any("no absolute floor" in note for note in notes)


def part(up=0, mass=0, bonuses=0):
    result = RunOff.nil(1)
    result.exposures["policies"][0] = 1
    result.exposures["bonuses"][0] = bonuses
    for losses in (result.gross, result.net):
        losses["lapse_up"][0] = up
        losses["lapse_mass"][0] = mass
    return result


def test_product_order_at_lapse_tie(run_file, monkeypatch):
    parts = {
        "TERM": part(1_000_000),
        "PARTICIPATING": part(1.07, 2_000_003.21, 3_000_000),
        "CREDIT_LIFE": part(1.07),
    }

    def losses(child, factory, *args):
        return (parts[factory.made_from],) * 2

    def policy_values(child, *args, **kwargs):
        zero = np.zeros(child.points.frame.height)
        return dict.fromkeys(("gross", "recoverable", "duration"), zero)

    monkeypatch.setattr(sii, "_run_offs", losses)
    monkeypatch.setattr(sii, "_market_changes", lambda *args: {})
    monkeypatch.setattr(sii, "_policy_values", policy_values)
    past = {"Premiums": 20_000_000, "Premiums_Year_Before": 20_000_000}
    path = run_file("TERM", "order", Capital={"Bonus_Cut": 0.5, "Past_Years": past})
    config = json.loads(path.read_text())
    for code in ("PARTICIPATING", "CREDIT_LIFE"):
        other = json.loads(run_file(code, "order_input").read_text())
        for key, value in other["Inputs"]["Replace"].items():
            config["Inputs"]["Replace"].setdefault(key, value)

    for codes in (list(parts), ["PARTICIPATING", "CREDIT_LIFE", "TERM"]):
        config["Products_to_run"] = codes
        path.write_text(json.dumps(config))
        run(path)
        table = pl.read_csv(Path(config["Output_path"]) / "solvency_ii_capital.csv")
        scr = table.filter(Item="solvency_capital_requirement")["AMOUNT"].item()
        # Up wins the tie after relief. Operational risk is capped at 30% of gross up.
        assert scr == pytest.approx(1_000_001.605 + 0.30 * 1_000_002.14, rel=1e-10)


def test_workbook_currency(run_file, tmp_path):
    file = tmp_path / "rates.xlsx"
    with xlsxwriter.Workbook(file) as book:
        for title in ("Basic RFR", "RFR with VA"):
            sheet = book.add_worksheet("No Phasing-In_" + title)
            sheet.write_row("F7", ["Parameter", "EUR", "USD"])
            sheet.write_row("F8", ["LLFR", 0.02, 0.05])
            sheet.write_row("F9", ["VA*", 0, 0])
            sheet.write_row("H16", ["Maturity", "EUR", "USD"])
            for year in range(1, 41):
                sheet.write_row(15 + year, 7, [year, 0.02, 0.05])
    path = run_file("TERM", "usd", Currency="USD", Curve={"Path": str(file)})
    config = load_run_config(path)
    assert sii.basis(config, path.parent).curve.basic[0] == 0.05
    with xlsxwriter.Workbook(file) as book:
        for title in ("RFR_spot_no_VA", "RFR_spot_with_VA"):
            sheet = book.add_worksheet(title)
            sheet.write_row("B2", ["Country", "Euro", "United States"])
            sheet.write_row("C3", ["EUR_31_12_2025_SWP", "US_31_12_2025_SWP"])
            sheet.write_row("B8", ["LLP", 20, 30])
            sheet.write_row("B9", ["UFR", 3, 4])
            sheet.write_row("B10", ["VA", 0, 0])
            for year in range(1, 41):
                sheet.write_row(15 + year, 1, [year, 0.02, 0.05])
    with pytest.raises(InputError, match="Column"):
        sii.basis(config, path.parent)


def term(run_file, start, years):
    fields = {"Policy Start Date": start, "Policy Term (Years)": 2, "Premium Payment Term": 2}
    return policy_file(run_file("TERM", "term_edge"), years, fields)


def test_incomplete_projection(run_file):
    with pytest.raises(ConfigError, match="Projection_Term"):
        check(term(run_file, "2025-01-01", 1))


def test_future_cover(run_file):
    book = Projection(term(run_file, "2026-03-01", 4), ZERO)
    assert book.base["premium_income"][0, 1:].sum() > 0
    assert today(book).exposures["at_risk"][0] == 0


def credit(run_file, start):
    fields = {"Policy start date": start, "Reducing SA": 0, "Premium": 20_000}
    return Projection(policy_file(run_file("CREDIT_LIFE", "level"), 8, fields), ZERO)


def test_level_mass_lapse(run_file):
    book = credit(run_file, "2025-01-01")
    # Half the single premium, with 60 of 72 months remaining.
    surrender = 0.5 * 20_000 * 60 / 72
    net = book.value(book.base, 0, 0)[1]
    assert today(book).net["lapse_mass"][0] == pytest.approx(0.4 * (surrender - net))


def test_no_default_without_risk_transfer():
    parts = {"TERM": part(75), "PARTICIPATING": part(mass=100, bonuses=100)}
    result = requirement(parts, CapitalSettings(Bonus_Cut=0.5), "before_2027", 0.01)
    assert result["life"][0] == 75
    assert result["default"][0] == 0


def test_a_reinsurer_with_a_probability_of_zero_changes_nothing():
    """Its loss given default must not lift the limits for the banks."""
    reinsured = part(75)
    reinsured.gross["lapse_up"][0] = 400
    reinsured.exposures["recoverable"][0] = 1000
    today = Market({"TERM": {}}, [Asset("Bank", "cash", 100.0, 4)])
    flat = np.zeros(4)
    curve = Curve("flat", flat, None, 0.0, up=flat, down=flat)
    amounts = [
        requirement(
            {"TERM": reinsured},
            CapitalSettings(),
            "before_2027",
            probability,
            curve=curve,
            today=today,
        )["default"][0]
        for probability in (0.0, None)
    ]
    assert amounts[0] == amounts[1] > 0


def test_macro_adjustment():
    published = PublishedCurve("flat", np.zeros(4))
    adjustment = {
        "Sensitivity_Ratio": 0,
        "Risk_Corrected_Spread": 0,
        "Macro_Adjustment": 0.01,
        "First_Smoothing_Point": 1,
        "Ultimate_Forward_Rate": 0,
        "Last_Liquid_Forward_Rate": 0,
        "Last_Forward_Weight": 0.5,
        "Convergence_Speed": 0.11,
    }

    def adjusted(currency):
        settings = SolvencySettings(
            Currency=currency, Curve={"Path": "flat.csv"}, Volatility_Adjustment=adjustment
        )
        return run_curve(published, settings, "from_2027").best_estimate

    with pytest.raises(ConfigError, match="Macro_Adjustment"):
        adjusted("USD")
    expected = second.adjusted_rates_from_2027([0] * 4, 1, 0, 0, 0.5, 0.11, 0.01)
    np.testing.assert_allclose(adjusted("EUR"), expected, rtol=1e-10)


def test_single_premium_already_paid(run_file):
    book = credit(run_file, "2025-12-01")
    assert book.base["premium_income"][0, 0] == 20_000
    assert today(book).exposures["premiums"][0] == 0


def test_linked_claim_expenses(run_file):
    book = Projection(run_file("UNIT_LINKED", "expenses"), ZERO)
    names = ("acquisition_cost", "expense_outgo", "claim_expenses")
    assert book.base["claim_expenses"][:, 1:13].sum() > 0
    expenses = sum(book.base[name][:, 1:13].sum() for name in names)
    assert today(book).exposures["linked_expenses"][0] == pytest.approx(expenses)


@pytest.mark.parametrize("expenses, total", [(400, 7.20), (880, 14.40)])
def test_margin_weights_use_each_products_projection(expenses, total):
    parts = {"TERM": part(), "UNIT_LINKED": part()}
    for product in parts.values():
        product.net["expense"][0] = 10
    parts["UNIT_LINKED"].exposures["linked_expenses"][0] = 400
    past = {"Premiums": 0, "Premiums_Year_Before": 0, "Unit_Linked_Expenses": expenses}
    settings = CapitalSettings(Past_Years=past)
    _, shares = shared_margin(parts, settings, "before_2027", None, np.zeros(1))
    # 6% of (20 + 25% of past expenses), split in the projected ratio 10 to 110.
    assert shares == pytest.approx({"TERM": total / 12, "UNIT_LINKED": total * 11 / 12})
