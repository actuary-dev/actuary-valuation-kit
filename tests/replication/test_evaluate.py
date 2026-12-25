"""The offline evaluator of replica workbooks: reading, Excel's formula semantics, arrays,
deep recurrences and a complete TERM replica against AVK."""

import math
import zipfile
from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pytest
import xlsxwriter

from avk.demo.generate import generate
from avk.replication import capture, write_workbook
from avk.replication.evaluate import (
    DIV0,
    NA,
    NAME,
    NUM,
    REF,
    VALUE,
    ExcelError,
    FormulaError,
    Workbook,
)
from avk.replication.verify import OVERALL, verify_offline
from avk.replication.workbook import HEAD

type Cells = Mapping[str, object]


def book(
    tmp_path: Path,
    sheets: Mapping[str, Cells],
    *,
    names: Mapping[str, str] | None = None,
    arrays: Mapping[tuple[str, str], str] | None = None,
    constant_memory: bool = False,
) -> Workbook:
    """Write a workbook with XlsxWriter (strings starting '=' are formulas) and load it."""
    path = tmp_path / "book.xlsx"
    wb = xlsxwriter.Workbook(
        str(path), {"constant_memory": constant_memory, "strings_to_numbers": False}
    )
    for name, cells in sheets.items():
        ws = wb.add_worksheet(name)
        for ref, value in sorted(cells.items(), key=lambda item: _row_of(item[0])):
            if isinstance(value, str) and value.startswith("="):
                ws.write_formula(ref, value)
            elif isinstance(value, str):
                ws.write_string(ref, value)
            elif isinstance(value, bool):
                ws.write_boolean(ref, value)
            else:
                ws.write_number(ref, value)
        for (sheet, ref), formula in (arrays or {}).items():
            if sheet == name:
                ws.write_array_formula(ref, formula)
    for name, target in (names or {}).items():
        wb.define_name(name, target)
    wb.close()
    return Workbook.load(path)


def _row_of(ref: str) -> int:
    return int("".join(ch for ch in ref if ch.isdigit()))


def calc(tmp_path: Path, formula: str, cells: Cells | None = None) -> object:
    """The value of one formula in Z1 of a sheet holding `cells`."""
    return book(tmp_path, {"S": {**(cells or {}), "Z1": formula}}).get("S", "Z1")


# -- reading --------------------------------------------------------------------------


def test_reads_values_names_and_strings(tmp_path: Path) -> None:
    wb = book(
        tmp_path,
        {
            "Data": {"A1": 1.5, "A2": "text", "A3": True, "A4": "=A1*2"},
            "Other sheet": {"B2": 7.0},
        },
        names={"Two": "=Data!$A$1", "Other sheet!Local": "='Other sheet'!$B$2"},
    )
    assert wb.sheets == ("Data", "Other sheet")
    assert wb.get("Data", "A1") == 1.5
    assert wb.get("data", "$A$2") == "text"
    assert wb.get("Data", "A3") is True
    assert wb.get("Data", "A4") == 3.0
    assert wb.get("Data", "Z9") is None
    assert wb.names() == {"Two": "Data!$A$1", "Other sheet!Local": "'Other sheet'!$B$2"}
    assert wb.get_area("Data", "A1:A2") == [[1.5], ["text"]]


def test_constant_memory_inline_strings(tmp_path: Path) -> None:
    wb = book(tmp_path, {"S": {"A1": "inline", "A2": '=A1&"!"'}}, constant_memory=True)
    assert wb.get("S", "A2") == "inline!"


def test_hand_written_xml_errors_shared_strings_and_shared_formulas(tmp_path: Path) -> None:
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    sheet = (
        f'<worksheet xmlns="{main}"><sheetData>'
        '<row r="1"><c r="A1" t="e"><v>#N/A</v></c><c r="B1" t="s"><v>0</v></c>'
        '<c r="C1" t="b"><v>0</v></c><c r="D1"><v>2</v></c></row>'
        '<row r="2"><c r="D2"><f t="shared" ref="D2:D4" si="0">D1*2</f><v>0</v></c></row>'
        '<row r="3"><c r="D3"><f t="shared" si="0"/><v>0</v></c></row>'
        '<row r="4"><c r="D4"><f t="shared" si="0"/></c>'
        '<c r="E4" t="inlineStr"><is><r><t>ri</t></r><r><t>ch</t></r></is></c></row>'
        "</sheetData></worksheet>"
    )
    workbook = (
        f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
        '<sheet name="One" sheetId="1" r:id="rId1"/></sheets>'
        '<definedNames><definedName name="Here" localSheetId="0">One!$D$4</definedName>'
        "</definedNames></workbook>"
    )
    rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{rel}/sharedStrings" Target="sharedStrings.xml"/>'
        "</Relationships>"
    )
    strings = f'<sst xmlns="{main}"><si><t>shared</t></si></sst>'
    path = tmp_path / "hand.xlsx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/sharedStrings.xml", strings)
    wb = Workbook.load(path)
    assert wb.get("One", "A1") == NA
    assert wb.get("One", "B1") == "shared"
    assert wb.get("One", "C1") is False
    assert [row[0] for row in wb.get_area("One", "D2:D4")] == [4.0, 8.0, 16.0]
    assert wb.get("One", "E4") == "rich"
    assert wb.names() == {"One!Here": "One!$D$4"}


# -- operators and precedence ---------------------------------------------------------


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ("=-2^2", 4.0),  # unary minus binds tighter than ^
        ("=2^3^2", 64.0),  # ^ is left-associative
        ("=2+3*4", 14.0),
        ("=10-2-3", 5.0),
        ("=2^-1", 0.5),
        ("=1+2&3", "33"),  # & below arithmetic
        ('="a"&1+2', "a3"),
        ("=1+1=2", True),  # comparisons lowest
        ("=2*3%", 0.06),
        ("=--TRUE", 1.0),
        ("=-(1-3)*2", 4.0),
        ("=1E+300/1E-10", NUM),
        ("=1E-05*2", 2e-05),
        ("=TRUE+1", 2.0),
        ('="3"+1', 4.0),
        ('="x"+1', VALUE),
        ('=1/3&""', "0.333333333333333"),
        ('=1E-09&""', "1E-09"),
        ('=FALSE&"|"&2.5', "FALSE|2.5"),
        ('="Say ""hi"""', 'Say "hi"'),
    ],
)
def test_precedence_and_coercion(tmp_path: Path, formula: str, expected: object) -> None:
    assert calc(tmp_path, formula) == expected


def test_ieee_arithmetic_without_snapping(tmp_path: Path) -> None:
    assert calc(tmp_path, "=0.1+0.2-0.3") == 0.1 + 0.2 - 0.3 != 0
    assert calc(tmp_path, "=(1/3)*3-1") == (1 / 3) * 3 - 1


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ("=1=1", True),
        ('=1="1"', False),  # a number is never equal to text
        ('="abc"="ABC"', True),  # text ignores case
        ('=1<"a"', True),  # numbers < text < booleans
        ('="z"<TRUE', True),
        ("=A9=0", True),  # empty is 0 against a number
        ('=A9=""', True),  # and "" against text
        ("=A9+1", 1.0),
        ('=A9&"x"', "x"),
        ("=A9", 0.0),  # a formula reading an empty cell shows 0
        ("=2<>2", False),
        ("=3>=3", True),
    ],
)
def test_comparisons_and_empty_cells(tmp_path: Path, formula: str, expected: object) -> None:
    assert calc(tmp_path, formula) == expected


# -- error rules ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ("=1/0", DIV0),
        ("=POWER(0,0)", NUM),
        ("=0^0", NUM),
        ("=POWER(0,-1)", DIV0),
        ("=POWER(-8,1/3)", NUM),
        ("=POWER(-2,3)", -8.0),
        ("=POWER(10,400)", NUM),
        ("=LN(0)", NUM),
        ("=LN(-1)", NUM),
        ("=SQRT(-1)", NUM),
        ("=EXP(1000)", NUM),
        ("=1E+300*1E+300", NUM),
        ("=-1E+308-1E+308", NUM),
        ("=MOD(5,0)", DIV0),
        ("=MOD(-7,3)", 2.0),
        ("=MOD(7,-3)", -2.0),
        ("=MOD(5.5,2)", 1.5),
        ("=INT(-1.5)", -2.0),
        ("=INT(2.9)", 2.0),
        ("=ABS(-3)", 3.0),
        ("=EXP(0)", 1.0),
        ("=LN(1)", 0.0),
        ("=SQRT(16)", 4.0),
        ("=(1/0)+SQRT(-1)", DIV0),  # the left operand's error first
        ("=SQRT(-1)+(1/0)", NUM),
        ("=MAX(1,1/0)", DIV0),
        ("=IFERROR(1/0,7)", 7.0),
        ("=IFERROR(3,1/0)", 3.0),
        ("=ISNUMBER(1/0)", False),
        ('=ISNUMBER("1")', False),
        ("=ISNUMBER(TRUE)", False),
        ("=ISNUMBER(2)", True),
        ("=NA()", NA),
        ("=NotDefined+1", NAME),
        ("=#REF!", REF),
        ("=NOT(0)", True),
    ],
)
def test_functions_and_error_rules(tmp_path: Path, formula: str, expected: object) -> None:
    assert calc(tmp_path, formula) == expected


def test_error_values_compare_by_code() -> None:
    assert ExcelError("#N/A") == NA
    assert {ExcelError("#DIV/0!"), DIV0} == {DIV0}
    assert str(VALUE) == "#VALUE!"


def test_if_is_lazy(tmp_path: Path) -> None:
    cells = {"A1": "=ROUND(1,0)"}  # outside the evaluator's subset
    assert calc(tmp_path, '=IF(TRUE,"yes",A1)', cells) == "yes"
    assert calc(tmp_path, "=IF(0,A1,2)", cells) == 2.0
    assert calc(tmp_path, "=IF(FALSE,1)", cells) is False
    assert calc(tmp_path, "=IF(1/0,1,2)", cells) == DIV0
    with pytest.raises(FormulaError, match="ROUND"):
        calc(tmp_path, "=IF(TRUE,A1,0)", cells)


# -- aggregates and lookups -----------------------------------------------------------

RANGE = {"A1": 3.0, "A2": "9", "A3": True, "A5": -2.0, "B1": "pass", "B2": "PASS", "B3": "FAIL"}


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ("=MAX(A1:A5)", 3.0),  # text, booleans and empties in ranges are ignored
        ("=MIN(A1:A5)", -2.0),
        ("=SUM(A1:A5)", 1.0),
        ("=MAX(A2,A3)", 0.0),  # cell references are ranges too
        ('=MAX("9",TRUE)', 9.0),  # literal arguments are coerced
        ("=MAX(A4:A4)", 0.0),
        ("=MIN(A1,-5)", -5.0),
        ("=AND(A1:A5)", True),
        ("=OR(A5<0,FALSE)", True),
        ("=AND(1,0)", False),
        ('=COUNTIF(B1:B3,"PASS")', 2.0),
        ('=COUNTIF(B1:B3,"FAIL")', 1.0),
        ('=COUNTIF(B1:B3,"NO REF")', 0.0),
        ("=COUNTIF(A1:A5,3)", 1.0),
        ('=COUNTIF(A1:A5,">0")', 1.0),
        ("=SUMPRODUCT(--(A1:A3<>B1:B3))", 3.0),
        ("=SUMPRODUCT(A1:A1,A5:A5)", -6.0),
        ("=ROWS(A1:A5)", 5.0),
        ('=MATCH("pass",B1:B3,0)', 1.0),  # text ignores case
        ("=MATCH(TRUE,A1:A5,0)", 3.0),
        ("=MATCH(-2,A1:A5,0)", 5.0),
        ('=MATCH("x",B1:B3,0)', NA),
        ('=MATCH("p*",B1:B3,0)', 1.0),
        ("=INDEX(A1:A5,5)", -2.0),
        ("=INDEX(A1:B5,3,2)", "FAIL"),
        ("=INDEX(B1:B3,4)", REF),
        ("=INDEX(A1:A5,4)+1", 1.0),
    ],
)
def test_aggregates_and_lookups(tmp_path: Path, formula: str, expected: object) -> None:
    assert calc(tmp_path, formula, RANGE) == expected


def test_index_evaluates_only_the_chosen_cell(tmp_path: Path) -> None:
    cells = {"A1": 5.0, "A2": "=ROUND(1,0)", "A3": "=A3+1"}  # unsupported and circular
    assert calc(tmp_path, "=INDEX(A1:A3,1)*2", cells) == 10.0
    with pytest.raises(FormulaError, match="circular"):
        calc(tmp_path, "=INDEX(A1:A3,3)", cells)


def test_match_needs_an_exact_match_type(tmp_path: Path) -> None:
    with pytest.raises(FormulaError, match="match_type"):
        calc(tmp_path, "=MATCH(1,A1:A3)", {"A1": 1.0})


def test_names_local_before_global_and_case_insensitive(tmp_path: Path) -> None:
    wb = book(
        tmp_path,
        {
            "One": {"A1": 1.0, "B1": "=rate*10", "C1": "=SUM(Block)"},
            "Two": {"A1": 2.0, "B1": "=RATE*10", "C1": "=INDEX(Block,2)"},
        },
        names={"Rate": "=One!$A$1", "Two!Rate": "=Two!$A$1", "Block": "=Two!$A$1:$A$2"},
    )
    assert wb.get("One", "B1") == 10.0
    assert wb.get("Two", "B1") == 20.0
    assert wb.get("One", "C1") == 2.0
    assert wb.get("Two", "C1") == 0.0


def test_sheet_names_with_quotes_and_spaces(tmp_path: Path) -> None:
    wb = book(
        tmp_path,
        {
            "Proj be": {"D12": 4.0},
            "O'Brien": {"A1": 5.0},
            "S": {"A1": "='Proj be'!D12+'O''Brien'!A1"},
        },
    )
    assert wb.get("S", "A1") == 9.0


# -- arrays ---------------------------------------------------------------------------

ERROR_RULE = (
    "IF(ISNUMBER(B1:B5),IF(ISNUMBER(A1:A5),IF(A1:A5=B1:B5,0,IF((RelTol*ABS(B1:B5)"
    "+ScaleTol*E1)=0,1E+300,ABS(A1:A5-B1:B5)/(RelTol*ABS(B1:B5)+ScaleTol*E1))),1E+300),"
    "IF(ISNUMBER(A1:A5),1E+300,0))"
)


def _checks(tmp_path: Path, excel: list[object]) -> Workbook:
    cells: dict[str, object] = {"G1": 1e-9, "G2": 1e-12, "E1": 100.0}
    avk = [1.0, 2.0, "#DIV/0!", 4.0, 5.0]
    for i, (x, a) in enumerate(zip(excel, avk, strict=True), 1):
        cells[f"A{i}"] = x
        cells[f"B{i}"] = a
    return book(
        tmp_path,
        {"S": cells},
        names={"RelTol": "=S!$G$1", "ScaleTol": "=S!$G$2"},
        arrays={
            ("S", "F1"): "{=MAX(" + ERROR_RULE + ")}",
            ("S", "H1"): "{=IFERROR(MATCH(TRUE," + ERROR_RULE + '>1,0)-1,"-")}',
            ("S", "D1"): "{=MAX(IF(ISNUMBER(B1:B5),ABS(B1:B5),0))}",
            ("S", "I1:I2"): "{=A1:A2*10}",
        },
    )


def test_array_formulas_pass(tmp_path: Path) -> None:
    wb = _checks(tmp_path, [1.0, 2.0 + 1e-13, "=1/0", 4.0, 5.0])
    assert wb.get("S", "D1") == 5.0
    assert 0 < wb.get("S", "F1") <= 1  # type: ignore[operator]
    assert wb.get("S", "H1") == "-"
    assert wb.get_area("S", "I1:I2") == [[10.0], [20.000000000001]]


def test_array_formulas_find_the_first_failing_row(tmp_path: Path) -> None:
    wb = _checks(tmp_path, [1.0, 2.0, "=1/0", 4.1, 5.0])
    assert wb.get("S", "F1") == pytest.approx(0.1 / (4e-9 + 1e-10))
    assert wb.get("S", "H1") == 3.0  # zero-based: the fourth month
    wb = _checks(tmp_path, [1.0, 2.0, 3.0, 4.0, 5.0])  # a number where AVK has none
    assert wb.get("S", "F1") == 1e300
    assert wb.get("S", "H1") == 2.0


def test_ordinary_formula_with_a_multicell_result_is_value_error(tmp_path: Path) -> None:
    cells = {"A1": 1.0, "A2": 2.0}
    assert calc(tmp_path, "=ABS(A1:A2)", cells) == VALUE
    assert calc(tmp_path, "=SUMPRODUCT(ABS(A1:A2))", cells) == 3.0


# -- recurrences, cycles and inputs ---------------------------------------------------


def test_deep_recurrences_do_not_recurse(tmp_path: Path) -> None:
    rows = 5000
    cells: dict[str, object] = {"A1": 1.0, "B1": "=A1"}
    for r in range(2, rows + 1):
        cells[f"A{r}"] = f"=A{r - 1}+1"
        cells[f"B{r}"] = f"=IF(A{r}>0,B{r - 1}+A{r},0)"
    wb = book(tmp_path, {"S": cells})
    assert wb.get("S", f"B{rows}") == rows * (rows + 1) / 2
    assert len(wb._shapes) == 3  # one shape per column, plus B1's


def test_circular_reference_raises(tmp_path: Path) -> None:
    wb = book(tmp_path, {"S": {"A1": "=B1+1", "B1": "=IF(FALSE,A1,0)"}})
    with pytest.raises(FormulaError, match="circular"):
        wb.get("S", "A1")


def test_set_replaces_inputs_and_forgets_results(tmp_path: Path) -> None:
    wb = book(tmp_path, {"S": {"A1": 2.0, "A2": "=A1*3", "A3": "=A2+1"}})
    assert wb.get("S", "A3") == 7.0
    wb.set("S", "A1", 10)
    assert wb.get("S", "A3") == 31.0
    wb.set("S", "A2", "text")  # a formula replaced by a value
    assert wb.get("S", "A3") == VALUE
    wb.set("S", "A2", None)
    assert wb.get("S", "A3") == 1.0
    with pytest.raises(ValueError):
        wb.set("S", "A1", math.inf)
    with pytest.raises(KeyError):
        wb.get("Nope", "A1")


# -- a complete TERM replica ----------------------------------------------------------


@pytest.fixture(scope="module")
def term(tmp_path_factory: pytest.TempPathFactory) -> tuple[object, object, Workbook]:
    folder = tmp_path_factory.mktemp("evaluate-term")
    generate(folder, "TERM", 20, 7)
    cap = capture(folder / "valuation.json", first=3)
    result = write_workbook(cap, folder / "replica.xlsx")
    return cap, result, Workbook.load(result.path)


def test_term_replica_reproduces_avk(term: tuple[object, object, Workbook]) -> None:
    cap, result, wb = term
    plan = result.plan  # type: ignore[attr-defined]
    months = cap.months  # type: ignore[attr-defined]
    largest = 0.0
    for p in (0, 2):
        wb.set("Control", "B4", cap.policies[p])  # type: ignore[attr-defined]
        avk = cap.policy_grid(cap.columns, p)  # type: ignore[attr-defined]
        for i, key in enumerate(cap.columns):  # type: ignore[attr-defined]
            group, col = plan.location[key]
            letters = _letters(col)
            values = wb.get_area(plan.proj[group], f"{letters}{HEAD + 1}:{letters}{HEAD + months}")
            excel = np.array([v[0] for v in values], dtype=object)
            expected = avk[i]
            finite = np.isfinite(expected)
            assert all(isinstance(x, ExcelError) for x in excel[~finite]), key
            numbers = excel[finite].astype(float)
            scale = float(np.max(np.abs(expected[finite]), initial=0.0))
            diff = np.abs(numbers - expected[finite])
            assert np.all(diff <= 1e-12 * np.abs(expected[finite]) + 1e-12 * scale), key
            if diff.size:
                largest = max(largest, float(np.max(diff / np.maximum(scale, 1e-300))))
        assert wb.get(*OVERALL) == "PASS"
    print(f"largest difference / column scale: {largest:.3g}")


def test_term_checks_can_fail(term: tuple[object, object, Workbook]) -> None:
    cap, _, wb = term
    wb.set("Control", "B4", cap.policies[1])  # type: ignore[attr-defined]
    assert wb.get(*OVERALL) == "PASS"
    age = wb.get("Testbed", "B7")  # the second policy's first kernel field
    assert isinstance(age, float)
    wb.set("Testbed", "B7", age + 1)
    assert wb.get(*OVERALL) == "FAIL"
    wb.set("Testbed", "B7", age)
    assert wb.get(*OVERALL) == "PASS"


def test_term_verify_offline(term: tuple[object, object, Workbook]) -> None:
    cap, result, _ = term
    report = verify_offline(cap, result.path)  # type: ignore[arg-type, attr-defined]
    assert report.ok, report.to_markdown()
    assert [r.workbook_status for r in report.results] == ["PASS"] * 3


@pytest.mark.parametrize("formula", ["=SUM(A1:A1*2)", "=SUM(2*A1:A1)", "=SUM(A1:A1*A1:A1)-6"])
def test_a_one_cell_area_beside_a_number(tmp_path: Path, formula: str) -> None:
    assert calc(tmp_path, formula, {"A1": 3.0 if "-" not in formula else 12**0.5}) == (
        pytest.approx(6)
    )


def test_a_testbed_of_one_policy_verifies_offline(tmp_path: Path) -> None:
    config = generate(tmp_path / "book", "TERM", 5, 209)
    cap = capture(config, policies=["DEMO3"])
    report = verify_offline(cap, write_workbook(cap, tmp_path / "one.xlsx").path)
    assert report.ok, report.to_markdown()
    assert [r.policy for r in report.results] == ["DEMO3"]


def _letters(col: int) -> str:
    letters = ""
    col += 1
    while col:
        col, rest = divmod(col - 1, 26)
        letters = chr(65 + rest) + letters
    return letters
