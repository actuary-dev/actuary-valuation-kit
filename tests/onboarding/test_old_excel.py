"""Reconcile three independent Excel calculations through the public command."""

import re
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
import xlsxwriter

from avk.cli import main
from avk.extend.create import new_package
from avk.extend.packages import on_trial, read_package
from avk.onboarding.old_excel import _cause
from avk.onboarding.xlsx import model_cells
from avk.replication.evaluate import Workbook
from avk.runtime.errors import InputError
from scripts.old_excel_models import generate


def compare(path, *args, status=0):
    page = path.with_suffix(".html")
    before = path.read_bytes()
    result = main(["compare-excel", str(path), "--output", str(page), *args])
    assert before == path.read_bytes()
    text = page.read_text(encoding="utf-8")
    assert result == status, text[:900]
    return text


@pytest.mark.parametrize(
    ("code", "column", "cause", "matches", "changes", "source", "target"),
    [
        ("TERM", "death_benefits", "Round the amount to cents", 12, 4, "F2", "F2"),
        (
            "NONPAR_SAVINGS",
            "renewal_expenses",
            "Charge renewal expenses on closing lives",
            144,
            24,
            "H2",
            "H2",
        ),
        ("DEFERRED_ANNUITY", "payments", "Pay the annuity in advance", 26, 4, "K2", "G3"),
    ],
)
def test_only_the_planted_change(tmp_path, code, column, cause, matches, changes, source, target):
    path = generate(tmp_path, code)
    # The formula still works when the contract changes.
    excel = Workbook.load(path)
    before = excel.get("Results", target)
    excel.set("Policies", source, 40000.0)
    assert excel.get("Results", target) != before
    text = compare(path)
    assert "Cells AVK could not map</h2><p>None" in text
    assert "saved values" in text
    rows = [row.split("<td>") for row in re.findall(r"<tr><td>(.*?)</tr>", text)]
    assert {row[0] for row in rows} == {"A01", "A02"}
    assert len(rows) == matches + changes
    assert sum(row[-1] == "Match" for row in rows) == matches
    assert {(row[2], row[-1]) for row in rows if row[-1] != "Match"} == {(column, cause)}
    for row in rows:
        assert float(row[5]) == pytest.approx(float(row[3]) - float(row[4]), abs=1e-10)
        assert re.fullmatch("[C-I][0-9]+", row[6])


def test_extension_and_missing_product(tmp_path):
    path = generate(tmp_path, "TERM")
    package = new_package(tmp_path, "sample-term", "TERM", name="Sample term", policies=2)
    args = ("--product", "SAMPLE_TERM")
    with on_trial(read_package(package)):
        page = compare(path, *args)
        assert "SAMPLE_TERM" in page
        assert page.count("Round the amount to cents") == 4
    page = compare(path, *args, status=1)
    assert "build_product" in page and "Unknown product" in page


def test_unmapped_cells_and_unexplained_difference(tmp_path):
    source = generate(tmp_path, "TERM")
    path = tmp_path / "changed.xlsx"
    with ZipFile(source) as old, ZipFile(path, "w", ZIP_DEFLATED) as new:
        for name in old.namelist():
            data = old.read(name)
            if name.startswith("xl/worksheets/") and b"Policies!F2" in data:
                data = data.replace(b"<v>6.29</v>", b"<v>7.123</v>", 1)
                data = data.replace(b"</row>", b'<c r="Z1"><v>7</v></c></row>', 1)
            new.writestr(name, data)
    page = compare(path)
    assert "Results!Z1" in page
    assert page.count("Unexplained") == 1
    assert page.count("Round the amount to cents") == 3


def test_change_the_workbook_rate_without_changing_the_saved_results(tmp_path):
    source = generate(tmp_path, "TERM")
    path = tmp_path / "different.xlsx"
    with ZipFile(source) as old, ZipFile(path, "w", ZIP_DEFLATED) as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "xl/worksheets/sheet2.xml":
                data, count = re.subn(rb'(<c r="C122"[^>]*><v>)[^<]+', rb"\g<1>0.12", data)
                assert count == 1
            new.writestr(name, data)
    text = compare(path)
    assert "12 unexplained" in text
    assert "Round the amount" not in text


def test_two_matching_changes_leave_the_cause_open():
    point = ("A01", 3, "payments")
    assert _cause(point, 1.23, {point: 1.231}, {point: 1.23}, {"A01": "Advance"}) == "Unexplained"


@pytest.mark.parametrize(
    ("part", "data", "reason"),
    [
        ("xl/vbaProject.bin", b"", "macros"),
        (
            "other.xml",
            b'<Override ContentType="application/vnd.ms-excel.sheet.macroEnabled.main+xml"/>',
            "macros",
        ),
        ("other.xml", b"<definedName>EXEC(1)</definedName>", "macros"),
        ("xl/externalLinks/externalLink1.xml", b"<x/>", "external links"),
        (
            "xl/worksheets/_rels/sheet1.xml.rels",
            b'<Relationship TargetMode="External"/>',
            "external links",
        ),
        ("other.xml", b"<f>'[other.xlsx]Sheet1'!A1</f>", "external links"),
        ("large.xml", b"", "too large"),
        ("other.xml", b"<!DOCTYPE x><x/>", "DOCTYPE"),
    ],
)
def test_reject_even_in_unused_parts(tmp_path, part, data, reason, capsys):
    path = tmp_path / "model.xlsx"
    if part == "large.xml":
        data = b" " * (12 * 1024**2)
    with xlsxwriter.Workbook(path) as book:
        book.add_worksheet()
    with ZipFile(path, "a", ZIP_DEFLATED) as archive:
        archive.writestr(part, data)
    page = tmp_path / "page.html"
    assert main(["compare-excel", str(path), "--output", str(page)]) == 1
    assert reason in capsys.readouterr().err
    assert not page.exists()


def test_formula_waiting_for_calculation(tmp_path):
    path = tmp_path / "model.xlsx"
    with xlsxwriter.Workbook(path) as book:
        book.add_worksheet("Results").write_formula("C2", "=1+1")
    with pytest.raises(InputError, match="Results!C2.*recalculate"):
        model_cells(path)
