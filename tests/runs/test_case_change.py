"""The percentages of `cases_impact.csv`: change over the signed base, bit for bit as before."""

from types import SimpleNamespace

import numpy as np
import polars as pl

from avk.runs.cases import IMPACT_CHANGE_METRIC, impact_rows
from avk.runs.operator.changes import CHANGE_OVER_SIGNED_BASE, change_pct


def test_impact_percentages_divide_by_the_signed_base(tmp_path):
    path = tmp_path / "aggregate.csv"
    factory = SimpleNamespace(code="X", case_impact_step=1, case_impact_metrics=("bel", "nil"))
    pl.DataFrame({"bel": [0.0, -200.0], "nil": [9.0, 0.0]}).write_csv(path)
    _, baseline = impact_rows(path, factory, "Base", None)
    pl.DataFrame({"bel": [0.0, -150.0], "nil": [9.0, 0.0]}).write_csv(path)
    rows, _ = impact_rows(path, factory, "up", baseline)
    assert rows == [
        {
            "Product": "X",
            "Case": "up",
            "bel": -150.0,
            "bel_change": 50.0,
            "bel_change_pct": -25.0,  # the liability shrank by a quarter; its value rose by 50
            "nil": 0.0,
            "nil_change": 0.0,
            "nil_change_pct": 0.0,
        }
    ]
    assert IMPACT_CHANGE_METRIC == CHANGE_OVER_SIGNED_BASE


def test_the_shared_percentage_keeps_every_bit_of_the_published_files():
    rng = np.random.default_rng(11)
    pairs = rng.normal(scale=1e7, size=(500, 2)).tolist()
    pairs += [[-3.0, -3.0], [0.0, 0.0], [-0.0, 0.0], [0.0, 2.0], [1e-300, 1e300]]
    for base, value in pairs:
        # The expression the files were written with, in its order of operations.
        before = (value - base) / base * 100 if base else (0.0 if value == 0 else None)
        after = change_pct(base, value)
        assert (before is None and after is None) or np.float64(before).tobytes() == np.float64(
            after
        ).tobytes()
