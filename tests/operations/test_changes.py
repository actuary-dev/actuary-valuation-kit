"""The two conventions for a relative change, against hand-calculated answers."""

import math

import polars as pl
import pytest

from avk.api import CHANGE_METRICS, ComparisonError, compare_jobs
from avk.runs.operator.changes import (
    CHANGE_OVER_ABSOLUTE_BASE,
    CHANGE_OVER_SIGNED_BASE,
    change_pct,
    relative_change,
)
from avk.runs.operator.compare import ROW_SCHEMA, compare_frames

NAN = float("nan")

# base, value, change over |base|, change over base
QUADRANTS = [
    (200.0, 250.0, 0.25, 0.25),  # positive, grows
    (200.0, 150.0, -0.25, -0.25),  # positive, shrinks
    (-200.0, -150.0, 0.25, -0.25),  # negative, rises towards zero: +50 on a size of 200
    (-200.0, -250.0, -0.25, 0.25),  # negative, falls away from zero
    (-10.0, 5.0, 1.5, -1.5),  # rises through zero
    (10.0, -5.0, -1.5, -1.5),  # falls through zero
    (8.0, 0.0, -1.0, -1.0),  # to zero from above
    (-8.0, 0.0, 1.0, -1.0),  # to zero from below
    (0.0, 0.0, None, 0.0),  # nothing to nothing
    (0.0, 5.0, None, None),  # a change from zero has no size
    (0.0, -5.0, None, None),
    (-0.0, 3.0, None, None),
    (None, 1.0, None, None),
    (1.0, None, None, None),
    (NAN, 1.0, None, None),
    (1.0, NAN, None, None),
]


@pytest.mark.parametrize(("base", "value", "absolute", "signed"), QUADRANTS)
def test_every_sign_quadrant_and_zero_base(base, value, absolute, signed):
    assert relative_change(base, value, CHANGE_OVER_ABSOLUTE_BASE) == absolute
    assert relative_change(base, value, CHANGE_OVER_SIGNED_BASE) == signed


def test_the_absolute_metric_keeps_the_sign_of_the_change():
    for base, value, absolute, _ in QUADRANTS:
        if absolute is not None:
            assert math.copysign(1, absolute) == math.copysign(1, value - base)


@pytest.mark.parametrize(("base", "value", "absolute", "signed"), QUADRANTS[:13])
def test_the_impact_percentage_is_the_signed_ratio_times_100(base, value, absolute, signed):
    assert change_pct(base, value) == (None if signed is None else signed * 100)


def test_an_undefined_amount_stays_undefined_in_the_impact_percentage():
    assert math.isnan(change_pct(NAN, 1.0)) and math.isnan(change_pct(1.0, NAN))


def test_an_unknown_metric_is_refused_by_name():
    with pytest.raises(ValueError, match=CHANGE_OVER_SIGNED_BASE):
        relative_change(1.0, 2.0, "percent")
    with pytest.raises(ComparisonError, match="percent"):
        compare_frames({}, {}, change_metric="percent")
    # Refused before any job is read: this store does not exist.
    with pytest.raises(ComparisonError, match="Unknown change metric"):
        compare_jobs("no-job", store="no-store", change_metric="percent")


def test_the_public_definitions_name_both_metrics():
    assert set(CHANGE_METRICS) == {CHANGE_OVER_ABSOLUTE_BASE, CHANGE_OVER_SIGNED_BASE}
    for name, metric in CHANGE_METRICS.items():
        assert metric.id == name
        assert all((metric.label, metric.formula, metric.zero_base, metric.reading))


def frames(value: float) -> dict[str, pl.DataFrame]:
    return {"X": pl.DataFrame({"Projection_Step": [0, 1], "bel": [0.0, value], "nil": [0.0, 0.0]})}


def test_each_row_names_the_metric_its_relative_change_uses():
    default, _ = compare_frames(frames(-200.0), frames(-150.0))
    signed, _ = compare_frames(
        frames(-200.0), frames(-150.0), change_metric=CHANGE_OVER_SIGNED_BASE
    )
    assert default["Change_Metric"].unique().to_list() == [CHANGE_OVER_ABSOLUTE_BASE]
    assert signed["Change_Metric"].unique().to_list() == [CHANGE_OVER_SIGNED_BASE]
    assert default["Relative_Change"].to_list() == [0.25, None]
    assert signed["Relative_Change"].to_list() == [-0.25, 0.0]
    # The change itself, its sign and the statuses do not depend on the metric.
    for column in ("Base", "Shock", "Change", "Status"):
        assert default[column].to_list() == signed[column].to_list()
    assert default["Change"].to_list() == [50.0, 0.0]


def test_rows_of_one_sided_products_and_paths_name_the_metric_too():
    paths = pl.DataFrame({"Scenario": ["1", "2"], "Projection_Step": [1, 1], "bel": [4.0, 5.0]})
    both = {"Y": paths}
    rows, _ = compare_frames({**frames(1.0), **both}, both, change_metric=CHANGE_OVER_SIGNED_BASE)
    assert rows.height == 2 + 2  # two measures of X, missing in the shock; two paths of Y
    assert rows["Change_Metric"].to_list() == [CHANGE_OVER_SIGNED_BASE] * 4


def test_the_metric_is_the_last_column():
    assert list(ROW_SCHEMA)[-1] == "Change_Metric"  # earlier columns keep their places
