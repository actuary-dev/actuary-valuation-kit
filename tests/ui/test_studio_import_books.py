"""A book of several tables through the import pages: one file for each table, one check."""

import json
from pathlib import Path

import polars as pl
import pytest
import xlsxwriter

from avk import api
from avk.onboarding.tables import book_tables, has_tables, table_contract
from avk.products.registry import ProductRegistry
from avk.products.unit_linked.factory import UnitLinkedFactory
from avk.ui.studio import importer
from avk.ui.studio.store import Store
from tests.ui.test_studio_import import BASE, client, ok

POLICIES, FUNDS = "policies_ul", "policy_funds_ul"
CHECK = {"valuation_date": "2025-12-31", "controls": []}


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    folder = tmp_path_factory.mktemp("linked")
    api.generate_demo(folder, "UNIT_LINKED", 12, 209)
    return folder


@pytest.fixture
def http(tmp_path):
    http = client(Store(tmp_path / "home"))
    http.store = Store(tmp_path / "home")
    return http


def settled(http, url: str, product: str, table: str, name: str) -> dict:
    """Answer like a careful person whose file already uses AVK's units, then confirm."""
    mapping = ok(http.get(url))["mapping"]
    assert mapping["table"] == table
    answers = []
    for f in table_contract(product, table).fields:
        changes = {"confirmed": True}
        if mapping["fields"][f.name]["source"] is None:
            changes["absent"] = True
        else:
            changes |= {"unit": f.units[0].value} if f.units else {}
            changes |= {"scale": "1"} if f.kind == "amount" else {}
            changes |= {"date_formats": ["%Y-%m-%d"]} if f.kind == "date" else {}
            changes |= {"number_format": "plain"} if f.kind in ("amount", "quantity") else {}
        answers.append({"field": f.name, "changes": changes})
    answers.append({"field": "unused", "changes": {"confirmed": True}})
    assert ok(http.post(url + "/answers", json={"answers": answers}))["questions"] == []
    return ok(http.post(url + "/confirm", json={"by": "Reviewer", "name": name}))


def read(http, path: Path, product: str, **more) -> str:
    session = ok(http.post(BASE + "/sessions/from-path", json={"path": str(path)}))
    url = BASE + "/sessions/" + session["id"]
    ok(http.post(url + "/propose", json={"product": product, **more}))
    return url


def test_the_products_say_which_further_tables_they_need(http):
    listed = {p["product"]: p for p in ok(http.get(BASE + "/products"))["products"]}
    assert listed["TERM"]["parts"] == []
    [funds] = listed["UNIT_LINKED"]["parts"]
    assert (funds["table"], funds["label"], funds["required"]) == (FUNDS, "Fund holdings", True)
    assert {"Fund Code", "Units"} <= {f["name"] for f in funds["fields"]}
    [capital] = listed["PARTICIPATING"]["parts"]
    assert capital["label"] == "Capital by policy" and not capital["required"]


def test_a_unit_linked_book_is_imported_from_two_files(http, demo, tmp_path):
    product = "UNIT_LINKED"
    url = read(http, demo / "policies.csv", product)
    settled(http, url, product, POLICIES, "Linked book")
    early = http.post(url + "/preview", json=CHECK)
    assert early.status_code == 422
    assert "Fund holdings still needs a file of its own." in early.text

    wrong = pl.read_csv(demo / "policy_funds.csv", infer_schema=False)
    first = wrong["Policy Number"][0]
    broken = tmp_path / "funds.csv"
    wrong.with_columns(
        pl.when(pl.int_range(pl.len()) == 0).then(pl.lit("many")).otherwise("Units").alias("Units")
    ).write_csv(broken)
    book = url.rsplit("/", 1)[1]
    part = read(http, broken, product, table=FUNDS, book=book)
    waiting = http.post(url + "/preview", json=CHECK)
    assert "Fund holdings still needs its columns confirmed." in waiting.text
    settled(http, part, product, FUNDS, "Linked book holdings")
    preview = ok(http.post(url + "/preview", json=CHECK))["preview"]
    assert (preview["rows"]["rejected"], preview["parts"][FUNDS]["rows"]["rejected"]) == (1, 1)
    reasons = http.get(url + "/rejected").text
    assert f"rejected row in {FUNDS}" in reasons and first not in reasons
    assert "Units" in http.get(url + "/rejected", params={"table": FUNDS}).text

    # A better file takes the place of the first one, and the check has to be made again.
    better = read(http, demo / "policy_funds.csv", product, table=FUNDS, book=book)
    assert http.get(part).status_code == 404
    assert ok(http.get(url))["preview"] is None
    assert ok(http.get(better))["reused"]  # its columns are those of the file before it
    ok(http.post(better + "/confirm", json={"by": "Reviewer", "name": "Linked book holdings"}))
    totals = [
        {"name": "rows", "expected": 12},
        {"name": "rows", "expected": 27, "table": FUNDS},
    ]
    check = {**CHECK, "controls": totals}
    checked = ok(http.post(url + "/preview", json=check))
    assert checked["parts"][FUNDS]["confirmed"]
    held = checked["preview"]["parts"][FUNDS]
    assert held["rows"]["written"] == 27 and held["controls"][0]["ties"]
    assert not [i for i in checked["preview"]["validation"] if i["severity"] == "error"]
    # A change of the holdings calls for the check again.
    ok(http.post(better + "/confirm", json={"by": "Second", "name": "Linked book holdings"}))
    assert http.post(url + "/write", json=check).status_code == 422
    ok(http.post(url + "/preview", json=check))
    written = ok(http.post(url + "/write", json=check))["written"]
    assert Path(written["policy_file"]).name == f"{POLICIES}.parquet"
    basis = http.store.add_workspace("Basis", demo)
    use = {"workspace": basis.id, "run_file": "valuation.json", "allow_demo_basis": True}
    linked = ok(http.post(url + "/use", json=use))
    run_file = http.store.workspace(linked["workspace"]).path() / linked["run_file"]
    replaced = json.loads(run_file.read_text(encoding="utf-8"))["Inputs"]["Replace"]
    assert {POLICIES, FUNDS} <= replaced.keys()
    assert all(Path(replaced[name]["Path"]).is_file() for name in (POLICIES, FUNDS))
    assert http.delete(url).is_success
    assert http.get(better).status_code == 404


def test_an_optional_table_can_be_left_out_and_taken_away(http, tmp_path):
    product, folder = "PARTICIPATING", tmp_path / "par"
    api.generate_demo(folder, product, 3, 209)
    capital = folder / "capital.csv"
    numbers = pl.read_csv(folder / "policies.csv")["Policy Number"]
    pl.DataFrame(
        {"Policy_Number": numbers, "Nonfinancial_Capital": 1.0, "Nonhedgeable_Capital": 2.0}
    ).write_csv(capital)
    url = read(http, folder / "policies.csv", product)
    settled(http, url, product, "policies_par", "With profits")
    assert ok(http.post(url + "/preview", json=CHECK))["preview"]["parts"] == {}
    book = url.rsplit("/", 1)[1]
    part = read(http, capital, product, table="par_policy_capital", book=book)
    settled(http, part, product, "par_policy_capital", "Capital")
    assert "par_policy_capital" in ok(http.post(url + "/preview", json=CHECK))["preview"]["parts"]
    assert http.delete(part).is_success
    left = ok(http.get(url))
    assert left["preview"] is None and not left.get("parts")


def test_a_workbook_with_two_sheets_and_an_unclear_separator_offer_the_choice(http, tmp_path):
    """The page can offer a choice only where it understands the reader's own message."""
    book, text = tmp_path / "book.xlsx", tmp_path / "text.csv"
    with xlsxwriter.Workbook(book) as workbook:
        for name in ("Policies", "Funds"):
            sheet = workbook.add_worksheet(name)
            sheet.write_row(0, 0, ["Policy Number", "Units"])
            sheet.write_row(1, 0, ["A1", 5])
    text.write_text("a;b,c;d\n1;2,3;4\n5;6,7;8\n", encoding="utf-8")
    for path, field, choices in (
        (book, "sheet", ["Policies", "Funds"]),
        (text, "delimiter", [",", ";", "\t", "|"]),
    ):
        session = ok(http.post(BASE + "/sessions/from-path", json={"path": str(path)}))
        url = f"{BASE}/sessions/{session['id']}/propose"
        answer = http.post(url, json={"product": "TERM"})
        assert answer.status_code == 422
        assert (answer.json()["detail"]["field"], answer.json()["detail"]["choices"]) == (
            field,
            choices,
        )
        chosen = {"product": "TERM", "options": {field: choices[1]}}
        assert ok(http.post(url, json=chosen))["source"]["rows"] >= 1


def test_one_workbook_can_hold_both_tables_and_a_foreign_table_is_refused(http, demo):
    url = read(http, demo / "policies.csv", "UNIT_LINKED")
    same = ok(http.post(url + "/again"))
    assert same["name"] == "policies.csv" and str(demo) not in json.dumps(same)
    term = {"product": "TERM", "table": "policies_term", "book": url.rsplit("/", 1)[1]}
    part = BASE + "/sessions/" + same["id"]
    assert http.post(part + "/propose", json=term).status_code == 422


def test_a_product_made_from_a_linked_one_takes_the_same_tables(monkeypatch):
    class Added(UnitLinkedFactory):
        code = "ADDED_LINKED"

    def registry(*, extensions=True):
        found = built_in(extensions=extensions)
        found.register(Added())
        return found

    built_in = ProductRegistry.default
    monkeypatch.setattr(ProductRegistry, "default", registry)
    assert has_tables("ADDED_LINKED") and list(book_tables("ADDED_LINKED")) == [POLICIES, FUNDS]
    assert importer._main_table("ADDED_LINKED") == POLICIES
    assert table_contract("ADDED_LINKED", FUNDS).product == "ADDED_LINKED"
