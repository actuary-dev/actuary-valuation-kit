"""The percentages of `cases_impact.csv`: change over the signed base, bit for bit as before."""

import json
from types import SimpleNamespace

import numpy as np
import polars as pl

from avk.api import run
from avk.demo.generate import generate
from avk.runs.cases import IMPACT_CHANGE_METRIC, impact_rows, undefined_headlines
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


def _aggregate(path, headline):
    pl.DataFrame({"reserve_pp": [None, headline]}, schema={"reserve_pp": pl.Float64}).write_csv(
        path
    )


def test_an_undefined_headline_stays_blank_with_its_change(tmp_path):
    path = tmp_path / "aggregate.csv"
    factory = SimpleNamespace(code="X", case_impact_step=1, case_impact_metrics=("reserve_pp",))
    _aggregate(path, 40.0)
    _, defined = impact_rows(path, factory, "Base", None)
    _aggregate(path, None)
    rows, undefined = impact_rows(path, factory, "all die", defined)
    blank = {"reserve_pp": None, "reserve_pp_change": None, "reserve_pp_change_pct": None}
    assert rows == [{"Product": "X", "Case": "all die", **blank}]
    assert undefined_headlines(factory, "Base", defined) == []
    (note,) = undefined_headlines(factory, "all die", undefined)
    assert note.startswith("X, case all die: reserve_pp undefined at projection step 1")

    rows, _ = impact_rows(path, factory, "Base", None)
    assert rows == [{"Product": "X", "Case": "Base", **blank}]
    # A case can have a value where the base has none; there is still no change to show.
    _aggregate(path, 40.0)
    rows, _ = impact_rows(path, factory, "some live", undefined)
    assert rows == [{"Product": "X", "Case": "some live", **blank, "reserve_pp": 40.0}]


def test_a_shock_that_ends_every_life_completes_with_blank_headlines(tmp_path):
    path = generate(tmp_path, "TERM", 2, 209)
    settings = json.loads(path.read_text())
    settings["Projection_Term"] = 1
    shock = {"mortality": {"Additive": 1.0}}
    settings["Cases"] = [{"Name": "all die", "Shocks": shock}]
    path.write_text(json.dumps(settings))
    result = run(path)
    impact = pl.read_csv(next(f for f in result.files if f.name == "cases_impact.csv"))
    base, case = impact.filter(Case="Base"), impact.filter(Case="all die")
    reserve = "cashflows_gross_reserve_pp_reserving"
    assert base[reserve].null_count() == 0
    assert case.select(pl.col(f"^{reserve}.*$")).null_count().sum_horizontal().item() == 3
    assert any(n.startswith("TERM, case all die: ") and reserve in n for n in result.notes)
