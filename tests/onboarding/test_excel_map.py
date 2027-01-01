"""Compare three workbooks in layouts of their own through a map of where things stand."""

import json
import re
from datetime import date
from zipfile import ZipFile

import pytest
import xlsxwriter
from pytest import approx

from avk.cli import main
from avk.onboarding.excel_map import Item, Rates, Reader, Results, parse_map, read_model
from avk.onboarding.excel_suggest import suggest_map
from avk.onboarding.xlsx import Number, model_cells
from avk.runtime.errors import InputError
from scripts.messy_excel_models import generate

RENEWAL = {"section": "renewal", "index": 0}


def across(top):
    return {
        "place": {
            "sheet": "Flows",
            "first_cell": f"E{top + 1}",
            "last_cell": f"V{top + 11}",
            "direction": "across",
            "headings": "B",
        },
        "policy": {"cell": f"C{top}"},
        "figures": {
            "lives_begin": {"source": "In force at start"},
            "deaths": {"source": "Deaths"},
            "lapses": {"source": "Lapses"},
            "lives_end": {"source": "In force at end"},
            "premiums": {"source": "Premium income"},
            "death_benefits": {"source": "Death claims", "negative": True},
            "renewal_expenses": {"source": "Renewal expenses", "negative": True},
        },
    }


def term_map():
    return {
        "schema": "avk.excel-map/1",
        "product": {"constant": "TERM"},
        "valuation_date": {"cell": "Basis!E4"},
        "projection_years": {"constant": 31},
        "policies": {
            "place": {"sheet": "Book", "first_cell": "B7", "headings": "5"},
            "fields": {
                "Policy Number": {"source": "Pol no"},
                "Policy Start Date": {"source": "Commencement"},
                "Policy Term (Years)": {"source": "Term"},
                "Premium Payment Term": {"source": "PPT"},
                "Age at Policy Start": {"source": "Entry age"},
                "Gender": {"source": "Sex"},
                "Smoking Status": {"source": "Smoker", "codes": {"N": "NS", "Y": "S"}},
                "Sum Assured": {"source": "Sum insured"},
                "Premium Amount": {"source": "Annual prem"},
                "Premium Frequency": {"source": "Mode", "codes": {"Monthly": 12}},
                "Distribution Channel": {"constant": 0},
                "Policy Status": {"constant": 1},
                "Currency": {"constant": "EUR"},
            },
        },
        "assumptions": [
            {
                "table": "mortality",
                "place": {"sheet": "Qx", "first_cell": "B7", "headings": "4:5"},
                "axis": "age",
                "values": [
                    {
                        "source": "Annual rate per mille Males",
                        "unit": "per_mille",
                        "keys": {"field": "male"},
                    },
                    {
                        "source": "annual rate per mille females",
                        "unit": "per_mille",
                        "keys": {"field": "female"},
                    },
                ],
            },
            {
                "table": "lapse_rates_term",
                "place": {
                    "sheet": "Lapses",
                    "first_cell": "C3",
                    "direction": "across",
                    "headings": "B",
                },
                "values": [{"source": "Lapse % a year", "unit": "percent"}],
            },
            {
                "table": "expenses_term",
                "values": [
                    {"cell": "Basis!E6", "keys": {**RENEWAL, "field": "fixed_expenses"}},
                    {"cell": "Basis!E7", "keys": {**RENEWAL, "field": "of_prem"}},
                ],
            },
            {
                "table": "product_parameters",
                "values": [{"cell": "Basis!E8", "keys": {"parameter": "Inflation"}}],
            },
            {"table": "mortality_loadings_term", "values": [{"constant": 1}]},
            {
                "table": "premium_frequency_factors",
                "values": [{"cell": "Basis!E9", "keys": {"frequency": 12, "field": "term"}}],
            },
        ],
        "results": [across(4), across(18)],
    }


def endowment_map():
    sheets = {"Pol 2001": "2001", "Pol 2002": "2002"}
    return {
        "schema": "avk.excel-map/1",
        "product": {"constant": "NONPAR_SAVINGS"},
        "valuation_date": {"cell": "Basis!C3"},
        "projection_years": {"constant": 31},
        "policies": {
            "place": {
                "sheets": sheets,
                "first_cell": "D4",
                "last_cell": "D15",
                "direction": "across",
                "headings": "B",
            },
            "fields": {
                "Policy Start Date": {"source": "Start date"},
                "Policy Term (Years)": {"source": "Policy term"},
                "Premium Payment Term": {"source": "Premium term"},
                "Age at Policy Start": {"source": "Age at entry"},
                "Gender": {"source": "Gender"},
                "Distribution Channel": {"constant": 0},
                "Premium Amount": {"source": "Annual premium"},
                "Premium Frequency": {"source": "Premiums a year"},
                "Maturity Sum Assured": {"source": "Maturity sum assured"},
                "Death Sum Assured": {"source": "Death sum assured"},
                "Premiums Paid to Date": {"source": "Premiums paid to date"},
                "Policy Status": {"constant": 1},
                "Currency": {"source": "Currency"},
            },
        },
        "assumptions": [
            {
                "table": "mortality",
                "place": {"sheet": "Mortality", "first_cell": "A4", "headings": "2"},
                "axis": "age",
                "values": [
                    {
                        "source": "Male per mille",
                        "unit": "per_mille",
                        "keys": {"field": "male"},
                    },
                    {
                        "source": "Female per mille",
                        "unit": "per_mille",
                        "keys": {"field": "female"},
                    },
                ],
            },
            {
                "table": "surrender_rates_nonpar_savings",
                "place": {"sheet": "Basis", "first_cell": "B13", "headings": "11"},
                "values": [{"source": "Surrender rate %", "unit": "percent"}],
            },
            {
                "table": "expenses_nonpar_savings",
                "values": [
                    {"cell": "Basis!C5", "keys": {**RENEWAL, "field": "fixed_expenses"}},
                    {"cell": "Basis!C6", "keys": {**RENEWAL, "field": "of_prem"}},
                ],
            },
            {
                "table": "product_parameters",
                "values": [{"cell": "Basis!C7", "keys": {"parameter": "Inflation"}}],
            },
            {
                "table": "premium_frequency_factors",
                "values": [{"constant": 1, "keys": {"frequency": 1}}],
            },
        ],
        "results": [
            {
                "place": {"sheets": sheets, "first_cell": "B21", "headings": "18:19"},
                "figures": {
                    "deaths": {"source": "Lives Deaths"},
                    "lapses": {"source": "Lives Surrenders"},
                    "lives_end": {"source": "Lives In force"},
                    "premiums": {"source": "Income Premiums"},
                    "renewal_expenses": {"source": "Outgo Expenses", "negative": True},
                    "maturity_benefits": {"source": "Outgo Maturity", "negative": True},
                },
            }
        ],
    }


def annuity_map():
    thousand = {"scale": "thousand"}
    return {
        "schema": "avk.excel-map/1",
        "product": {"constant": "DEFERRED_ANNUITY"},
        "valuation_date": {"cell": "Setup!C2"},
        "projection_years": {"constant": 61},
        "policies": {
            "place": {"sheet": "Annuitants", "first_cell": "A5", "headings": "3"},
            "fields": {
                "Policy Number": {"source": "Contract number"},
                "Policy Start Date": {"source": "Start date"},
                "Age at Policy Start": {"source": "Entry age"},
                "Gender": {"source": "Sex"},
                "Distribution Channel": {"constant": 0},
                "Deferral Period (Years)": {"source": "Deferral period"},
                "Premium Amount": {"source": "Premium (000s)", **thousand},
                "Premium Frequency": {"source": "Premium frequency"},
                "Premium Payment Term": {"source": "Payment term"},
                "Guaranteed Crediting Rate": {"source": "Crediting rate %", "unit": "percent"},
                "Account Value": {"source": "Fund value (000s)", **thousand},
                "Premiums Paid to Date": {"source": "Premiums paid (000s)", **thousand},
                "Guarantee Period (Months)": {"source": "Guarantee months"},
                "Payment Timing": {"source": "Timing"},
                "Policy Status": {"source": "Status"},
                "Monthly Income": {"source": "Monthly annuity (000s)", **thousand},
                "Currency": {"constant": "EUR"},
            },
        },
        "assumptions": [
            {
                "table": "annuitant_mortality",
                "place": {
                    "sheet": "Mortality",
                    "first_cell": "B3",
                    "direction": "across",
                    "headings": "A",
                },
                "axis": "age",
                "values": [
                    {"source": "Males %", "unit": "percent", "keys": {"field": "male"}},
                    {"source": "Females %", "unit": "percent", "keys": {"field": "female"}},
                ],
            },
            {
                "table": "product_parameters",
                "values": [
                    {"cell": "Setup!C4", "keys": {"parameter": "annual_management_charge"}},
                    {"cell": "Setup!C5", "keys": {"parameter": "monthly_policy_fee"}},
                ],
            },
            {"table": "annuity_factors_deferred_annuity", "values": [{"cell": "Setup!C6"}]},
            {
                "table": "premium_frequency_factors",
                "values": [{"constant": 1, "keys": {"frequency": 1}}],
            },
        ],
        "results": [
            {
                "place": {"sheet": "Projection", "first_cell": "B4", "headings": "2"},
                "policy": {"source": "Contract"},
                "figures": {
                    "vestings": {"source": "Vestings"},
                    "monthly_income": {"source": "Annuity a month (000s)", "unit": "thousand"},
                    "alive_begin": {"source": "Alive at start"},
                    "payments": {"source": "Paid (000s)", "unit": "thousand", "negative": True},
                },
            }
        ],
    }


MAPS = {
    "term-across": term_map,
    "endowment-by-policy": endowment_map,
    "annuity-thousands": annuity_map,
}


def compare(tmp_path, workbook, chosen, *args, status=0):
    file = tmp_path / "map.json"
    file.write_text(json.dumps(chosen), encoding="utf-8")
    page = tmp_path / "check.html"
    line = ["compare-excel", str(workbook), "--map", str(file), "--output", str(page), *args]
    result = main(line)
    text = page.read_text(encoding="utf-8") if page.exists() else ""
    assert result == status, text[:900]
    return text


def summary(page):
    rows = re.findall(r"<tr class=figure><td>(.*?)</tr>", page)
    return {row.split("<td>")[0]: row.split("<td>")[1:] for row in rows}


@pytest.mark.parametrize(
    ("name", "figure", "cause", "total"),
    [
        ("term-across", "Death benefits", "Round the amount to cents", 252),
        (
            "endowment-by-policy",
            "Renewal expenses",
            "Charge renewal expenses on closing lives",
            162,
        ),
        ("annuity-thousands", "Annuity payments", "Pay the annuity in advance", 32),
    ],
)
def test_the_planted_difference_is_the_only_one(tmp_path, name, figure, cause, total):
    page = compare(tmp_path, generate(tmp_path, name), MAPS[name]())
    figures = summary(page)
    assert figures[figure][2].startswith(cause + " ("), figures
    assert "0 unexplained" in page and f"<p>{total} results." in page
    assert {row[2] for key, row in figures.items() if key != figure} == {"Nothing differs"}
    assert "No compared figure moved" in page and "could not change" not in page


@pytest.fixture(scope="module")
def term(tmp_path_factory):
    return generate(tmp_path_factory.mktemp("books"), "term-across")


def read(workbook, chosen, tmp_path):
    reader = Reader(model_cells(workbook, as_is=True))
    return read_model(reader, parse_map(chosen), None, tmp_path)


def test_a_guess_waits_for_a_person(tmp_path, term, capsys):
    chosen = term_map()
    premiums = chosen["results"][0]["figures"]["premiums"]
    premiums.update(confirmed=False, reason="Income could also mean interest.")
    chosen["policies"]["fields"]["Currency"].update(confirmed=False)
    assert compare(tmp_path, term, chosen, status=1) == ""
    said = capsys.readouterr().out
    assert "Unsure: 2" in said and "Nothing was compared" in said
    numbers = re.findall(r"^  (\d+)\. (.*)$", said, re.M)
    assert numbers[1][1] == "premiums: heading Premium income. Income could also mean interest."
    # Confirm one: the other still waits, under the number it had.
    assert compare(tmp_path, term, chosen, "--confirm", numbers[0][0], status=1) == ""
    assert re.findall(r"^  (\d+)\.", capsys.readouterr().out, re.M) == [numbers[1][0]]
    with_error = compare(tmp_path, term, chosen, "--confirm", "999", status=1)
    assert with_error == "" and "No guess 999" in capsys.readouterr().err
    assert "252 results" in compare(tmp_path, term, chosen, "--confirm", "all")
    saved = json.loads((tmp_path / "map.json").read_text(encoding="utf-8"))
    assert saved["results"][0]["figures"]["premiums"]["confirmed"] is True


def test_a_wrong_unit_is_named(tmp_path, term):
    chosen = term_map()
    for part in chosen["results"]:
        part["figures"] = {"premiums": {"source": "Premium income", "unit": "thousand"}}
    assert (
        "Where they differ, Excel is 1000 times AVK"
        in summary(compare(tmp_path, term, chosen))["Premiums"][2]
    )


def test_rates_that_the_workbook_lacks_are_proved_to_matter(tmp_path, term):
    chosen = term_map()
    chosen["assumptions"] = [
        part for part in chosen["assumptions"] if part["table"] != "expenses_term"
    ]
    page = compare(tmp_path, term, chosen)
    moved = re.findall(r"<li>(expenses_term [^<]*)</li>", page)
    assert moved == [
        "expenses_term renewal 0.0 fixed_expenses: renewal_expenses",
        "expenses_term renewal 0.0 of_prem: renewal_expenses",
    ]


def edited(chosen, path, value):
    *steps, last = path
    target = chosen
    for step in steps:
        target = target[step]
    if value is None:
        del target[last]
    else:
        target[last] = value
    return chosen


FIGURES = ("results", 0, "figures")
MORTALITY = ("assumptions", 0)


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ((*FIGURES, "premiums", "source"), "Premia", "Flows has no heading Premia.*Premium income"),
        ((*FIGURES, "premiums", "cell"), "Basis!E4", "one of source, cell or constant"),
        ((*FIGURES, "premiums", "unit"), "dollars", "results.0.figures.premiums.unit"),
        (("results", 1, "policy", "cell"), "C4", "Flows!E21 and Flows!E7 both give lives_begin"),
        (("results", 0, "place", "sheet"), "Flow", "no sheet Flow"),
        (("results", 0, "place", "headings"), "4", "columns A:B for across"),
        (("results", 0, "place", "first_cell"), "D5", "Expected a month at Flows!B5"),
        (("results", 0, "policy"), None, "one of policy or sheets"),
        (("policies", "fields", "Sum Assured"), None, "where these policy fields stand: Sum As"),
        (("policies", "fields", "Smoking Status", "codes"), {"Y": "S"}, "Book!B7"),
        (("policies", "fields", "Fund"), {"constant": 1}, "no policy field Fund"),
        (("valuation_date", "cell"), "Basis!E40", "Basis!E40 is empty"),
        (("projection_years", "constant"), 400, "1 to 100 projection years"),
        ((*MORTALITY, "table"), "deaths", "no table deaths"),
        ((*MORTALITY, "axis"), "channel", "mortality has no channel"),
        ((*MORTALITY, "place"), None, "Give a place"),
        ((*MORTALITY, "values", 0, "keys", "field"), "men", "no field men.*male"),
        ((*MORTALITY, "values", 0, "keys", "sex"), "male", "no sex"),
        (("assumptions", 2, "values", 1, "unit"), "percent", "shown with a percent sign"),
        (("assumptions", 2, "values", 1, "cell"), "Basis!B7", "Expected a number at Basis!B7"),
    ],
)
def test_say_what_to_correct(tmp_path, term, path, value, message):
    with pytest.raises(InputError, match=message):
        read(term, edited(term_map(), path, value), tmp_path)


def test_months_outside_the_projection_are_counted(tmp_path, term):
    chosen = term_map()
    for part in chosen["results"]:
        part["month_shift"] = -10
    page = compare(tmp_path, term, chosen)
    assert "126 more fall outside the projection" in page


def test_only_a_cell_in_use_must_be_sound(tmp_path):
    path = tmp_path / "broken.xlsx"
    with xlsxwriter.Workbook(path) as book:
        sheet = book.add_worksheet("A")
        sheet.merge_range("A1:C1", "Two\nlines")
        sheet.write("A2", "x" * 400)
        sheet.write_formula("B3", "=1/0", None, "#DIV/0!")
        sheet.write("C3", 2)
    with ZipFile(path, "a") as archive:
        archive.writestr("xl/printerSettings/printerSettings1.bin", b"page setup")
    reader = Reader(model_cells(path, as_is=True))
    assert reader.at("A!C1") == "Two lines" and len(reader.at("A!A2")) == 256
    assert reader.at("'A'!$C$3") == "2"
    with pytest.raises(InputError, match="A!B3 has no reliable value"):
        reader.at("A!B3")
    with pytest.raises(InputError, match="Use short, plain text at A!A1"):
        model_cells(path)


def small(tmp_path, results, rates=()):
    """One term policy on small sheets, for what a reader must refuse."""
    path = tmp_path / "small.xlsx"
    with xlsxwriter.Workbook(path) as book:
        for name, rows in (("Results", results), ("Rates", rates)):
            page = book.add_worksheet(name)
            for r, row in enumerate(rows):
                page.write_row(r, 0, row)
    return Reader(model_cells(path, as_is=True))


def test_a_result_without_a_policy_number_stops(tmp_path):
    reader = small(tmp_path, [["Policy", "Month", "Premium"], ["P1", 1, 5], [None, 2, 6]])
    part = Results.model_validate(
        {
            "place": {"sheet": "Results", "first_cell": "B2", "headings": "1"},
            "policy": {"source": "Policy"},
            "figures": {"premiums": {"source": "Premium"}},
        }
    )
    with pytest.raises(InputError, match="B3 has no policy number beside it. Fill in Policy"):
        reader.results((part,), date(2025, 12, 31))


@pytest.mark.parametrize(("second", "stops"), [(1.5, True), (1.4, False)])
def test_two_values_for_one_rate_stop(tmp_path, second, stops):
    reader = small(tmp_path, [["x"]], [["Age", "Male", "Men"], [45, 0.014, second]])
    example = {0: {"age": "45", "field": "male", "value": "0.1"}}
    parts = [
        Rates.model_validate(
            {
                "table": "mortality",
                "place": {"sheet": "Rates", "first_cell": "A2", "headings": "1"},
                "axis": "age",
                "values": [{"source": title, "unit": unit, "keys": {"field": "male"}}],
            }
        )
        for title, unit in (("Male", "fraction"), ("Men", "percent"))
    ]
    if stops:
        with pytest.raises(InputError, match="Rates!B2 and Rates!C2 give mortality two values"):
            reader.rates("mortality", parts, example)
    else:
        assert float(reader.rates("mortality", parts, example)[0][0]["value"]) == approx(0.014)


def test_a_zero_shown_in_per_cent_is_zero_in_any_unit():
    zero, one = Number("0"), Number("0.01")
    for value in (zero, one):
        value.at, value.code = "Flow!B2", "0%"
    item = Item(source="Monthly mortality %", unit="percent")
    assert Reader({}).number(item, zero) == 0
    with pytest.raises(InputError, match="shown with a percent sign"):
        Reader({}).number(item, one)


def test_a_policy_rate_with_a_percent_sign_is_a_fraction(tmp_path):
    cells = model_cells(generate(tmp_path, "annuity-thousands"), as_is=True)
    for row in (5, 6):  # 2 under "Crediting rate %" becomes 2%, which Excel stores as 0.02
        old = cells["Annuitants"][row][8]
        new = cells["Annuitants"][row][8] = Number("0.02")
        new.at, new.code = old.at, "0%"
    with pytest.raises(InputError, match="Annuitants!I5 is shown with a percent sign"):
        read_model(Reader(cells), parse_map(annuity_map()), None, tmp_path)
    rate = suggest_map(cells)["policies"]["fields"]["Guaranteed Crediting Rate"]
    assert rate["unit"] == "fraction" and rate["confirmed"]


def test_what_avk_does_not_change_is_said(tmp_path, term):
    page = compare(tmp_path, term, term_map())
    said = re.search(r"but not the zeros and the starts of expense bands in ([^.]*)\.", page)
    assert said and "expenses_term" in said[1] and "product_parameters" in said[1]
