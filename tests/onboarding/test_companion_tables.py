"""Books of several tables: every table is mapped, reconciled, linked and written together."""

import hashlib
import json
import re
import shlex
import shutil
import tempfile
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from avk.api import run
from avk.cli import main
from avk.demo.generate import generate
from avk.onboarding.book import BookTable, preview_book, write_book
from avk.onboarding.contracts import _registry, policy_contract
from avk.onboarding.importing import use_import, verify_import, write_import
from avk.onboarding.mapping import Mapping, answer, confirm, mapping_digest
from avk.onboarding.proposal import open_questions, propose
from avk.onboarding.reading import read_source
from avk.onboarding.tables import book_products, book_tables, table_contract
from avk.onboarding.totals import Control
from avk.products.participating import bindings as par
from avk.products.unit_linked import validation as linked
from avk.runtime.errors import InputError

DATE = date(2025, 12, 31)
POLICIES, FUNDS = "policies_ul", "policy_funds_ul"
FIRST = "UL0000001"


def settled(path: Path, product: str, table: str, lapsed: str = "") -> Mapping:
    """What a careful person answers for an extract that already uses AVK's units."""
    source = read_source(path)
    mapping, _ = propose(source, product, table, table)
    for f in table_contract(product, table).fields:
        changes = {"confirmed": True}
        if mapping.fields[f.name].source is None:
            changes["absent"] = True
        else:
            changes |= {"unit": f.units[0].value} if f.units else {}
            changes |= {"scale": "1"} if f.kind == "amount" else {}
            changes |= {"date_formats": ("%Y-%m-%d",)} if f.kind == "date" else {}
            changes |= {"number_format": "plain"} if f.kind in ("amount", "quantity") else {}
        if lapsed and f.name == "Policy Status":
            changes["exclude"] = {lapsed: "Lapsed before the valuation date"}
        mapping = answer(mapping, f.name, **changes)
    return confirm(mapping, "Reviewer", open_questions(source, mapping))


@pytest.fixture(autouse=True)
def keep_temporary_files_here(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    folder = tmp_path_factory.mktemp("linked")
    generate(folder, "UNIT_LINKED", 12, 209)
    return folder


@pytest.fixture
def book(demo, tmp_path):
    """Write changed extracts and give the book that lists them."""

    def make(
        policies=lambda f: f, funds=lambda f: f, controls=(), lapsed=""
    ) -> dict[str, BookTable]:
        tables = {}
        for name, file, change in (
            (POLICIES, "policies.csv", policies),
            (FUNDS, "policy_funds.csv", funds),
        ):
            path = tmp_path / file
            change(pl.read_csv(demo / file, infer_schema=False)).write_csv(path)
            stated = tuple(controls) if name == FUNDS else ()
            tables[name] = BookTable(path, settled(path, "UNIT_LINKED", name, lapsed), stated)
        return tables

    return make


def mine(name: str = FIRST) -> pl.Expr:
    return pl.col("Policy Number") == name


def put(column: str, value: str | None, where: pl.Expr | None = None):
    where = mine() if where is None else where
    return lambda f: f.with_columns(
        pl.when(where).then(pl.lit(value, pl.String)).otherwise(pl.col(column)).alias(column)
    )


@pytest.mark.parametrize("product", book_products())
def test_each_table_has_a_contract_for_every_column_the_product_reads(product):
    factory = _registry().for_code(product)
    tables = book_tables(product)
    assert set(tables) == {
        factory.policy_table,
        *factory.companion_tables,
        *factory.optional_companion_tables,
    }
    assert {n for n, needed in tables.items() if needed} == {
        factory.policy_table,
        *factory.companion_tables,
    }
    top_ups = [name for _, name, _ in linked.TOPUP_POLICY_FIELDS]
    expected = {
        POLICIES: (linked.POLICY_COLUMNS, [*top_ups, linked.STRATEGY_COLUMN]),
        FUNDS: (linked.HOLDING_COLUMNS, [linked.TOPUP_UNITS]),
        par.POLICY_TABLE: (par.POLICY_COLUMNS, []),
        par.POLICY_CAPITAL_TABLE: (("Policy_Number", *par.POLICY_CAPITAL_FIELDS), []),
    }
    for name in tables:
        columns, optional = expected[name]
        fields = table_contract(product, name).fields
        assert [f.name for f in fields] == [*columns, *optional]
        assert all(f.meaning for f in fields)
        assert {f.name for f in fields if not f.required} - {"Revival Date"} == set(optional)
        # Nothing is left out in silence: an optional column is asked for and explained.
        assert all(f.required or (f.ask and f.note) for f in fields)


def same_results(original: Path, imported: Path, imported_ran: bool = False) -> None:
    outputs = [Path(json.loads(p.read_text())["Output_path"]) for p in (original, imported)]
    for path in [original] if imported_ran else (original, imported):
        run(path)
    files = [{p.relative_to(o) for p in o.rglob("*.csv")} for o in outputs]
    assert files[0] == files[1] and files[0]
    for name in files[0]:
        if name.name.startswith("run_log"):
            continue
        left, right = (pl.read_csv(o / name, infer_schema=False) for o in outputs)
        assert left.equals(right), name


def test_an_imported_unit_linked_book_gives_the_same_results(demo, book, tmp_path):
    tables = book()
    result = write_book(tables, tmp_path / "imported", DATE)
    assert set(result.files) == {POLICIES, FUNDS}
    funds = result.preview.tables[FUNDS]
    assert (funds.rows.source, funds.rows.written) == (27, 27)
    units = next(t for t in funds.totals if t.field == "Units")
    assert (units.unit, units.written_unit, units.ties) == ("units", "units", True)
    assert any("Fund Code" in t and "ul_funds" in t for t in result.preview.to_check)
    assert verify_import(tmp_path / "imported").ok
    target = tmp_path / "run.json"
    with pytest.raises(InputError, match="demonstration basis"):
        use_import(tmp_path / "imported", demo / "valuation.json", target)
    use_import(tmp_path / "imported", demo / "valuation.json", target, allow_demo_basis=True)
    same_results(demo / "valuation.json", target)


def test_an_imported_participating_book_gives_the_same_results(tmp_path):
    """The capital of each policy is invented. The run reads it because of the parameter."""
    product, folder = "PARTICIPATING", tmp_path / "demo"
    folder.mkdir()
    generate(folder, product, 12, 209)
    numbers = pl.read_csv(folder / "policies.csv")["Policy Number"]
    capital = folder / "capital.csv"
    pl.DataFrame(
        {
            "Policy_Number": numbers,
            "Nonfinancial_Capital": [100.0 + i for i in range(len(numbers))],
            "Nonhedgeable_Capital": [50.0 + i for i in range(len(numbers))],
        }
    ).write_csv(capital)
    parameters = folder / "basis" / "product_parameters.csv"
    row = (pl.col("product") == product) & (pl.col("parameter") == "stress_capital_source")
    table = pl.read_csv(parameters)
    assert table.filter(row).height == 1
    table.with_columns(
        pl.when(row).then(pl.lit(1.0)).otherwise(pl.col("value")).alias("value")
    ).write_csv(parameters)
    base = folder / "valuation.json"
    cfg = json.loads(base.read_text())
    cfg["Inputs"]["Replace"][par.POLICY_CAPITAL_TABLE] = {"Path": str(capital)}
    base.write_text(json.dumps(cfg))
    tables = {
        name: BookTable(path, settled(path, product, name))
        for name, path in (
            (par.POLICY_TABLE, folder / "policies.csv"),
            (par.POLICY_CAPITAL_TABLE, capital),
        )
    }
    write_book(tables, tmp_path / "imported", DATE)
    target = tmp_path / "run.json"
    use_import(tmp_path / "imported", base, target, allow_demo_basis=True)
    same_results(base, target)


def test_an_optional_column_that_is_missing_is_a_question(demo):
    source = read_source(demo / "policy_funds.csv")
    _, questions = propose(source, "UNIT_LINKED", "", FUNDS)
    [question] = [q for q in questions if q.field == "Top-Up Units"]
    assert "does the extract have none" in question.prompt
    assert "valued with none" in question.reason


def test_codes_keep_their_leading_zeros(book):
    preview = preview_book(book(funds=put("Fund Code", " 007 ")), DATE)
    example = preview.tables[FUNDS].examples[0]
    assert example.avk["Fund Code"] == "007"
    assert any("trimmed outer whitespace" in f.message for f in preview.tables[FUNDS].findings)


def messages(tables: dict[str, BookTable]) -> str:
    return " ".join(i.message for i in preview_book(tables, DATE).validation)


def test_a_row_of_an_unknown_policy_is_an_orphan(book, tmp_path):
    stray = pl.lit("UL9999999").alias("Policy Number")
    tables = book(funds=lambda f: pl.concat([f, f.filter(mine()).with_columns(stray)]))
    assert "absent from policies_ul" in messages(tables)
    with pytest.raises(InputError, match="absent from policies_ul"):
        write_book(tables, tmp_path / "imported", DATE)
    assert not (tmp_path / "imported").exists()


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda f: f.filter(~mine()), "hold no fund"),
        (lambda f: pl.concat([f, f.filter(mine())]), "must be unique"),
        (put("Premium Allocation", "0.4"), "sum to 1"),
        (put("Valuation Date", "2025-11-30"), "must equal the policy's"),
    ],
)
def test_the_product_checks_the_rows_against_the_policies(book, change, message):
    assert message in messages(book(funds=change))


def test_a_book_has_one_currency(demo, book):
    with pytest.raises(InputError, match="open mapping question"):
        book(policies=put("Currency", "USD"))


def test_rows_leave_with_their_excluded_policy(book, tmp_path):
    tables = book(put("Policy Status", "9"), put("Units", "unknown"), lapsed="9")
    preview = write_book(tables, tmp_path / "imported", DATE).preview
    funds = preview.tables[FUNDS]
    assert (funds.rows.excluded, funds.rows.rejected, funds.rows.written) == (1, 0, 26)
    assert [e.reason for e in funds.exclusions] == ["The policy is excluded."]
    assert verify_import(tmp_path / "imported").ok


def test_a_policy_with_a_rejected_row_is_rejected_with_all_its_rows(book, tmp_path):
    second = mine("UL0000002")
    tables = book(funds=put("Units", "unknown", second & (pl.col("Fund Code") == "DT_CORP_BOND")))
    preview = preview_book(tables, DATE)
    assert [r.rule for r in preview.tables[POLICIES].rejections] == [f"rejected row in {FUNDS}"]
    funds = preview.tables[FUNDS].rows
    assert (funds.rejected, funds.excluded, funds.written) == (1, 1, 25)
    with pytest.raises(InputError, match="row.s. rejected"):
        write_book(tables, tmp_path / "imported", DATE)
    write_book(tables, tmp_path / "imported", DATE, "The insurer corrects this policy next month.")
    assert verify_import(tmp_path / "imported").ok


def test_rejected_holding_only_removes_its_exact_policy(book, tmp_path):
    spaced = f" {FIRST}"

    def with_spaced_policy(frame):
        other = frame.filter(mine()).with_columns(pl.lit(spaced).alias("Policy Number"))
        return pl.concat([frame, other])

    def with_rejected_holding(frame):
        return put("Units", "unknown", mine(FIRST))(with_spaced_policy(frame))

    tables = book(policies=with_spaced_policy, funds=with_rejected_holding)
    out = tmp_path / "imported"
    result = write_book(tables, out, DATE, "The insurer will correct the rejected holding.")
    assert result.preview.tables[POLICIES].rows.rejected == 1
    assert pl.read_parquet(result.files[POLICIES]).filter(mine(spaced)).height == 1
    assert pl.read_parquet(result.files[FUNDS]).filter(mine(spaced)).height == 1
    assert not pl.read_parquet(result.files[POLICIES]).filter(mine()).height
    assert verify_import(out, book_file(tables, tmp_path)).ok


def test_companion_keeps_the_policy_spelling_when_only_policies_collide(book, tmp_path):
    spaced = f" {FIRST}"

    def with_rejected_policy(frame):
        other = put("Policy Start Date", "unknown")(frame.filter(mine()))
        return pl.concat([put("Policy Number", spaced)(frame), other])

    tables = book(policies=with_rejected_policy, funds=put("Policy Number", spaced))
    result = write_book(tables, tmp_path / "imported", DATE, "One start date is unknown.")
    assert pl.read_parquet(result.files[POLICIES]).filter(mine(spaced)).height == 1
    assert pl.read_parquet(result.files[FUNDS]).filter(mine(spaced)).height == 1


def test_a_spelling_difference_between_tables_still_trims_safely(book, tmp_path):
    tables = book(funds=put("Policy Number", f" {FIRST}"))
    result = write_book(tables, tmp_path / "imported", DATE)
    assert pl.read_parquet(result.files[FUNDS]).filter(mine()).height == 1


def test_a_book_needs_its_required_tables_and_their_own_mappings(book, tmp_path):
    tables = book()
    with pytest.raises(InputError, match=f"needs the table {FUNDS}"):
        preview_book({POLICIES: tables[POLICIES]}, DATE)
    with pytest.raises(InputError, match="was written for"):
        preview_book({POLICIES: tables[FUNDS], FUNDS: tables[FUNDS]}, DATE)


def test_a_control_total_that_does_not_tie_stops_the_whole_book(book, tmp_path):
    tables = book(controls=[Control("rows", 27), Control("Units", 1.0)])
    with pytest.raises(InputError, match=f"{FUNDS}: The control for Units does not tie"):
        write_book(tables, tmp_path / "imported", DATE)
    assert not (tmp_path / "imported").exists()
    assert not list(tmp_path.glob(".avk-import-*"))


@pytest.mark.parametrize(
    "table, column, message",
    [("funds", "Fund Code", "Fund Code|fund"), ("policies", "Product Variant", "Product Variant")],
)
def test_a_code_the_basis_does_not_hold_is_refused(demo, book, tmp_path, table, column, message):
    write_book(book(**{table: put(column, "NO_SUCH_CODE")}), tmp_path / "imported", DATE)
    target = tmp_path / "run.json"
    with pytest.raises(InputError, match=f"(?s)does not accept the imported book.*({message})"):
        use_import(tmp_path / "imported", demo / "valuation.json", target, allow_demo_basis=True)
    assert not target.exists()


def book_file(tables: dict[str, BookTable], folder: Path) -> Path:
    for name, table in tables.items():
        (folder / f"{name}.map.json").write_text(table.mapping.model_dump_json())
    path = folder / "book.json"
    path.write_text(
        json.dumps(
            {
                "schema": "avk.import-book/1",
                "product": "UNIT_LINKED",
                "tables": {
                    n: {"source": t.path.name, "mapping": f"{n}.map.json"}
                    for n, t in tables.items()
                },
            }
        )
    )
    return path


def test_verification_finds_a_changed_extract_file_or_record(book, tmp_path):
    tables = book()
    folder = tmp_path / "imported"
    write_book(tables, folder, DATE)
    listed = book_file(tables, tmp_path)
    assert verify_import(folder, listed).ok
    source = tables[FUNDS].path
    source.write_text(source.read_text().replace("3610.1981", "3611.1981"))
    assert "fingerprint" in " ".join(verify_import(folder, listed).problems)
    for damaged in (f"{FUNDS}/{FUNDS}.parquet", f"{FUNDS}/import.json"):
        copy = tmp_path / "copy"
        shutil.copytree(folder, copy)
        with (copy / damaged).open("ab") as stream:
            stream.write(b" ")
        assert not verify_import(copy).ok
        shutil.rmtree(copy)


def test_a_mapping_saved_before_books_existed_keeps_its_digest():
    """The digest was computed by the version that knew no `table`."""
    fields = {f.name: {"source": f.name} for f in policy_contract("TERM").fields}
    data = {"schema": "avk.import-mapping/1", "name": "t", "product": "TERM", "fields": fields}
    digest = "c052ff10de92032c92d3d526b9e4a5243fff0d5f1601a1967f1a7efa5dbcd7da"
    assert mapping_digest(Mapping.model_validate(data)) == digest


def test_an_import_written_before_books_existed_still_verifies(tmp_path):
    """Its record and mapping have no `table` entry."""
    generate(tmp_path, "TERM", 5, 209)
    path = tmp_path / "policies.csv"
    source = read_source(path)
    mapping, _ = propose(source, "TERM")
    for f in policy_contract("TERM").fields:
        changes = {"unit": f.units[0].value} if f.units else {}
        changes |= {"scale": "1"} if f.kind == "amount" else {}
        changes |= {"date_formats": ("%Y-%m-%d",)} if f.kind == "date" else {}
        if mapping.fields[f.name].source is None:
            changes |= {"constant": "INR"} if f.name == "Currency" else {"absent": True}
        mapping = answer(mapping, f.name, confirmed=True, **changes)
    mapping = confirm(mapping, "Reviewer", open_questions(source, mapping))
    folder = tmp_path / "imported"
    write_import(path, mapping, folder, DATE)
    record = json.loads((folder / "import.json").read_text())
    assert "table" not in record
    saved = json.loads((folder / "mapping.json").read_text())
    assert saved.pop("table") is None
    (folder / "mapping.json").write_text(json.dumps(saved))
    [entry] = [f for f in record["files"] if f["file"] == "mapping.json"]
    content = (folder / "mapping.json").read_bytes()
    entry.update(sha256=hashlib.sha256(content).hexdigest(), size=len(content))
    (folder / "import.json").write_text(json.dumps(record))
    assert verify_import(folder, path).ok


def test_a_mapping_for_one_table_is_not_written_as_a_whole_book(book, tmp_path):
    table = book()[FUNDS]
    with pytest.raises(InputError, match="Write all its tables together"):
        write_import(table.path, table.mapping, tmp_path / "imported", DATE)


def test_the_guide_for_books_works_as_written(tmp_path, monkeypatch):
    """Every command of both walkthroughs, and the same results as the original books."""
    guide = Path("docs/inputs/importing-policies.md").read_text(encoding="utf-8")
    guide = guide.split("## Import a unit-linked or participating book")[1]
    blocks = re.findall(r"```(sh|json)\n(.*?)```", guide, flags=re.S)
    names = iter(("linked-book.json", "par-book.json"))
    monkeypatch.chdir(tmp_path)
    for language, block in blocks:
        if language == "json":
            Path(next(names)).write_text(block, encoding="utf-8")
            continue
        for line in block.splitlines():
            assert main(shlex.split(line)[1:]) == 0, line
    for name in ("linked", "par"):
        same_results(tmp_path / name / "valuation.json", tmp_path / f"{name}-run.json", True)


def test_all_takes_one_answer_at_a_time(demo, tmp_path):
    draft = str(tmp_path / "draft.json")
    source = str(demo / "policy_funds.csv")
    propose_it = ["import", "propose", source, "--product", "UNIT_LINKED", "--table", FUNDS]
    assert main([*propose_it, "--out", draft]) == 0
    assert main(["import", "set", draft, "all", "--scale", "1", "--unit", "percent"]) != 0
    assert main(["import", "set", draft, "Premium Allocation", "--unit", "percent"]) == 0
    assert main(["import", "set", draft, "all", "--unit", "fraction"]) == 0
    kept = json.loads(Path(draft).read_text())["fields"]["Premium Allocation"]["unit"]
    assert kept == "percent"
    assert main(["import", "preview", source, "--date", "2025-12-31"]) != 0
