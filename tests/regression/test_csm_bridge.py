"""Check the notebook's actual waterfalls against the saved Term roll-forward."""

import json
from math import fsum
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

from avk.api import with_column_names
from avk.testing.parity import VALUE_ABSOLUTE_FLOOR

ROOT = Path(__file__).resolve().parents[2]


def test_csm_waterfalls_reconcile_for_each_group_and_the_book(tmp_path, monkeypatch):
    go = pytest.importorskip("plotly.graph_objects")
    notebook = ROOT / "notebooks/rollforward.ipynb"
    cells = json.loads(notebook.read_text(encoding="utf-8"))["cells"]
    source = next(cell["source"] for cell in cells if cell["id"] == "rollforward-3")
    saved = ROOT / "tests/saved/demo/10000/TERM/rollforward/IFRS17_rollforward.parquet"
    book = with_column_names(pl.read_parquet(saved))
    path = tmp_path / "IFRS17_rollforward.csv"

    def execute(mode):
        assert mode == "rollforward"
        return SimpleNamespace(files=[path])

    # Capture Plotly's input without opening a browser. Include onerous groups and
    # both signs of held CSM, which an aggregate-only comparison could conceal.
    figures = []
    monkeypatch.setattr(go.Figure, "show", lambda fig: figures.append(fig))
    for rows in [book, *book.iter_slices(n_rows=1)]:
        rows.write_csv(path)
        figures.clear()
        exec("".join(source), {"go": go, "pl": pl, "execute": execute})
        for prefix, fig in zip(("csm", "ri_csm"), figures, strict=True):
            trace = fig.data[0]
            assert trace.measure == ("absolute",) + ("relative",) * 5 + ("total",)
            steps = ("opening", "new_business", "interest", "experience", "assumptions", "release")
            signed = [rows[f"{prefix}_{step}".upper()].sum() for step in steps]
            assert trace.y[:-1] == pytest.approx(signed, abs=VALUE_ABSOLUTE_FLOOR)
            closing = rows[f"{prefix}_closing".upper()].sum()
            # Plotly computes the final bar from the preceding movements.
            assert fsum(trace.y[:-1]) == pytest.approx(closing, abs=VALUE_ABSOLUTE_FLOOR)
