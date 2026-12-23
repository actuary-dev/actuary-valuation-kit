"""The comparison rules on small invented frames, against hand-calculated answers."""

import math
from dataclasses import replace

import polars as pl
import pytest

from avk.api import ComparisonError
from avk.runs.operator.compare import Side, _differences, compare_frames

# A hand-made dictionary: one flow, one stock and a book ratio whose numerator is exported.
DICTIONARY = {
    ("X", "premiums"): {"Kind": "flow", "Units": "currency", "Source": "premiums"},
    ("X", "reserve"): {"Kind": "closing stock", "Units": "currency"},
    ("X", "reserve_pp"): {
        "Kind": "book ratio",
        "Units": "currency per life",
        "Numerator_Output": "reserve",
        "Ratio_Sign": 1.0,
    },
    ("X", "bel_pp"): {
        "Kind": "book ratio",
        "Numerator_Output": "bel",
        "Ratio_Sign": -1.0,
    },
    ("X", "ratio_alone"): {"Kind": "book ratio", "Numerator_Output": None, "Ratio_Sign": 1.0},
}


def frame(step1: dict[str, float], *, steps: int = 3) -> pl.DataFrame:
    """An aggregate file: every measure is zero except at step 1."""
    data: dict[str, list[float] | list[int]] = {"Projection_Step": list(range(steps))}
    for name, value in step1.items():
        data[name] = [0.0, value, *([0.0] * (steps - 2))]
    return pl.DataFrame(data)


BASE = {
    "premiums": 100.0,
    "zero_base": 0.0,
    "both_zero": 0.0,
    "negative": -200.0,
    "flips": -10.0,
    "undefined": float("nan"),
    "only_base": 7.0,
    "reserve": 800.0,
    "reserve_pp": 200.0,  # 800 over 4 lives
    "bel": 600.0,
    "bel_pp": -200.0,  # -1 x 600 over 3 lives
    "ratio_alone": 5.0,
}
SHOCK = {
    "premiums": 110.0,
    "zero_base": 5.0,
    "both_zero": 0.0,
    "negative": -150.0,
    "flips": 5.0,
    "undefined": 1.0,
    "only_shock": 3.0,
    "reserve": 900.0,
    "reserve_pp": 300.0,  # 900 over 3 lives
    "bel": 600.0,
    "bel_pp": -300.0,  # -1 x 600 over 2 lives
    "ratio_alone": 6.0,
}


@pytest.fixture
def rows() -> dict[str, dict]:
    table, warnings = compare_frames(
        {"X": frame(BASE)}, {"X": frame(SHOCK)}, step=1, dictionary=DICTIONARY
    )
    assert warnings == ()
    return {row["Measure"]: row for row in table.iter_rows(named=True)}


def test_additive_change_and_relative_change(rows):
    premiums = rows["premiums"]
    assert (premiums["Base"], premiums["Shock"], premiums["Change"]) == (100.0, 110.0, 10.0)
    assert premiums["Relative_Change"] == pytest.approx(0.10, rel=1e-12)
    assert premiums["Status"] == "ok" and premiums["Kind"] == "flow"


def test_zero_baseline_has_no_relative_change(rows):
    assert rows["zero_base"]["Change"] == 5.0
    assert rows["zero_base"]["Relative_Change"] is None
    assert rows["zero_base"]["Status"] == "zero baseline"
    assert rows["both_zero"]["Change"] == 0.0
    assert rows["both_zero"]["Relative_Change"] is None
    assert rows["both_zero"]["Status"] == "both zero"


def test_negative_values_use_the_size_of_the_base(rows):
    # -200 to -150 is an increase of 50, a quarter of the base's size: +25%, not -25%.
    negative = rows["negative"]
    assert negative["Change"] == 50.0
    assert negative["Relative_Change"] == pytest.approx(0.25, rel=1e-12)
    assert negative["Status"] == "ok"
    flips = rows["flips"]
    assert flips["Change"] == 15.0 and flips["Relative_Change"] == pytest.approx(1.5)
    assert flips["Status"] == "sign change"


def test_missing_and_undefined_measures(rows):
    assert rows["only_base"]["Status"] == "missing in shock"
    assert rows["only_base"]["Shock"] is None and rows["only_base"]["Change"] is None
    assert rows["only_shock"]["Status"] == "missing in base"
    assert rows["only_shock"]["Base"] is None
    undefined = rows["undefined"]
    assert math.isnan(undefined["Base"]) and undefined["Change"] is None
    assert undefined["Status"] == "undefined value"


def test_book_ratio_compares_numerator_and_denominator(rows):
    reserve_pp = rows["reserve_pp"]
    # Independently: 800 / 4 = 200 and 900 / 3 = 300. The numerator effect holds the new
    # denominator: (900 - 800) / 3; the denominator effect is 800 x (1/3 - 1/4).
    assert reserve_pp["Base_Numerator"] == 800.0 and reserve_pp["Shock_Numerator"] == 900.0
    assert reserve_pp["Base_Denominator"] == pytest.approx(4.0, rel=1e-12)
    assert reserve_pp["Shock_Denominator"] == pytest.approx(3.0, rel=1e-12)
    assert reserve_pp["Numerator_Effect"] == pytest.approx(100.0 / 3.0, rel=1e-12)
    assert reserve_pp["Denominator_Effect"] == pytest.approx(800.0 / 3.0 - 200.0, rel=1e-12)
    total = reserve_pp["Numerator_Effect"] + reserve_pp["Denominator_Effect"]
    assert total == pytest.approx(reserve_pp["Change"], rel=1e-12)
    assert reserve_pp["Status"] == "ratio: not additive"


def test_negative_numerator_sign(rows):
    # bel_pp = -1 x bel / lives: 600 over 3 then over 2 lives; the numerator is unchanged.
    bel_pp = rows["bel_pp"]
    assert bel_pp["Base_Denominator"] == pytest.approx(3.0, rel=1e-12)
    assert bel_pp["Shock_Denominator"] == pytest.approx(2.0, rel=1e-12)
    assert bel_pp["Numerator_Effect"] == pytest.approx(0.0, abs=1e-12)
    assert bel_pp["Denominator_Effect"] == pytest.approx(-100.0, rel=1e-12)


def test_ratio_without_exported_parts_is_flagged(rows):
    status = rows["ratio_alone"]["Status"]
    assert status == "ratio: not additive; numerator and denominator not in the outputs"
    assert rows["ratio_alone"]["Base_Denominator"] is None


def test_step_zero_warns_and_bad_steps_fail():
    _, warnings = compare_frames({"X": frame(BASE)}, {"X": frame(SHOCK)}, step=0)
    assert warnings == (
        "step 0 is the internal valuation instant; step 1 is the valuation-date row",
    )
    with pytest.raises(ComparisonError, match="beyond the horizon"):
        compare_frames({"X": frame(BASE)}, {"X": frame(SHOCK)}, step=3)
    with pytest.raises(ComparisonError, match="never negative"):
        compare_frames({"X": frame(BASE)}, {"X": frame(SHOCK)}, step=-1)


def test_a_product_on_one_side_only():
    table, warnings = compare_frames(
        {"X": frame(BASE)}, {"X": frame(SHOCK), "Y": frame({"premiums": 1.0})}, step=1
    )
    assert warnings == ("Y is only in the shock",)
    only = table.filter(pl.col("Product") == "Y")
    assert only["Status"].to_list() == ["missing in base"]


def test_scenario_paths_are_compared_path_by_path():
    def paths(values: dict[str, float]) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "Scenario": ["p1", "p1", "p2", "p2"],
                "Projection_Step": [0, 1, 0, 1],
                "premiums": [0.0, values["p1"], 0.0, values["p2"]],
            }
        )

    table, _ = compare_frames(
        {"X": paths({"p1": 10.0, "p2": 20.0})},
        {"X": paths({"p1": 11.0, "p2": 18.0})},
        step=1,
        measures=["premiums"],
    )
    assert table.select("Path", "Change").rows() == [("p1", 1.0), ("p2", -2.0)]


def test_what_two_jobs_did_not_have_in_common_is_named():
    side = Side("j1", "Base", "MCEV", "2026-01-31", "1.0", {"X": "k1"}, "d", engine_source="s1")
    assert _differences(side, side) == []
    assert _differences(side, replace(side, engine_source=None)) == []  # an older job
    assert _differences(side, replace(side, engine_source="s2")) == [
        "the two jobs ran the same engine version from different source"
    ]
    other = replace(side, engine_version="1.1", engine_source="s2", valuation_date="2026-02-28")
    assert _differences(side, replace(other, kernel_identities={"X": "k2"})) == [
        "X: the two jobs ran different formulas (kernel identity)",
        "the two jobs ran different engine versions",
        "valuation dates differ: 2026-01-31 and 2026-02-28",
    ]
