"""Participating public formats: the calendar-key reader and every table's format."""

import numpy as np
import polars as pl
import pytest

from avk.inputs.formats import FormatSpec, read
from avk.inputs.registry import BUILTIN_FORMATS
from avk.model.data import Axis
from avk.products.participating import bindings
from avk.runtime.errors import InputError

RULE = Axis("binding", "int", 0, 0, "clamp", "clamp", (), None)


def spec(columns, name="t"):
    return FormatSpec(name, {"path": name}, (RULE,), columns, "PARTICIPATING", 12, "mixed")


def calendar_frame():
    return pl.DataFrame(
        {
            "year": [2001, 2000, 2001, 2000, 2000, 2001, 2000, 2001],
            "key": [1, 1, 0, 0, 0, 0, 1, 1],
            "field": ["rate", "rate", "rate", "rate", "other", "other", "other", "other"],
            "value": [0.04, 0.045, 0.035, 0.03, 9.0, 9.0, 9.0, 9.0],
        }
    )


def test_calendar_key_round_trips():
    table = read("avk_calendar_key_v1", calendar_frame(), spec(("rate",)))
    year, key = table.axes
    assert (year.name, year.kind, year.start, year.size) == ("calendar_year", "int", 2000, 2)
    assert (year.below, year.above) == ("clamp", "clamp")
    assert key.name == "key" and key.keys == (0, 1)
    np.testing.assert_array_equal(table.values, [[0.03, 0.045], [0.035, 0.04]])


def replace_value(frame, column, index, value):
    values = frame[column].to_list()
    values[index] = value
    return frame.with_columns(pl.Series(column, values))


@pytest.mark.parametrize(
    ("frame", "fragment"),
    [
        (
            calendar_frame().with_columns(pl.col("year").replace(2001, 2003)),
            "consecutive integers",
        ),
        (calendar_frame().slice(1), "missing year/key combination"),
        (replace_value(calendar_frame(), "key", 0, -1), "nonnegative integer"),
        (replace_value(calendar_frame(), "value", 0, float("nan")), "finite"),
        (calendar_frame().with_columns(pl.lit(True).alias("value")), "Boolean"),
        (pl.concat([calendar_frame(), calendar_frame().head(1)]), "duplicate keys"),
        (calendar_frame().drop("key"), "require exactly"),
    ],
)
def test_calendar_key_rejects(frame, fragment):
    with pytest.raises(InputError) as info:
        read("avk_calendar_key_v1", frame, spec(("rate",)))
    assert fragment in str(info.value)


def test_calendar_key_selects_one_field():
    with pytest.raises(InputError, match="exactly one field"):
        read("avk_calendar_key_v1", calendar_frame(), spec(("rate", "other")))


def test_every_participating_table_has_a_format():
    expected = {
        "par_variants": "avk_ul_keyed_v1",
        "par_bonus_rates": "avk_ul_keyed_v1",
        "par_regulation": "avk_ul_keyed_v1",
        "par_fund_mix": "avk_ul_keyed_v1",
        "par_bonus_scales": "avk_ul_year_key_v1",
        "par_gsv_scales": "avk_ul_year_key_v1",
        "par_declared_rates": "avk_calendar_key_v1",
        "par_fund_curves": "avk_curves_v1",
        "par_spot_rates": "avk_curves_v1",
        "lapse_rates_par": "avk_lapse_v1",
        "commissions_par": "avk_commission_v1",
    }
    assert set(expected) == set(bindings.TABLES)
    assert {name: BUILTIN_FORMATS[name] for name in expected} == expected
