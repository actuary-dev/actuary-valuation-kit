"""One acceptance or rejection per cell of the IMMEDIATE_ANNUITY capability matrix."""

import json
import subprocess
import sys

import polars as pl
import pytest

from avk.api import ConfigError, capabilities, check, run
from avk.products.capabilities import RUN_MODES

from .conftest import CODE, outputs

LAYERS = {"reserving": "reserving", "be": "BE"}
SUPPORTED = {"Valuation", "Cases"}
CELLS = [(mode, basis) for mode in RUN_MODES for basis in LAYERS]
REJECTED = {
    "StressCapital": {"Run_Type": "StressCapital", "Stress_Set": "stress-source.yaml"},
    "IFRS17": {"Run_Type": "IFRS17", "IFRS17": {"Reporting_Months": 6}},
    "IFRS17 roll-forward": {
        "Run_Type": "IFRS17",
        "IFRS17": {"Reporting_Months": 6, "Roll_Forward": {"Opening": {}}},
    },
}


def test_public_matrix_lists_every_cell():
    table = capabilities().filter(pl.col("Product") == CODE)
    assert table.height == len(CELLS)
    for mode, basis in CELLS:
        cell = table.filter((pl.col("Run_Mode") == mode) & (pl.col("Basis") == basis))
        assert cell["Supported"].to_list() == [mode in SUPPORTED]
    # Products without a declaration keep their own run-type checks.
    assert capabilities().filter(pl.col("Product") == "TERM")["Supported"].is_null().all()


def test_cli_prints_the_matrix():
    result = subprocess.run(
        [sys.executable, "-c", "from avk.cli import main; raise SystemExit(main())"]
        + ["capabilities", CODE],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "Valuation            reserving yes, be yes" in result.stdout
    assert "StressCapital        reserving no, be no" in result.stdout


@pytest.mark.parametrize(("mode", "basis"), [c for c in CELLS if c[0] == "Valuation"])
def test_valuation_reports_the_basis(book, mode, basis):
    run(book.config)
    aggregate, seriatim = outputs(book.folder)
    layer = LAYERS[basis]
    reserve = aggregate[f"CASHFLOWS_RESERVE_{layer}".upper()][0]
    assert reserve > 0
    assert seriatim[f"CASHFLOWS_RESERVE_{layer}".upper()].sum() == pytest.approx(reserve, rel=1e-12)
    assert aggregate[f"CASHFLOWS_PAYMENTS_{layer}".upper()][0] == 0.0


@pytest.mark.parametrize(("mode", "basis"), [c for c in CELLS if c[0] == "Cases"])
@pytest.mark.parametrize("run_type", ["Valuation", "Sensitivities"])
def test_cases_report_the_basis(book, mode, basis, run_type):
    cases = json.loads((book.folder / "cases.json").read_text())
    path = book.run_file("cases", Run_Type=run_type, Cases=cases["Cases"])
    result = run(path)
    impact = pl.read_csv(next(p for p in result.files if p.name == "cases_impact.csv"))
    metric = f"CASHFLOWS_RESERVE_{LAYERS[basis]}".upper()
    assert impact["Case"].to_list() == ["Base", "mortality decrease", "interest down"]
    # Lighter mortality and lower interest both raise the annuity reserve.
    assert (impact[f"{metric}_CHANGE"][1:] > 0).all()
    base = pl.read_csv(book.folder / "output/cases/IMMEDIATE_ANNUITY_Base_aggregate_output.csv")
    assert impact[metric][0] == base[metric][0]


@pytest.mark.parametrize(("mode", "basis"), [c for c in CELLS if c[0] not in SUPPORTED])
def test_unsupported_mode_fails_in_preflight(book, mode, basis):
    """Rejected before any input is read: the policy table does not even exist."""
    (book.folder / "policies.csv").unlink()
    path = book.run_file("rejected", **REJECTED[mode])
    with pytest.raises(ConfigError, match=f"{CODE} does not support {mode}; it supports"):
        check(path)
    with pytest.raises(ConfigError, match=f"does not support {mode}"):
        run(path)
    record = json.loads((book.folder / "output/rejected/run_record.json").read_text())
    assert record["status"] == "failed"
    assert not (book.folder / f"output/rejected/{CODE}_Base_aggregate_output.csv").exists()
