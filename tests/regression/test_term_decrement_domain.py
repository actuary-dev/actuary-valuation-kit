"""S02 · F02: TERM decrement probabilities are validated after margins and shocks.

The lapse table is a probability, but the reserving basis loads it by (1 + MAD) after the
clip to 1. Annual lapse 0.95 with prudent_margin_lapse +0.20 gave 1.14: the lapses then
exceeded the survivors of death and the closing lives were silently floored at zero (and a
monthly premium took a fractional power of a negative number). No undocumented cap is
imposed: a final probability outside [0, 1] on any basis, after margins and after every
case or stress shock, is rejected before projection, naming the basis, the table cell and
the remedy. The rule follows reachability: a table cell no policy of the book can reach
inside the projection does not block it. Exactly 1 is a valid probability.
"""

import json

import numpy as np
import polars as pl
import pytest

from avk.api import ConfigError, InputError, check, preflight, run
from avk.demo.generate import generate


def _book(tmp_path, *, lapse=None, margins=None, rows=2, start=None, channel=None, cases=None):
    path = generate(tmp_path, "TERM", rows, 209)
    cfg = json.loads(path.read_text())
    locations = cfg["Inputs"]["Replace"]
    if lapse is not None:
        table = pl.read_csv(locations["lapse_rates_term"]["Path"])
        table.with_columns(lapse(table).alias("value")).write_csv(
            locations["lapse_rates_term"]["Path"]
        )
    for name, value in (margins or {}).items():
        file = locations["product_parameters"]["Path"]
        params = pl.read_csv(file)
        params.with_columns(
            pl.when((pl.col("parameter") == name) & (pl.col("product") == "TERM"))
            .then(pl.lit(value))
            .otherwise(pl.col("value"))
            .alias("value")
        ).write_csv(file)
    book = tmp_path / "policies.csv"
    frame = pl.read_csv(book, infer_schema_length=0)
    if start is not None:
        frame = frame.with_columns(pl.lit(start).alias("Policy Start Date"))
    if channel is not None:
        frame = frame.with_columns(pl.lit(str(channel)).alias("Distribution Channel"))
    frame.write_csv(book)
    if cases is not None:
        cfg["Cases"] = cases
    cfg["Projection_Term"] = 3
    path.write_text(json.dumps(cfg))
    return path


def _flat(value):
    return lambda table: pl.lit(value)


def _rejected(path, kind=InputError) -> str:
    with pytest.raises(kind) as caught:
        check(path)
    return str(caught.value)


def test_margin_pushing_lapse_above_one_is_rejected(tmp_path):
    path = _book(tmp_path, lapse=_flat(0.95), margins={"prudent_margin_lapse": 0.2})
    message = _rejected(path)
    assert "TERM: reserving lapse probability exceeds 1 after margins and shocks" in message
    assert "largest 1.14" in message
    assert "lapse_rates_term 0.95" in message and "prudent_margin_lapse 0.2" in message
    assert "not capped" in message
    # The best-estimate basis carries no margin and is not named.
    assert " be lapse" not in message
    [failed] = preflight(path)
    assert not failed.ok and "exceeds 1 after margins" in failed.message
    with pytest.raises(InputError, match="exceeds 1 after margins"):
        run(path)


def test_exactly_one_is_a_probability_and_lives_are_conserved(tmp_path):
    path = _book(tmp_path, lapse=_flat(0.5), margins={"prudent_margin_lapse": 1.0})
    check(path)
    run(path)
    table = pl.read_csv(tmp_path / "output/valuation/TERM_Base_aggregate_output.csv")
    for basis in ("reserving", "BE"):
        begin, deaths, lapses, maturities, end = (
            table[f"decrements_{name}_{basis}"].to_numpy()
            for name in ("lives_so_begin", "deaths", "lapses", "maturities", "lives_so_end")
        )
        for column in (begin, deaths, lapses, maturities, end):
            assert np.isfinite(column).all()
            assert (column >= 0).all()
        np.testing.assert_allclose(deaths + lapses + maturities + end, begin, rtol=1e-12)
        assert (lapses <= begin - deaths + 1e-15).all()
    # Every reserving life lapses at the first lapse test; best estimate keeps half.
    assert table["decrements_lives_so_end_reserving"].to_numpy()[-1] == 0.0
    assert table["decrements_lives_so_end_BE"].to_numpy()[-1] > 0.0


def test_just_above_one_is_rejected(tmp_path):
    path = _book(tmp_path, lapse=_flat(0.5), margins={"prudent_margin_lapse": 1.000001})
    assert "lapse probability exceeds 1" in _rejected(path)


def test_negative_lapse_after_margin_is_rejected(tmp_path):
    path = _book(tmp_path, margins={"prudent_margin_lapse": -1.5})
    assert "TERM: reserving lapse probability is below 0" in _rejected(path)


def test_negative_mortality_after_margin_is_rejected(tmp_path):
    path = _book(tmp_path, margins={"prudent_margin_mortality": -1.5})
    assert "TERM: reserving mortality probability is below 0" in _rejected(path)


def test_negative_loading_is_already_rejected_by_the_table_gate(tmp_path):
    """EMR multiplies the mortality probability; the band table already refuses it."""
    path = _book(tmp_path)
    cfg = json.loads(path.read_text())
    file = cfg["Inputs"]["Replace"]["mortality_loadings_term"]["Path"]
    pl.read_csv(file).with_columns(pl.lit(-1.0).alias("value")).write_csv(file)
    assert "mortality_loadings_term: invalid loading bands" in _rejected(path)


def test_case_shock_is_checked_with_the_margin(tmp_path):
    shocked = [{"Name": "lapse up", "Shocks": {"lapse": {"Multiplicative": 1.5}}}]
    # 0.7 x 1.5 clips to 1, then the demo margin -10% gives 0.9: valid.
    check(_book(tmp_path / "a", lapse=_flat(0.7), cases=shocked))
    # With +5% the base is 0.735 but the shocked case reaches 1.05.
    path = _book(
        tmp_path / "b", lapse=_flat(0.7), margins={"prudent_margin_lapse": 0.05}, cases=shocked
    )
    message = _rejected(path, ConfigError)
    assert message.startswith("lapse up: TERM: reserving lapse probability exceeds 1")
    assert "lapse multiplier 1.5" in message


def test_unreachable_channel_does_not_block(tmp_path):
    high = lambda table: pl.when(pl.col("channel") == 1).then(0.95).otherwise(pl.col("value"))  # noqa: E731
    margins = {"prudent_margin_lapse": 0.2}
    check(_book(tmp_path / "a", lapse=high, margins=margins, channel=0))
    message = _rejected(_book(tmp_path / "b", lapse=high, margins=margins, channel=1))
    assert "channel 1" in message


def test_unreachable_policy_year_does_not_block(tmp_path):
    first = lambda table: pl.when(pl.col("year") == 1).then(0.95).otherwise(pl.col("value"))  # noqa: E731
    margins = {"prudent_margin_lapse": 0.2}
    # In force since 2020: policy years 6 to 9 inside a 3-year projection.
    check(_book(tmp_path / "a", lapse=first, margins=margins, start="2020-01-01"))
    # A new policy is in policy year 1 within the projection.
    message = _rejected(_book(tmp_path / "b", lapse=first, margins=margins, start="2026-02-01"))
    assert "policy year 1" in message
