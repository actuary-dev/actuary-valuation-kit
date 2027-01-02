"""An AI may propose a map: it sees no amount, and nothing that it says counts as confirmed."""

import copy
import json

import pytest

from avk.onboarding.excel_assist import first_look, judge, masked
from avk.onboarding.excel_map import guesses, unsure
from avk.onboarding.excel_suggest import suggest_map
from avk.onboarding.xlsx import model_cells
from avk.runtime.errors import AvkError
from scripts.messy_excel_models import generate
from tests.onboarding.test_excel_suggest import POLICIES, workbook


@pytest.fixture(scope="module")
def cells(tmp_path_factory):
    return model_cells(generate(tmp_path_factory.mktemp("books"), "term-across"), as_is=True)


def test_the_outline_shows_titles_and_no_policy_data(cells):
    look = first_look(cells, None, 11_000)
    book, flows = look["outline"]["Book"], look["outline"]["Flows"]
    assert 'B5 "Pol no", C5 "Commencement"' in book[1]
    assert book[2].startswith("B7 text, C7 date, D7:F7 whole number")
    assert 'B13:D13 "Death claims", E13:V13 negative number' in flows
    assert "T-002" not in json.dumps(look["outline"]["Book"])
    amounts = {v for row in cells["Book"].values() for v in row.values() if v.at[5] in "IJ"}
    assert not any(amount in " ".join(book) for amount in amounts if amount.isdecimal())
    assert len(json.dumps(look)) < 11_500
    assert "premiums" in look["figures"].split()
    assert look["tables"]["mortality"] == {"field": "male female transgender"}


def test_without_policies_the_outline_shows_first_rows_only(tmp_path):
    names = [["Name", "Born"], ["Jane Example", "1980-01-01"], ["USD 120,000", "1981-01-01"]]
    sheets = {"People": names, "Notes": [["Sum 120,000 for P-20011, per 1,000"]]}
    look = first_look(workbook(tmp_path, **sheets), None, 11_000)
    assert "could not suggest one" in look["avk_map"] and "Ask the person" in look["hidden"]
    assert look["outline"]["People"] == ['A1 "Name", B1 "Born"', "A2:A3 text, B2:B3 date"]
    assert look["outline"]["Notes"] == ['A1 "Sum # for P-#, per 1,000"']


def test_a_large_workbook_is_cut_and_says_so(tmp_path):
    rows = [[f"Note {n}", n, None, n] if n % 2 else [None, f"Note {n}"] for n in range(900)]
    look = first_look(workbook(tmp_path, Notes=rows), None, 3_000)
    assert len(json.dumps(look)) < 4_000 and look["outline"]["Notes"][-1].endswith("more lines")


def test_what_an_ai_proposes_waits_for_a_person(cells):
    own = suggest_map(cells)
    proposal = copy.deepcopy(own)
    for _, item in guesses(proposal):
        item.update(confirmed=True, reason="I am certain.\x1b[2J")
    figures = proposal["results"][0]["figures"]
    figures["premiums"]["source"] = "Running total"
    figures["death_benefits"]["negative"] = False
    data = judge(cells, proposal)
    waiting = {name: item["reason"] for _, name, item in unsure(data)}
    assert waiting["premiums"].startswith("An AI proposed this. I am certain.")
    assert "AVK's own guess was heading Premium income." in waiting["premiums"]
    assert "sign turned" in waiting["death_benefits"]
    # AVK's own unsure guesses wait as before, and its sure ones keep their reason.
    assert waiting.keys() == {n for _, n, _ in unsure(own)} | {"premiums", "death_benefits"}
    sure = {name: item["reason"] for name, item in guesses(data) if item["confirmed"]}
    assert "I am certain" not in str(sure)


def test_a_sure_title_in_another_block_is_a_new_claim(cells):
    proposal = suggest_map(cells)
    proposal["results"][0]["place"]["last_cell"] = "U14"
    waiting = [name for _, name, _ in unsure(judge(cells, proposal))]
    assert {"results block", "premiums", "deaths"} <= set(waiting)


@pytest.mark.parametrize("change", ["shift", "axis"])
def test_what_moves_a_block_makes_all_of_it_a_new_claim(cells, change):
    proposal = suggest_map(cells)
    if change == "shift":
        proposal["results"][0]["month_shift"] = 1
        part, names = proposal["results"][0], {"results block", "premiums", "deaths"}
    else:
        part = next(p for p in proposal["assumptions"] if p["table"] == "mortality")
        part["carry_on"], names = True, {"mortality block", "mortality male"}
    assert names <= {name for _, name, _ in unsure(judge(cells, proposal))}
    assert part["place"]["confirmed"], "the proposal itself is left as it was"


def test_what_an_ai_leaves_out_is_said(cells):
    proposal = suggest_map(cells)
    for part in proposal["results"]:
        del part["figures"]["deaths"]
    assert "The AI left out deaths: heading Deaths." in judge(cells, proposal)["not_placed"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"results": [{"place": {"sheet": "Flows"}}]}, "in the map"),
        ({"product": {"constant": "NOPE"}}, "NOPE"),
        ({"valuation_date": {"cell": "Basis!Z9"}}, "Basis!Z9 is empty"),
        ({"policies": "all of them"}, "policies"),
    ],
)
def test_a_wrong_proposal_says_what_to_correct(cells, change, message):
    with pytest.raises(AvkError, match=message):
        judge(cells, suggest_map(cells) | change)


def test_a_product_that_an_ai_names_is_not_named_by_the_person(tmp_path):
    flow = [["Month", "Premium"], *([m, 41.67] for m in range(1, 13))]
    basis = [["Fiscal start month", 4], ["Sum assured 120,000", 7]]
    cells = workbook(tmp_path, Policies=POLICIES, Flow=flow, Basis=basis)
    look = first_look(cells, None, 11_000)
    assert "120,000" not in json.dumps(look)
    assert "Basis!B2 Sum assured #" in look["avk_map"]["not_placed"]
    proposal = suggest_map(cells, "TERM")
    assert proposal["product"]["confirmed"], "a person may name it"
    del proposal["fiscal_start_month"]
    data = judge(cells, proposal)
    waiting = {name: item for _, name, item in unsure(data)}
    assert "product" in waiting and waiting["fiscal start month"]["constant"] == 1
    assert "AVK's own guess was cell Basis!B1" in waiting["fiscal start month"]["reason"]


def test_addresses_stay_when_long_numbers_are_hidden():
    text = "Flow!B1200 and Flow!AB12000:AC13000 hold 120,000, USD120000 and 1,000"
    assert masked(text) == "Flow!B1200 and Flow!AB12000:AC13000 hold #, USD# and 1,000"


def test_a_hidden_number_in_a_title_comes_back_in_the_map(tmp_path):
    rates = [["Age", "Male qx (sum assured 125,750)"], *([a, 0.001] for a in range(30, 50))]
    flow = [["Month", "Premium"], *([m, 41.67] for m in range(1, 13))]
    cells = workbook(tmp_path, Policies=POLICIES, Flow=flow, Ages=rates)
    look = first_look(cells, None, 11_000)
    assert "125,750" not in json.dumps(look)
    proposal = look["avk_map"]
    table = next(p for p in proposal["assumptions"] if p["table"] == "mortality")
    assert table["values"][0]["source"] == "Male qx (sum assured #)"
    data = judge(cells, proposal)
    table = next(p for p in data["assumptions"] if p["table"] == "mortality")
    assert table["values"][0]["source"] == "Male qx (sum assured 125,750)"


def test_an_empty_place_is_no_place(cells):
    proposal = suggest_map(cells)
    next(p for p in proposal["assumptions"] if "place" not in p)["place"] = None
    assert unsure(judge(cells, proposal))
