"""IFRS 17 projects several logical blocks per call and still measures them one by one.

The window only gives every thread a block to work on. Curves, measurement, capital and the
additions into the book's totals stay per block, so no window and no thread count changes a
byte of any file.
"""

import json
from functools import cache
from pathlib import Path

import pytest
from numba import get_num_threads, set_num_threads

import avk.runs.ifrs17 as ifrs17
import avk.runs.stress_capital as stress_capital
from avk.api import run
from avk.demo.generate import generate
from avk.model.emit.common import BLOCK

POLICIES = 2 * BLOCK + 52  # three blocks, the last partial


@pytest.fixture(scope="module")
def book(tmp_path_factory):
    @cache
    def folder(product: str) -> Path:
        path = tmp_path_factory.mktemp(product)
        generate(path, product, POLICIES, 209)
        return path

    return folder


@pytest.fixture(autouse=True)
def threads():
    previous = get_num_threads()
    yield
    set_num_threads(previous)


def settings(book: Path, kind: str) -> dict:
    config = json.loads((book / "measurement.json").read_text())
    config["Projection_Term"] = 12
    if kind in ("policy", "portfolio"):
        stresses = json.loads((book / "capital.json").read_text())["Stress_Set"]
        stresses["Settings"] |= {"Aggregation": kind, "Discount_Curve": "ifrs_current"}
        config["IFRS17"] |= {"RA_Method": "cost_of_capital", "Stress_Set": stresses}
        del config["IFRS17"]["RA_Ratio"]
    if kind == "detail":
        config |= {"Output_seriatim_cf_flag": 1, "Projection_Term": 3, "Batch_Size": 700}
    return config


def outputs(book: Path, config: dict, label: str, *, diagnostics: bool = False):
    file = book / f"{label}.json"
    file.write_text(json.dumps(config))
    folder = book / "out" / label
    dumps = book / "dumps" / label if diagnostics else None
    result = run(file, output=folder, diagnostics=dumps)
    found = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*.csv")}
    if dumps is not None:
        found |= {
            f"dumps/{p.relative_to(dumps).as_posix()}": p.read_bytes() for p in dumps.rglob("*.csv")
        }
    return result, found


@pytest.mark.parametrize(
    "product,kind",
    [
        ("TERM", "ratio"),
        ("TERM", "policy"),
        ("TERM", "portfolio"),
        ("TERM", "detail"),
        ("UNIT_LINKED", "ratio"),
    ],
)
def test_no_window_or_thread_count_changes_a_byte(book, monkeypatch, product, kind):
    folder = book(product)
    config = settings(folder, kind)
    expected = None
    trials = ((1, 1), (2, 4), (3, 4)) if product == "TERM" else ((1, 1), (3, 4))
    for blocks, count in trials:
        monkeypatch.setattr(ifrs17, "_blocks_per_call", lambda *_, blocks=blocks, **__: blocks)
        set_num_threads(min(count, get_num_threads()))
        _, files = outputs(
            folder, config, f"{kind}-{blocks}-{count}", diagnostics=kind in ("policy", "detail")
        )
        assert any(name.endswith("policy_output.csv") for name in files)
        assert expected is None or files.keys() == expected.keys()
        for name, content in files.items():
            assert expected is None or content == expected[name], (blocks, count, name)
        expected = expected or files


def test_a_window_projects_its_blocks_in_one_call(book, monkeypatch):
    folder = book("TERM")
    config = settings(folder, "ratio")
    counts = {}
    for blocks in (1, 2, 3):
        monkeypatch.setattr(ifrs17, "_blocks_per_call", lambda *_, blocks=blocks, **__: blocks)
        result, _ = outputs(folder, config, f"calls-{blocks}")
        counts[blocks] = result.timings["count_projections"]
        assert result.timings["count_projected_policies"] >= POLICIES
    # Recognition snapshots hold one issue month each, so only the whole book's calls change.
    assert counts[1] - counts[2] == 1 and counts[1] - counts[3] == 2


def test_the_window_shrinks_to_one_block_when_the_grids_are_large(monkeypatch):
    names = {f"grid {k}": f"column {k}" for k in range(20)}
    default = ifrs17._window_blocks(names, 372, None)
    assert default == min(get_num_threads(), stress_capital.CHUNK_BYTES // (20 * BLOCK * 372 * 8))
    monkeypatch.setattr(stress_capital, "CHUNK_BYTES", 1)
    assert ifrs17._window_blocks(names, 372, None) == 1


def test_output_totals_leave_the_window_its_blocks(book, monkeypatch):
    asked = []
    real = ifrs17._window_blocks
    monkeypatch.setattr(ifrs17, "_window_blocks", lambda n, *a: asked.append(len(n)) or real(n, *a))
    folder = book("TERM")
    outputs(folder, settings(folder, "ratio"), "totals")
    # A run projects about fifteen grids for each policy; its 85 output totals hold none.
    assert asked and max(asked) < 20


def test_scope_pin_keeps_the_checked_correlation(tmp_path):
    import polars as pl

    folder = tmp_path / "book"
    generate(folder, "TERM", 8, 209)
    config = settings(folder, "policy")
    config["Projection_Term"] = 3
    file = folder / "checked.json"
    file.write_text(json.dumps(config))
    normal = run(file, output=tmp_path / "normal")
    audit = json.loads((tmp_path / "normal" / "run_record.json").read_text())
    matrix = Path(config["IFRS17"]["Stress_Set"]["Correlation"]["CSV"])
    changed = False

    def replace_matrix(event):
        nonlocal changed
        if event["stage"] == "projecting" and not changed:
            correlation = pl.read_csv(matrix)
            correlation.with_columns(
                (pl.col("risk") == pl.col("other")).cast(pl.Float64).alias("value")
            ).write_csv(matrix)
            changed = True

    actual = run(
        file,
        output=tmp_path / "changed",
        expected_scope=audit["scope_digest"],
        progress=replace_matrix,
    )
    assert changed
    assert {p.relative_to(tmp_path / "changed"): p.read_bytes() for p in actual.files} == {
        p.relative_to(tmp_path / "normal"): p.read_bytes() for p in normal.files
    }
