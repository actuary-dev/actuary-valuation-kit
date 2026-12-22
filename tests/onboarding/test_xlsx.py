import hashlib
import zipfile
from datetime import datetime

import pytest
import xlsxwriter

from avk.onboarding import xlsx
from avk.onboarding.reading import read_source
from avk.onboarding.source import SourceOptions
from avk.onboarding.xlsx import sheet_names
from avk.runtime.errors import InputError

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _xml_book(path, rows, *, styles=None, date1904=False, doctype="", shared=None):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{_MAIN}" xmlns:r="{_REL}">'
            f'<workbookPr date1904="{int(date1904)}"/>'
            '<sheets><sheet name="Policies" sheetId="4" r:id="rId9"/></sheets></workbook>',
        )
        links = [("rId9", "worksheet", "worksheets/extract.xml")]
        if styles:
            archive.writestr("xl/styles.xml", styles)
            links.append(("style", "styles", "styles.xml"))
        if shared:
            archive.writestr("xl/sharedStrings.xml", shared)
            links.append(("strings", "sharedStrings", "sharedStrings.xml"))
        relationships = (
            f'<Relationship Id="{key}" Type="{_REL}/{kind}" Target="{target}"/>'
            for key, kind, target in links
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(relationships)
            + "</Relationships>",
        )
        archive.writestr(
            "xl/worksheets/extract.xml",
            f'{doctype}<worksheet xmlns="{_MAIN}"><sheetData>{rows}</sheetData></worksheet>',
        )


def test_large_excel_keeps_text_and_source_bytes(tmp_path):
    path = tmp_path / "extract.xlsm"
    count = 20_001
    with xlsxwriter.Workbook(path) as workbook:
        sheet = workbook.add_worksheet("Extract")
        sheet.write_row(0, 0, ["ID", "Count"])
        for row in range(1, count + 1):
            sheet.write_row(row, 0, [f"{row:08d}", row])
        sheet.write_blank(count + 100, 0, None, workbook.add_format({"bold": True}))
    original = path.read_bytes()
    before = path.stat()
    table = read_source(path)
    assert table.sheets == ("Extract",)
    assert table.options.sheet == "Extract"
    assert table.physical_rows == table.frame.height == count
    assert table.row_numbers[-1] == count
    assert table.frame.row(-1) == ("00020001", "20001")
    assert table.sha256 == hashlib.sha256(original).hexdigest()
    assert table.size == len(original)
    assert path.read_bytes() == original
    assert path.stat().st_mtime_ns == before.st_mtime_ns


def test_excel_selects_worksheet_and_lists_hidden_sheets(tmp_path):
    path = tmp_path / "extract.xlsx"
    with xlsxwriter.Workbook(path) as workbook:
        first = workbook.add_worksheet("First")
        second = workbook.add_worksheet("Hidden")
        second.hide()
        very_hidden = workbook.add_worksheet("Very hidden")
        very_hidden.very_hidden()
        chart = workbook.add_chart({"type": "line"})
        chart.add_series({"values": "=First!$A$2"})
        workbook.add_chartsheet("Chart").set_chart(chart)
        workbook.add_worksheet("Empty")
        for sheet in (first, second, very_hidden):
            sheet.write_column("A1", ["ID", "0001"])
    assert sheet_names(path) == ("First", "Hidden", "Empty")
    with pytest.raises(InputError, match=r"First.*Hidden"):
        read_source(path)
    assert read_source(path, SourceOptions(sheet="Hidden")).frame.row(0) == ("0001",)
    with pytest.raises(InputError, match="sheet"):
        read_source(path, SourceOptions(sheet="Missing"))


def test_excel_dates_elapsed_time_and_numeric_formats(tmp_path):
    path = tmp_path / "extract.xlsx"
    with xlsxwriter.Workbook(path) as workbook:
        sheet = workbook.add_worksheet()
        sheet.write_row("A1", ["Date", "Date time", "Elapsed", "Rate", "Number", "Text"])
        sheet.write_datetime("A2", datetime(2025, 4, 7), workbook.add_format({"num_format": 14}))
        sheet.write_number("A3", 60, workbook.add_format({"num_format": 14}))
        sheet.write_datetime(
            "B2", datetime(2025, 4, 7, 13, 2, 1), workbook.add_format({"num_format": 22})
        )
        sheet.write_number("C2", 1.5, workbook.add_format({"num_format": "[h]:mm"}))
        sheet.write_number("D2", 0.1, workbook.add_format({"num_format": 10}))
        sheet.write_number("E2", 43, workbook.add_format({"num_format": "00000000"}))
        sheet.write_string("F2", "00000043", workbook.add_format({"num_format": "00000000"}))
    table = read_source(path)
    assert table.frame.row(0) == (
        "2025-04-07",
        "2025-04-07 13:02:01",
        "1.5",
        "0.1",
        "43",
        "00000043",
    )
    assert table.frame["Date"][1] == "1900-02-29"
    assert table.number_formats == {
        "Elapsed": ("[h]:mm",),
        "Rate": ("0.00%",),
        "Number": ("00000000",),
    }
    findings = [f for f in table.findings if f.rule == "zero-padded-format"]
    assert [(f.severity, f.field) for f in findings] == [("review", "Number")]
    assert "leading zeros" in findings[0].message


def test_xml_excel_sparse_rows_cached_values_and_1904_dates(tmp_path):
    path = tmp_path / "extract.xlsx"
    _xml_book(
        path,
        '<row r="1"><c r="A1" t="s"><v>0</v></c>'
        '<c r="C1" t="inlineStr"><is><t>Start</t></is></c>'
        '<c r="D1" t="inlineStr"><is><t>Other</t></is></c>'
        '<c r="E1" t="inlineStr"><is><t>Check</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><r><t>00</t></r><r><t>01</t></r></is></c>'
        '<c r="B2" t="str"><f>TEXT(1,"0000")</f><v>0001</v></c>'
        '<c r="C2" s="1"><v>0.5</v></c><c r="D2" s="2"><v>0.10000000000000001</v></c>'
        '<c r="E2" t="b"><v>1</v></c></row>'
        '<row r="4"><c r="A4" t="e"><v>#N/A</v></c><c r="B4" t="e"><v>#REF!</v></c>'
        '<c r="D4"><f>1+1</f><v/></c><c r="E4" t="b"><v>0</v></c></row>'
        '<row r="8"><c r="E8" s="1"/></row>',
        styles=(
            f'<styleSheet xmlns="{_MAIN}"><numFmts count="2">'
            '<numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>'
            '<numFmt numFmtId="165" formatCode="0.0 &quot;day&quot; \\m [Red]"/>'
            '</numFmts><cellXfs count="3"><xf numFmtId="0"/><xf numFmtId="164"/>'
            '<xf numFmtId="165"/></cellXfs></styleSheet>'
        ),
        shared=f'<sst xmlns="{_MAIN}"><si><r><t>I</t></r><rPh><t>ignore</t></rPh>'
        "<r><t>D</t></r></si></sst>",
        date1904=True,
    )
    table = read_source(path)
    assert table.columns == ("ID", "(column 2)", "Start", "Other", "Check")
    assert table.frame.row(0) == ("0001", "0001", "1904-01-01 12:00:00", "0.1", "TRUE")
    assert table.frame.row(1) == ("#N/A", "#REF!", None, None, "FALSE")
    assert table.row_numbers.to_list() == [1, 3]
    assert table.physical_rows == 3
    findings = {f.rule: f for f in table.findings}
    assert findings["missing-header"].field == "(column 2)"
    assert findings["blank-rows"].first_row == 2
    error = findings["excel-error"]
    assert (error.severity, error.rows, error.first_row) == ("blocker", 1, 3)
    assert "2" in error.message and "#REF!" not in error.message
    formula = findings["uncalculated-formula"]
    assert (formula.severity, formula.rows, formula.first_row) == ("blocker", 1, 3)


def test_excel_title_and_merged_header(tmp_path):
    path = tmp_path / "extract.xlsx"
    with xlsxwriter.Workbook(path) as workbook:
        sheet = workbook.add_worksheet()
        sheet.write("A1", "Title")
        sheet.merge_range("A3:B3", "Policies")
        sheet.write("C3", "Count")
        sheet.write_row("A4", ["0001", "0002", 1])
    with pytest.raises(InputError, match=r"file row 3"):
        read_source(path)
    table = read_source(path, SourceOptions(header_row=3))
    assert table.columns == ("Policies", "(column 2)", "Count")
    assert {f.rule for f in table.findings} == {"rows-above-header", "missing-header"}


def test_excel_refuses_doctype(tmp_path):
    path = tmp_path / "extract.xlsx"
    _xml_book(path, "", doctype='<!DOCTYPE worksheet SYSTEM "file:///never-open.xml">')
    with pytest.raises(InputError, match="DOCTYPE"):
        read_source(path)


def test_excel_zip_masquerading_as_csv(tmp_path):
    path = tmp_path / "extract.csv"
    _xml_book(path, "")
    with pytest.raises(InputError, match="Excel"):
        read_source(path)


def test_excel_refuses_excess_declared_size(tmp_path, monkeypatch):
    path = tmp_path / "extract.xlsx"
    _xml_book(path, '<row r="1"><c r="A1" t="inlineStr"><is><t>ID</t></is></c></row>')
    with zipfile.ZipFile(path) as archive:
        metadata_size = sum(
            archive.getinfo(part).file_size
            for part in (
                "xl/workbook.xml",
                "xl/_rels/workbook.xml.rels",
            )
        )
    monkeypatch.setattr(xlsx, "_MAX_UNCOMPRESSED", metadata_size)
    assert sheet_names(path) == ("Policies",)
    with pytest.raises(InputError, match="uncompressed"):
        read_source(path)


def test_uncalculated_formula_keeps_last_physical_row(tmp_path):
    path = tmp_path / "extract.xlsx"
    _xml_book(
        path,
        '<row r="1"><c r="A1" t="inlineStr"><is><t>ID</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>0001</t></is></c></row>'
        '<row r="3"><c r="A3"><f>1+1</f></c></row>',
    )
    table = read_source(path)
    assert table.physical_rows == 2
    assert table.blank_rows == 1
    assert table.row_numbers.to_list() == [1]
    assert next(f for f in table.findings if f.rule == "uncalculated-formula").first_row == 2


def test_excel_text_restores_escaped_character_and_keeps_literal_escape(tmp_path):
    path = tmp_path / "extract.xlsx"
    _xml_book(
        path,
        '<row r="1"><c r="A1" t="inlineStr"><is><t>Text</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>first_x000D_second</t></is></c></row>'
        '<row r="3"><c r="A3" t="str"><f>""</f><v>_x005F_x000D_</v></c></row>',
    )
    assert read_source(path).frame.rows() == [("first\rsecond",), ("_x000D_",)]


def test_numbers_past_fifteen_digits_are_reported(tmp_path):
    path = tmp_path / "extract.xlsx"
    _xml_book(
        path,
        '<row r="1"><c r="A1" t="inlineStr"><is><t>ID</t></is></c></row>'
        '<row r="2"><c r="A2"><v>1234567890123450</v></c></row>',
    )
    table = read_source(path)
    assert table.frame.rows() == [("1234567890123450",)]
    (finding,) = [f for f in table.findings if f.rule == "long-number"]
    assert (finding.severity, finding.rows, finding.first_row) == ("review", 1, 1)
    assert "1234567890123450" not in finding.message


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("h:mm", False),
        ("hh:mm:ss", False),
        ("mmm-yy", True),
        ("mmmm", True),
        ("d/m/yyyy h:mm", True),
    ],
)
def test_time_only_formats_are_not_dates(code, expected):
    assert xlsx._format(code, 164).is_date is expected
