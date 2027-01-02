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
    changed = [row for row in rows if row[-1] != "Numerical match with AVK"]
    assert len(changed) == changes
    assert {row[2] for row in changed} == {column}
    for row in changed:
        assert row[-1].startswith("Numerical match")
        assert any(
            trial.startswith(cause + " = ") and trial.endswith("(matches)")
            for trial in row[-2].split("<br>")
        )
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
        assert page.count("Numerical match with Round the amount to cents") == 4
    page = compare(path, *args, status=1)
    assert "build_product" in page and "Unknown product" in page


def test_unmapped_cells_and_unexplained_difference(tmp_path):
    def edit(name, data):
        if name.startswith("xl/worksheets/") and b"Policies!F2" in data:
            data = data.replace(b"<v>6.29</v>", b"<v>7.123</v>", 1)
            data = data.replace(b"</row>", b'<c r="Z1"><v>7</v></c></row>', 1)
        return data

    page = compare(edit_model(tmp_path, edit))
    assert "Results!Z1" in page
    assert page.count("Unexplained") == 1
    assert page.count("Numerical match with Round the amount to cents") == 3


def test_change_the_workbook_rate_without_changing_the_saved_results(tmp_path):
    def edit(name, data):
        if name == "xl/worksheets/sheet2.xml":
            data, count = re.subn(rb'(<c r="C122"[^>]*><v>)[^<]+', rb"\g<1>0.12", data)
            assert count == 1
        return data

    text = compare(edit_model(tmp_path, edit))
    assert "12 unexplained" in text
    assert "Numerical match with Round the amount" not in text


def test_two_matching_changes_leave_the_cause_open():
    point = ("A01", 3, "payments")
    finding, trials, _ = _cause(point, 1.23, {point: 1.231}, {point: 1.23}, {"A01": "Advance"})
    assert finding == "Numerical match with several trials"
    assert trials.count("(matches)") == 3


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
            "xl/_rels/extra.rels",
            b'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
            b'officeDocument/2006/relationships/connections" Target="connections2.xml"/>',
            "data connections",
        ),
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


def test_report_links(tmp_path):
    path = generate(tmp_path, "TERM")
    page = path.with_suffix(".html")
    page.hardlink_to(path)
    before = path.read_bytes()
    assert main(["compare-excel", str(path), "--output", str(page)]) == 1
    assert path.read_bytes() == before
    page.unlink()
    other = tmp_path / "previous.html"
    other.write_bytes(b"previous")
    page.hardlink_to(other)
    compare(path)
    assert other.read_bytes() == b"previous"


@pytest.mark.parametrize("amount", [10.0, 10.0004])
def test_closing_and_rounding_can_hide_each_other(amount):
    point = ("A01", 1, "renewal_expenses")
    values = {point: amount, ("A01", 1, "lives_begin"): 1, ("A01", 1, "lives_end"): 0.9999}
    finding, trials, _ = _cause(point, 10, values, {}, {})
    assert "Numerical match" in finding
    assert "closing lives then Round the amount to cents = 10" in trials


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        (b'name="Policies"', b'name="results"', "sheet name"),
        (b'Id="rId2"', b'Id="rId1"', "relationship"),
        (b"<calcPr ", b'<calcPr calcCompleted="0" ', "recalculate"),
    ],
)
def test_ambiguous_or_incomplete(tmp_path, old, new, reason):
    path = edit_model(
        tmp_path, lambda name, data: data.replace(old, new) if "workbook.xml" in name else data
    )
    with pytest.raises(InputError, match=reason):
        model_cells(path)


def edit_model(tmp_path, edit):
    source = generate(tmp_path, "TERM")
    path = tmp_path / "edited.xlsx"
    with ZipFile(source) as old, ZipFile(path, "w", ZIP_DEFLATED) as new:
        for name in old.namelist():
            new.writestr(name, edit(name, old.read(name)))
    return path


@pytest.mark.parametrize("change", ["coverage", "duplicate", "text", "percent"])
def test_result_contract(tmp_path, change):
    def edit(name, data):
        if name == "xl/worksheets/sheet1.xml":
            return data.replace(b'<c r="B5"><v>1</v>', b'<c r="B5"><v>12</v>')
        if name == "xl/styles.xml":
            return data.replace(b'numFmtId="0" fontId="1"', b'numFmtId="10" fontId="1"')
        if b"Policies!F2" in data:
            if change in ("coverage", "duplicate"):
                month = b"1" if change == "duplicate" else b"3"
                return data.replace(
                    b"</sheetData>",
                    b'<row r="6"><c r="A6" t="str"><v>A01</v></c><c r="B6"><v>'
                    + month
                    + b'</v></c></row><row r="7"><c r="Z7"><v>5</v></c></row></sheetData>',
                )
            attr = b't="str"' if change == "text" else b's="1"'
            return data.replace(b'<c r="E3">', b'<c r="E3" ' + attr + b">")
        return data

    page = compare(edit_model(tmp_path, edit), status=int(change != "coverage"))
    if change == "coverage":
        assert "Fiscal start month 12" in page and "Scenario" in page
        assert "4 compared (66.7%)" in page
        assert "1 blank (16.7%)" in page and "1 unmapped (16.7%)" in page
    else:
        assert ("Duplicate" if change == "duplicate" else "Results!E3") in page
