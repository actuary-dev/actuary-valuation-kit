"""A first map of a workbook without AI: right on three messy books, unsure where words fail."""

import json
import re

import pytest
import xlsxwriter

from avk.cli import main
from avk.onboarding.excel_map import Reader, guesses, parse_map, read_model
from avk.onboarding.excel_suggest import suggest_map
from avk.onboarding.xlsx import model_cells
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
