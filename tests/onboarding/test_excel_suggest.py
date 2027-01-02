"""A first map of a workbook without AI: right on three messy books, unsure where words fail."""

import json
import re

import pytest
import xlsxwriter

from avk.cli import main
from avk.onboarding.excel_map import Reader, guesses, parse_map, read_model
from avk.onboarding.excel_suggest import suggest_map
from avk.onboarding.xlsx import model_cells
from avk.runtime.errors import AvkError
from scripts.messy_excel_models import generate
from tests.onboarding.test_excel_map import MAPS, summary

OTHER_COVERS = (
    "accidental_death_rider",
    "critical_illness_rider",
    "disability_rider",
    "credit_life",
)
POLICIES = [
    ["Policy number", "Start date", "Term", "Age", "Sex", "Sum assured", "Annual premium"],
    [1001, "2020-01-01", 10, 40, "M", 100000, 500],
    [1002, "2020-01-01", 10, 41, "F", 100000, 500],
]


def workbook(tmp_path, **sheets):
    path = tmp_path / "book.xlsx"
    with xlsxwriter.Workbook(path) as book:
        for name, rows in sheets.items():
            page = book.add_worksheet(name)
            for r, row in enumerate(rows):
                page.write_row(r, 0, row)
    return model_cells(path, as_is=True)


def suggestion(tmp_path, **sheets):
    found = suggest_map(workbook(tmp_path, **sheets))
    return dict(guesses(found)), found["not_placed"]


def read(cells, chosen, folder):
    return read_model(Reader(cells), parse_map(chosen), None, folder)


@pytest.mark.parametrize(
    ("name", "unsure"),
    [
        ("term-across", {"Age at Policy Start", "Smoking Status"}),
        ("endowment-by-policy", {"Premium Frequency", "lives_end", "renewal_expenses"}),
        ("annuity-thousands", {"Premium Amount", "payments"}),
    ],
)
def test_the_suggestion_reads_what_a_person_would_map(tmp_path, name, unsure):
    cells = model_cells(generate(tmp_path, name), as_is=True)
    first = suggest_map(cells)
    assert unsure <= {n for n, item in guesses(first) if not item["confirmed"]}
    assert all(item["reason"] for _, item in guesses(first))
    model, points = read(cells, first, tmp_path)
    known, wanted = read(cells, MAPS[name](), tmp_path)
    assert points.keys() >= wanted.keys()
    assert {p: points[p] for p in wanted} == wanted
    # The currency is only a label, and the factors of other covers touch no policy here.
    for row in (*model.policies.values(), *known.policies.values()):
        row["Currency"] = ""
        row["Smoking Status"] = row.get("Smoking Status", "")[:1]
    assert model.policies == known.policies
    for table, rows in known.tables.items():
        other = {i for i, row in rows.items() if row.get("field") in OTHER_COVERS}
        for i in rows.keys() - other:
            assert model.tables[table][i] == rows[i]


@pytest.mark.parametrize(
    ("name", "left", "figure", "cause"),
    [
        ("term-across", 3, "Death benefits", "Round the amount to cents"),
        ("endowment-by-policy", 3, "Renewal expenses", "Charge renewal expenses on closing lives"),
        ("annuity-thousands", 1, "Annuity payments", "Pay the annuity in advance"),
    ],
)
def test_the_planted_difference_is_named_after_a_person_confirms(
    tmp_path, capsys, name, left, figure, cause
):
    book = str(generate(tmp_path, name))
    file, page = tmp_path / "map.json", tmp_path / "check.html"
    assert main(["compare-excel", book, "--suggest-map", str(file)]) == 0
    said = capsys.readouterr().out
    sure, unsure = (
        int(re.search(rf"^{word}: (\d+)", said, re.M)[1]) for word in ("Sure", "Unsure")
    )
    assert sure + unsure == len(guesses(json.loads(file.read_text(encoding="utf-8"))))
    assert f"Not placed: {left}\n" in said and "--confirm all" in said
    compare = ["compare-excel", book, "--map", str(file), "--output", str(page)]
    assert main(compare) == 1 and not page.exists()
    assert main([*compare, "--confirm", "all"]) == 0
    text = page.read_text(encoding="utf-8")
    assert "0 unexplained" in text and "No compared figure moved" in text
    figures = summary(text)
    assert figures.pop(figure)[2].startswith(f"{cause} (")
    assert {row[2] for row in figures.values()} == {"Nothing differs"}


def test_a_second_suggestion_keeps_the_map_of_a_person(tmp_path, capsys):
    book, file = str(generate(tmp_path, "annuity-thousands")), tmp_path / "map.json"
    file.write_text("{}", encoding="utf-8")
    assert main(["compare-excel", book, "--suggest-map", str(file)]) == 1
    assert "exists. Choose another name" in capsys.readouterr().err
    assert file.read_text(encoding="utf-8") == "{}"


def test_two_titles_for_one_table_are_unsure(tmp_path):
    rates = [["Age", "Male smoker", "Male non-smoker", "Female"]]
    rates += [[age, 0.002, 0.001, 0.0015] for age in range(30, 70)]
    found, left = suggestion(tmp_path, Policies=POLICIES, Mortality=rates)
    assert "Male non-smoker fits as well" in found["mortality male"]["reason"]
    assert not found["mortality male"]["confirmed"] and found["mortality female"]["confirmed"]
    assert "Mortality!C2 Male non-smoker" in left


@pytest.mark.parametrize(
    ("title", "scale", "unit", "sure"),
    [
        ("Male", 1, "fraction", True),
        ("Male", 1000, "per_mille", False),
        ("Male per mille", 1000, "per_mille", True),
        ("Male %", 1000, "per_mille", False),
    ],
)
def test_a_unit_is_sure_when_the_title_and_the_size_agree(tmp_path, title, scale, unit, sure):
    rates = [["Age", title], *([age, 0.001 * scale] for age in range(30, 50))]
    found, _ = suggestion(tmp_path, Policies=POLICIES, Mortality=rates)
    assert (found["mortality male"]["unit"], found["mortality male"]["confirmed"]) == (unit, sure)


def test_what_has_no_place_is_listed(tmp_path):
    grid = [["Mortality"], ["Age and duration", 0, 1, 2]]
    grid += [[age, 0.001, 0.0012, 0.0014] for age in range(30, 70)]
    flows = [["Month", "Premium", "Reserve"], *([m, 41.67, 3.1] for m in range(1, 13))]
    found, left = suggestion(tmp_path, Policies=POLICIES, Rates=grid, Flow=flows)
    assert "Flow!C2 Reserve" in left
    assert any(line.startswith("Rates!") for line in left)
    assert "mortality" in next(line for line in left if "invented example fills" in line)
    assert not found["policy of the results"]["confirmed"]  # no policy number beside the months
    assert found["premiums"]["source"] == "Premium"


def test_say_what_to_do_when_a_suggestion_cannot_start(tmp_path, capsys):
    path = tmp_path / "book.xlsx"
    for rows, message in (
        ([["Hello", "world"]], "AVK found no policy data"),
        ([["Product"], ["Valuation date"], ["Projection years"], ["Table"]], "without a map"),
    ):
        with xlsxwriter.Workbook(path) as book:
            page = book.add_worksheet("Assumptions")
            for r, row in enumerate(rows):
                page.write_row(r, 0, row)
        assert main(["compare-excel", str(path), "--suggest-map", str(tmp_path / "m.json")]) == 1
        assert message in capsys.readouterr().err
    assert not (tmp_path / "m.json").exists()
    assert main(["compare-excel", str(path)]) == 1 and "--output" in capsys.readouterr().err


def months(*titles, first=1, rows=None):
    return [["Month", *titles], *([m, *(rows or (41.67,))] for m in range(first, first + 12))]


@pytest.mark.parametrize(
    ("above", "owner", "sure"),
    [
        (["Policy 2"], {"constant": "2"}, True),
        (["Policy no", 2], {"cell": "B1"}, True),
        (["Version", 2], {"cell": "B1"}, False),
        (["Version", "2"], {"cell": "B1"}, False),
        (["Notes"], {"source": "Opening lives"}, False),
    ],
)
def test_a_block_belongs_to_the_policy_that_a_title_names(tmp_path, above, owner, sure):
    policies = [POLICIES[0], [1, *POLICIES[1][1:]], [2, *POLICIES[2][1:]]]
    flows = [above, [], *months("Opening lives", "Premium", rows=(1, 41.67))]
    found, _ = suggestion(tmp_path, Policies=policies, Flow=flows)
    item = found["policy of the results"]
    assert {k: item[k] for k in owner} == owner and item["confirmed"] is sure, item


@pytest.mark.parametrize(("above", "sure"), [("2", False), ("Policy 2", False), ("Policy 1", True)])
def test_a_number_above_a_block_that_contradicts_the_sheet_name_is_unsure(tmp_path, above, sure):
    policies = [POLICIES[0], [1, *POLICIES[1][1:]], [2, *POLICIES[2][1:]]]
    sheets = {"Policies": policies, "Policy 1": [[above], [], *months("Premium")]}
    found, _ = suggestion(tmp_path, **sheets)
    if sure:
        assert found["results block"]["sheets"] == {"Policy 1": "1"}
    else:
        item = found["policy of the results"]
        assert not item["confirmed"] and "the sheet is for policy 1" in item["reason"]


def test_short_month_names_are_months(tmp_path):
    flows = [[None, "Premium"], *([f"M{m}", 41.67] for m in range(15, 27))]
    found, _ = suggestion(tmp_path, Policies=POLICIES, Flow=flows)
    assert "It starts at 15" in found["results block"]["reason"]
    assert not found["results block"]["confirmed"]


def test_a_sheet_name_that_contradicts_its_policy_number_is_unsure(tmp_path):
    def page(number):
        fields = [[title, value] for title, value in zip(*POLICIES[:2], strict=True)]
        return [["Policy number", number], *fields[1:], [], *months("Premium")]

    sheets = {"Pol 1001": page(1002), "Pol 1002": page(1001)}
    found, _ = suggestion(tmp_path, **sheets)
    assert found["results block"]["sheets"] == {"Pol 1001": "1002", "Pol 1002": "1001"}
    assert not found["policy block"]["confirmed"]
    assert "Sheet Pol 1001 says policy 1002" in found["policy block"]["reason"]


@pytest.mark.parametrize("first", [0, 1])
@pytest.mark.parametrize("text", ["", "Month "])
def test_only_month_one_is_sure_to_be_the_first_month(tmp_path, first, text):
    flows = months("Premium", first=first)
    if text:
        flows = [[None, "Premium"], *([f"Month {m}", v] for m, v in flows[1:])]
    found, _ = suggestion(tmp_path, Policies=POLICIES, Flow=flows)
    assert found["results block"]["confirmed"] is (first == 1)


def test_rates_that_could_mean_two_things_are_unsure(tmp_path):
    path = tmp_path / "rates.xlsx"
    with xlsxwriter.Workbook(path) as book:
        percent = book.add_format({"num_format": "0%"})
        page = book.add_worksheet("Policies")
        for r, row in enumerate(POLICIES):
            page.write_row(r, 0, row)
        page = book.add_worksheet("Rates")
        page.write_row(0, 0, ["Year", "Discount rate", "Surrender rate"])
        for year in range(1, 9):
            page.write(year, 0, year)
            page.write(year, 1, 0.03, percent)
            page.write(year, 2, 0.05 if year < 5 else 5, percent if year < 5 else None)
        page = book.add_worksheet("Ages")
        page.write_row(0, 0, ["Age", "Male smoker", "Monthly qx female"])
        for r, age in enumerate(range(30, 50), 1):
            page.write_row(r, 0, [age, 0.001, 0.0001])
    found = dict(guesses(suggest_map(model_cells(path, as_is=True))))
    reasons = {name: item["reason"] for name, item in found.items() if not item["confirmed"]}
    assert "Check what it is for" in reasons["interest_rates roi"]
    assert "Only some of its cells have a percent sign" in reasons["lapse_rates_term"]
    assert "Check what smoker means" in reasons["mortality male"]
    assert "rates of a whole year" in reasons["mortality female"]


@pytest.mark.parametrize(
    ("sheet", "check"),
    [
        ("Monthly mortality", "rates of a whole year"),
        ("Mthly mortality", "rates of a whole year"),
        ("Smoker qx", "which lives"),
        ("Mortality", ""),
    ],
)
def test_the_name_of_a_sheet_can_limit_its_rates(tmp_path, sheet, check):
    rates = [["Age", "Male"], *([age, 0.001] for age in range(30, 50))]
    found, _ = suggestion(tmp_path, Policies=POLICIES, **{sheet: rates})
    item = found["mortality male"]
    assert item["confirmed"] is not bool(check) and check in item["reason"]


def test_stated_settings_are_read_and_others_are_asked(tmp_path):
    basis = [["Projection years", 10], ["Fiscal start month", 4]]
    found, _ = suggestion(tmp_path, Policies=POLICIES, Basis=basis)
    assert found["projection years"]["cell"] == "Basis!B1"
    assert found["fiscal start month"]["cell"] == "Basis!B2"
    found, _ = suggestion(tmp_path, Policies=POLICIES)
    assert found["fiscal start month"]["constant"] == 1
    assert not found["fiscal start month"]["confirmed"]


def test_too_many_blocks_stop_early(tmp_path):
    rows = [[n % 4 or "x", 5] for n in range(4000)]
    with pytest.raises(AvkError, match="Keep a smaller copy"):
        suggestion(tmp_path, Policies=POLICIES, Flow=[["Month", "Premium"], *rows])
