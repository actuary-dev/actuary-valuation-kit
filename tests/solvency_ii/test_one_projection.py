"""Compare every year with a fresh projection starting the change in that year."""

import json
from dataclasses import replace

import numba
import numpy as np
import polars as pl
import pytest
from conftest import POLICIES
from projected import Projection, changes

from avk.runs.solvency_ii_life import ONCE, run_off

DEATHS = {"mortality", "longevity", "catastrophe"}
LAPSES = {"lapse_up", "lapse_down"}
BOTH = {"TERM", "CREDIT_LIFE", "ACCIDENTAL_DEATH_RIDER", "NONPAR_SAVINGS", "UNIVERSAL_LIFE"}
PAGE = {
    **dict.fromkeys(BOTH, DEATHS | LAPSES | {"expense"}),
    **dict.fromkeys(
        ("CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER", "UNIT_LINKED"), DEATHS | {"expense"}
    ),
    "DEFERRED_ANNUITY": LAPSES | {"expense"},
    "IMMEDIATE_ANNUITY": {"expense"},
}


def test_table_on_the_page():
    assert {p: set(names) for p, names in ONCE.items()} == PAGE


def calculate(book, spots, once, size=8192):
    config = book.report.config.model_copy(update={"batch_size": size})
    return run_off(
        replace(book.report, config=config),
        book.factory,
        book.kernel,
        spots,
        book.parameters,
        years=config.projection_term,
        once=once,
    )


def compare(slow, fast, names):
    floor = 1e-12 * np.abs(slow.exposures["best_estimate"]).max()
    differences = []
    for side in ("net", "gross"):
        for name in sorted(names):
            expected = getattr(slow, side)[name]
            actual = getattr(fast, side)[name]
            tolerance = np.maximum(floor, 1e-9 * np.abs(expected))
            for y in np.flatnonzero(~(np.abs(actual - expected) <= tolerance)):
                differences.append(f"{side} {name} year {y}: {expected[y]} vs {actual[y]}")
    assert not differences, "\n".join(differences)


@pytest.mark.parametrize("product", ONCE)
def test_every_year(run_file, curve, product):
    spots = pl.read_csv(curve)["rate"].to_numpy()
    book = Projection(run_file(product, "annual", Capital={}), spots)
    assert book.policies == POLICIES == 24
    slow = calculate(book, spots, ())
    compare(slow, calculate(book, spots, None), PAGE[product])
    assert any((slow.net[name][10:] > 0).any() for name in PAGE[product])


def changed_inputs(config, changes):
    """The run file with other columns in some of its input files."""
    raw = json.loads(config.read_text())
    for key, columns in changes.items():
        source = raw["Inputs"]["Replace"][key]
        data = pl.read_csv(source["Path"], infer_schema_length=None)
        source["Path"] = str(config.with_name(f"{config.stem}_{key}.csv"))
        data.with_columns(**columns).write_csv(source["Path"])
    config.write_text(json.dumps(raw))
    return config


def test_no_survivors_of_lapse_up(run_file, curve):
    policies = {
        "Policy Start Date": pl.lit("2025-02-01"),
        "Premium Frequency": 1,
        "Policy Term (Years)": 15,
        "Premium Payment Term": 15,
    }
    config = changed_inputs(
        run_file("TERM", "exhausted", Capital={}),
        {"lapse_rates_term": {"value": pl.lit(2 / 3)}, "policies_term": policies},
    )
    spots = pl.read_csv(curve)["rate"].to_numpy()
    book = Projection(config, spots)
    shocked = book.grid(changes("TERM", book.months)["up"])
    assert not shocked["lives_end"][:, 12:].any()
    assert book.base["lives_end"][:, 12].any()
    slow = calculate(book, spots, ())
    assert slow.net["lapse_up"][1] > 0
    compare(slow, calculate(book, spots, None), PAGE["TERM"])


@pytest.mark.parametrize("product", ["CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER"])
def test_claims_that_outlive_the_cover(run_file, curve, product):
    """Everybody lapses in the fourth policy year, and the claimants keep their waiver. Dear
    premiums, so that deaths before that lapse cost the insurer money."""
    config = run_file(product, "claims", Capital={})
    policies = next(
        key
        for key in json.loads(config.read_text())["Inputs"]["Replace"]
        if key.startswith("policies")
    )
    everybody = pl.when(pl.col("year") >= 4).then(1.0).otherwise(pl.col("value"))
    start = {
        "Policy Start Date": pl.lit("2025-11-01"),
        "Rider Premium": pl.col("Rider Premium") * 10,
        "Premium Frequency": 12,
        "Policy Term (Years)": 15,
        "Premium Payment Term": 15,
    }
    config = changed_inputs(config, {"lapse_rates_term": {"value": everybody}, policies: start})
    spots = pl.read_csv(curve)["rate"].to_numpy()
    book = Projection(config, spots)
    values = np.array([book.values(book.base, month) for month in (12, 24, 36)])[..., 0]
    lives = book.base["lives_end"][:, [12, 24, 36]].T
    ended = (lives[:-1] > 0) & (lives[1:] == 0) & (np.abs(values[1:]) > 1e-3)
    assert ended.any()
    slow = calculate(book, spots, ())
    assert slow.net["catastrophe"][2] > 0
    compare(slow, calculate(book, spots, None), PAGE[product])


def test_batches_and_threads(run_file, curve):
    spots = pl.read_csv(curve)["rate"].to_numpy()
    book = Projection(run_file("TERM", "batches", Capital={}), spots)
    previous = numba.get_num_threads()
    try:
        numba.set_num_threads(1)
        reference = calculate(book, spots, None)
        for threads, size in ((1, 7), (2, 7), (2, 8192)):
            numba.set_num_threads(threads)
            result = calculate(book, spots, None, size)
            for part in ("net", "gross", "exposures"):
                for name, values in getattr(reference, part).items():
                    np.testing.assert_array_equal(getattr(result, part)[name], values)
    finally:
        numba.set_num_threads(previous)
