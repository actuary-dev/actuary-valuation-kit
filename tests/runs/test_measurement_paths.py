"""IFRS 17 measurement paths: detail on and off, snapshot reuse and movement reconciliation.

Each optimisation must leave every written table unchanged: the closing case, every
intermediate case of a roll-forward and the movements.
"""

import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import avk.runs.ifrs17 as ifrs17
from avk.api import run
from avk.demo.generate import generate
from avk.model.measures.ifrs17_rollforward import MOVEMENT_STEPS
from avk.runs.measurement import movement_residuals

BALANCES = ("csm", "loss_component", "ri_csm", "loss_recovery_component")


@pytest.fixture(scope="module")
def book(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("measurement-paths")
    generate(folder, "TERM", 300, 209)
    return folder


def _run(book: Path, mode: str, label: str, **updates: object):
    cfg = json.loads((book / f"{mode}.json").read_text())
    cfg["Output_path"] = str(book / "output" / f"{mode}-{label}")
    cfg.update(updates)
    path = book / f"{mode}-{label}.json"
    path.write_text(json.dumps(cfg))
    result = run(path)
    folder = Path(cfg["Output_path"])
    return result, {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*.csv")}


@pytest.mark.parametrize("mode", ["measurement", "rollforward"])
def test_monthly_detail_on_and_off_give_the_same_tables(book, mode):
    lean, lean_files = _run(book, mode, "lean", Output_seriatim_cf_flag=0)
    detail, detail_files = _run(book, mode, "detail", Output_seriatim_cf_flag=1)
    # Without detail the kernel computes only what the run writes.
    assert lean.kernels["TERM"] != detail.kernels["TERM"]
    record = json.loads((book / "output" / f"{mode}-lean" / "run_record.json").read_text())
    (declared,) = record["measurements"]
    assert declared["framework"] == "IFRS 17 GMM"
    assert declared["group_keys"] == ["portfolio", "cohort", "profitability"]
    assert declared["scenarios"] and declared["as_of"] == record["settings"]["Valuation_Date"]
    monthly = {name for name in detail_files if name.endswith("TERM_Base_output.csv")}
    assert monthly and not monthly & lean_files.keys()
    assert lean_files.keys() == detail_files.keys() - monthly
    for name, content in lean_files.items():
        assert content == detail_files[name], name


def test_reuse_and_issue_month_snapshots_change_no_case(book, monkeypatch):
    fast, fast_files = _run(book, "rollforward", "fast")
    monkeypatch.setattr(ifrs17, "REUSE_SNAPSHOTS", False)
    monkeypatch.setattr(ifrs17, "ISSUE_MONTH_SNAPSHOTS", False)
    full, full_files = _run(book, "rollforward", "full")
    assert fast.timings["count_reused_snapshots"] == 1
    assert full.timings["count_reused_snapshots"] == 0
    assert fast.timings["count_projected_policies"] < full.timings["count_projected_policies"]
    # Every case (Opening, Prior assumptions, closing) and the movements, byte for byte.
    assert {name.split("/")[0] for name in fast_files} >= {"Opening", "Prior assumptions"}
    assert fast_files.keys() == full_files.keys()
    for name, content in fast_files.items():
        assert content == full_files[name], name


def test_rollforward_movements_reconcile_for_every_group_and_the_total(book):
    _, files = _run(book, "rollforward", "movements")
    table = pl.read_csv(files["IFRS17_rollforward.csv"])
    assert table.height >= 2
    values = {column.lower(): table[column].to_numpy() for column in table.columns}
    for balance, residual in movement_residuals(values, BALANCES).items():
        scale = np.abs(values[f"{balance}_opening"]).max() + 1.0
        np.testing.assert_allclose(residual, 0.0, atol=1e-9 * scale, err_msg=balance)
    total = {
        f"{balance}_{step}": np.array([values[f"{balance}_{step}"].sum()])
        for balance in BALANCES
        for step in MOVEMENT_STEPS
    }
    for balance, residual in movement_residuals(total, BALANCES).items():
        scale = abs(total[f"{balance}_opening"][0]) + 1.0
        np.testing.assert_allclose(residual, 0.0, atol=1e-9 * scale, err_msg=balance)
