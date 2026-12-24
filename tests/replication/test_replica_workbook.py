"""Replica workbooks: testbed selection, layout, reproducibility, limits and the CLI."""

import os
import re
import shutil
import zipfile
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pytest

from avk.cli import main
from avk.demo.generate import generate
from avk.replication import capture, replicate, verify_excel, write_workbook
from avk.replication.capture import MAX_POLICIES, Capture
from avk.replication.evaluate import Workbook
from avk.replication.labels import component_label, number_kind, readable
from avk.replication.verify import Failure, PolicyResult, VerifyReport
from avk.replication.workbook import (
    ANNUAL_HEAD,
    HEAD,
    SCALES,
    SCALES_HEAD,
    WorkbookError,
    annual_measures,
    col_name,
    plan_workbook,
    projection_date,
)
from avk.runtime.errors import ConfigError

FIXED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@pytest.fixture(scope="module")
def term_book(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("replica-term")
    generate(folder, "TERM", 60, 209)
    return folder


@pytest.fixture(scope="module")
def term(term_book: Path) -> Capture:
    return replace(capture(term_book / "valuation.json", first=3), generated=FIXED)


def _xml(path: Path, member: str) -> str:
    with zipfile.ZipFile(path) as archive:
        return archive.read(member).decode("utf-8")


def _sheets(path: Path) -> list[str]:
    return re.findall(r'<sheet name="([^"]+)"', _xml(path, "xl/workbook.xml"))


def _sheet_xml(path: Path, name: str) -> str:
    index = _sheets(path).index(name) + 1
    return _xml(path, f"xl/worksheets/sheet{index}.xml")


def test_testbed_selection(term_book: Path, term: Capture) -> None:
    assert term.policies == ("DEMO0", "DEMO1", "DEMO2")
    named = capture(term_book / "valuation.json", ["DEMO7", "DEMO2"])
    assert named.policies == ("DEMO7", "DEMO2")
    assert named.inputs.policies == 2
    assert capture(term_book / "valuation.json").inputs.policies == MAX_POLICIES
    with pytest.raises(ConfigError, match="at most 50"):
        capture(term_book / "valuation.json", first=51)
    with pytest.raises(ConfigError, match="NOPE"):
        capture(term_book / "valuation.json", ["NOPE"])
    with pytest.raises(ConfigError, match="once"):
        capture(term_book / "valuation.json", ["DEMO1", "DEMO1"])
    with pytest.raises(ConfigError, match="Scenario"):
        capture(term_book / "valuation.json", ["DEMO1"], scenario="missing")
    with pytest.raises(ConfigError, match="StressCapital"):
        capture(term_book / "capital.json", ["DEMO1"])


def test_kernel_values_are_the_runs(term: Capture) -> None:
    grid = term.policy_grid(term.columns, 1)
    assert grid.shape == (len(term.columns), term.months)
    every = []
    term.each_batch(term.columns, lambda start, stop, values: every.append(values), batch=2)
    assert [values.shape[1] for values in every] == [2, 1]
    assert np.array_equal(every[0][:, 1], grid, equal_nan=True)


def test_layout_names_and_selector(term: Capture, tmp_path: Path) -> None:
    result = write_workbook(term, tmp_path / "term.xlsx", command="avk replicate ...")
    path = result.path
    sheets = _sheets(path)
    assert sheets[:9] == [
        "ReadMe",
        "Control",
        "Annual",
        "Checks",
        "Policy",
        "Testbed",
        "AVK results",
        "Parameters",
        "Monthly",
    ]
    for group in ("Shared", "Reserving", "Best estimate"):
        assert {f"Proj {group}", f"AVK {group}", f"Ref {group}"} <= set(sheets)
    assert sheets[-2:] == ["Definitions", "Constants"]
    workbook = _xml(path, "xl/workbook.xml")
    for name in ("Selected_Policy", "Sel_Row", "Sel_Offset", "RelTol", "ScaleTol"):
        assert f'name="{name}"' in workbook
    assert 'name="fld_Sum_Assured"' in workbook
    assert 'name="tbl_mortality"' in workbook
    control = _sheet_xml(path, "Control")
    assert "<dataValidation" in control and "'Testbed'!$A$6:$A$8" in control
    assert result.formulas > len(term.columns) * term.months
    assert result.reference_mode == "all"
    projection = _sheet_xml(path, "Proj Best estimate")
    # Every month of every column is a formula, below the header rows.
    cells = re.findall(r'<c r="([A-Z]+)(\d+)"[^>]*><f>', projection)
    rows = {int(row) for _, row in cells if int(row) > HEAD}
    assert rows == set(range(HEAD + 1, HEAD + 1 + term.months))
    readme = _sheet_xml(path, "ReadMe")
    assert term.kernel.identity in readme
    assert "avk replicate ..." in readme


def test_same_inputs_give_the_same_bytes(term: Capture, tmp_path: Path) -> None:
    first = write_workbook(term, tmp_path / "a.xlsx").path.read_bytes()
    second = write_workbook(term, tmp_path / "b.xlsx").path.read_bytes()
    assert first == second


def test_reference_budget(term: Capture, tmp_path: Path) -> None:
    every = term.months * len(term.policies) * len(term.columns)
    outputs = write_workbook(term, tmp_path / "o.xlsx", budget=every - 1)
    assert outputs.reference_mode == "outputs"
    assert 0 < outputs.reference_columns < len(term.columns)
    assert "NO REF" in _sheet_xml(outputs.path, "Checks")
    with pytest.raises(WorkbookError, match="budget"):
        write_workbook(term, tmp_path / "x.xlsx", budget=10)
    none = write_workbook(term, tmp_path / "n.xlsx", reference="none")
    assert none.reference_mode == "none" and none.reference_columns == 0


def _row_numbers(path: Path, sheet: str, row: int) -> list[float]:
    """The numbers in one 1-based row of a sheet, from column B on."""
    found = re.search(rf'<row r="{row}"[^>]*>(.*?)</row>', _sheet_xml(path, sheet), re.S)
    assert found is not None
    cells = re.findall(r'<c r="([A-Z]+)\d+"[^>]*?(?:/>|>(?:<v>([^<]*)</v>)?</c>)', found[1])
    return [float(v) for col, v in cells if col != "A" and v]


def test_scales_cover_unstored_columns(term: Capture, tmp_path: Path) -> None:
    """A check's scale reads every operand's scale, stored values or not."""
    every = term.months * len(term.policies) * len(term.columns)
    done = write_workbook(term, tmp_path / "s.xlsx", budget=every - 1)
    stored = set(done.plan.referenced)
    assert any(key not in stored for key in term.columns)
    grid = term.policy_grid(term.columns, 1)
    expected = np.where(np.isfinite(grid), np.abs(grid), 0.0).max(axis=1)
    assert _row_numbers(done.path, SCALES, SCALES_HEAD + 2) == expected.tolist()
    assert f"INDEX('{SCALES}'!" in _sheet_xml(done.path, "Checks")


def test_one_basis_keeps_what_it_reads(term_book: Path) -> None:
    limited = capture(term_book / "valuation.json", ["DEMO4"], basis="be")
    assert {basis for _, basis in limited.columns} <= {None, "be", "reserving"}
    assert all(basis != "reserving" or key for key, basis in limited.columns)
    every = capture(term_book / "valuation.json", ["DEMO4"])
    assert len(limited.columns) < len(every.columns)
    plan = plan_workbook(limited)
    assert plan.groups[0] is None
    with pytest.raises(ConfigError, match="Basis"):
        capture(term_book / "valuation.json", ["DEMO4"], basis="nope")


@pytest.fixture(scope="module")
def term_run(term_book: Path) -> Path:
    from avk.api import run

    run(term_book / "valuation.json")
    return term_book / "output" / "valuation"


def test_run_output_is_reconciled(term_book: Path, term_run: Path, tmp_path: Path) -> None:
    done = replicate(
        term_book / "valuation.json",
        policies=["DEMO8", "DEMO3"],
        run_output=term_run,
        output=tmp_path / "recon.xlsx",
    )
    run_rows = done.capture.run_seriatim
    assert run_rows is not None and run_rows["Policy_Number"].to_list() == ["DEMO8", "DEMO3"]
    assert done.capture.run_file == term_run / "TERM_Base_seriatim_output.csv"
    results = _sheet_xml(done.path, "AVK results")
    assert "The run&apos;s seriatim file" in results or "The run's seriatim file" in results
    assert "equal the run" in _sheet_xml(done.path, "Checks")
    assert str(done.capture.run_file.name) in _sheet_xml(done.path, "ReadMe")
    with pytest.raises(ConfigError, match="not a .csv"):
        capture(term_book / "valuation.json", ["DEMO8"], run_output=tmp_path / "recon.xlsx")
    partial = tmp_path / "partial.csv"
    lines = done.capture.run_file.read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if not line.startswith("DEMO8,")]
    partial.write_text("\n".join(kept), encoding="utf-8")
    with pytest.raises(ConfigError, match="no rows for policies"):
        capture(term_book / "valuation.json", ["DEMO8"], run_output=partial)


def test_cli_writes_a_replica(
    term_book: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "cli.xlsx"
    code = main(
        [
            "replicate",
            str(term_book / "valuation.json"),
            "--policies",
            "DEMO5",
            "DEMO9",
            "--output",
            str(out),
        ]
    )
    assert code == 0 and out.is_file()
    assert "2 policies" in capsys.readouterr().out
    assert main(["replicate", str(term_book / "valuation.json"), "--first", "99"]) == 1


def _excel() -> bool:
    return (
        os.name == "nt"
        and shutil.which("powershell.exe") is not None
        and bool(os.environ.get("AVK_EXCEL_TESTS"))
    )


@pytest.mark.excel
@pytest.mark.skipif(not _excel(), reason="needs Windows, Microsoft Excel and AVK_EXCEL_TESTS=1")
def test_real_excel_reproduces_every_column(term_book: Path, tmp_path: Path) -> None:
    from avk.api import run

    run(term_book / "valuation.json")
    done = replicate(
        term_book / "valuation.json",
        first=3,
        output=tmp_path / "excel.xlsx",
        verify="excel",
        run_output=term_book / "output" / "valuation",
    )
    assert done.verification is not None
    assert done.verification.ok, done.verification.to_markdown()
    again = verify_excel(done.path)
    assert [r.policy for r in again.results] == list(done.capture.policies)


def test_the_printed_report_names_columns_in_plain_words() -> None:
    failed = Failure("bel_pp", "Best estimate", 3.0, "month 4")
    report = VerifyReport(
        "Microsoft Excel",
        Path("book.xlsx"),
        (
            PolicyResult("A1", "FAIL", 2, 3.0, "bel_pp", (failed,)),
            PolicyResult("A2", "PASS", 0, 0.0, "-"),
        ),
        1.0,
    )
    text = report.to_markdown()
    assert text.count("Best estimate liability per policy (BEL_PP)") == 2
    assert "bel_pp" not in text
    assert "| 0 | - |" in text


def test_readable_names_and_number_kinds() -> None:
    assert readable("reins_premiums") == "Reinsurance premiums"
    assert readable("bel_pp") == "Best estimate liability per policy"
    assert readable("liability_if") == "Liability, policies in force"
    assert readable("as_close") == "Asset share close"
    assert readable("Sum_Assured") == "Sum assured"
    assert component_label("TermDecrementRates") == "Term decrement rates"
    assert number_kind("mortality_rate", 0.02, False) == "rate"
    assert number_kind("lives_end", 1.0, False) == "factor"
    assert number_kind("policy_month", 372.0, True) == "whole"
    assert number_kind("sum_assured", 80_000.0, True) == "money"
    assert number_kind("premiums", 448.77, False) == "money"
    assert number_kind("always_zero", 0.0, True) == "factor"


def test_projection_dates_keep_month_ends() -> None:
    assert projection_date(date(2025, 12, 31), 2) == date(2026, 2, 28)
    assert projection_date(date(2026, 2, 28), 1) == date(2026, 3, 31)
    assert projection_date(date(2026, 1, 15), 13) == date(2027, 2, 15)
    assert projection_date(date(2026, 1, 30), 1) == date(2026, 2, 28)


def test_annual_summary_totals_the_monthly_projection(term: Capture, tmp_path: Path) -> None:
    """Every flow a month projects is in exactly one year, and stocks are read at year end."""
    path = write_workbook(term, tmp_path / "annual.xlsx").path
    measures = annual_measures(term)
    assert [measure.group for measure in measures].count("flow") >= 3
    assert {"lives", "liability"} <= {measure.group for measure in measures}
    book = Workbook.load(path)
    years = -(-(term.months - 1) // 12)
    number = term.policies[1]
    book.set("Control", "B4", number)
    grid = term.policy_grid([measure.key for measure in measures], 1)
    last = col_name(len(measures) + 1)
    area = f"C{ANNUAL_HEAD + 1}:{last}{ANNUAL_HEAD + 1 + years}"
    shown = np.array(book.get_area("Annual", area), dtype=float)
    for j, measure in enumerate(measures):
        if measure.group == "flow":
            assert shown[:, j].sum() == pytest.approx(grid[j].sum(), rel=1e-9, abs=1e-9)
        else:
            ends = [min(12 * year, term.months - 1) for year in range(years + 1)]
            assert shown[:, j] == pytest.approx(grid[j][ends], rel=1e-9, abs=1e-9)
