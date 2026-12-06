"""Supplied scenario values are numbers in each variable's valid range, checked before projection.

Every built-in scenario variable is a monthly rate or return that the model applies as
`1 + value`, so a value of -1 or less would divide by zero or reverse a fund. Preflight
and run read the file through the same check, so they agree.
"""

import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from avk.api import InputError, check, preflight, run
from avk.demo.generate import generate

SCENARIO = 3
SEED = 77


@pytest.fixture(scope="module")
def book(tmp_path_factory):
    """A one-year TERM run reading a supplied file built from the deterministic rates."""
    folder = tmp_path_factory.mktemp("supplied")
    config = generate(folder, "TERM", 8, 209)
    settings = json.loads(config.read_text())
    settings["Projection_Term"] = 1
    config.write_text(json.dumps(settings))
    # One supplied path: the first deterministic path of every scenario variable.
    deterministic = check(config).scenarios.variables
    first = {variable: np.asarray(path[0]) for variable, path in deterministic.items()}
    months = len(next(iter(first.values())))
    paths = pl.DataFrame(
        {"Scenario": [SCENARIO] * months, "Month": list(range(months)), "Seed": [SEED] * months}
        | first
    )
    source = folder / "supplied.parquet"
    scenarios = {"Source": "parquet", "Path": str(source)}
    scenarios["Settings"] = {"Measure": "risk_neutral"}
    settings["Inputs"]["Scenarios"] = scenarios
    config.write_text(json.dumps(settings))
    return config, source, paths, Path(settings["Output_path"])


def _write(book, name, column):
    config, source, paths, _ = book
    paths.with_columns(column.alias(name)).write_parquet(source)
    return config


INVALID = {
    "minus-one": ("reference_forward", lambda n: pl.lit(-1.0), "greater than -1"),
    "below-minus-one": ("roi", lambda n: pl.lit(-1.5), "greater than -1"),
    "one-month": (
        "reference_forward",
        lambda n: pl.when(pl.col("Month") == 5).then(-1.0).otherwise(0.001),
        "greater than -1",
    ),
    "missing": (
        "vroi",
        lambda n: pl.when(pl.col("Month") == 5).then(None).otherwise(0.001),
        "greater than -1",
    ),
    "boolean": ("reference_forward", lambda n: pl.lit(True), "must hold numbers"),
    "text": ("reference_forward", lambda n: pl.lit("0.001"), "must hold numbers"),
}


@pytest.mark.parametrize("case", sorted(INVALID))
def test_invalid_supplied_value_is_rejected_by_preflight_and_run(book, case):
    name, column, reason = INVALID[case]
    config = _write(book, name, column(name))
    source = book[1]

    checks = preflight(config)
    assert not all(item.ok for item in checks)
    message = next(item.message for item in checks if not item.ok)
    with pytest.raises(InputError) as caught:
        run(config)

    for text in (message, str(caught.value)):
        assert str(source) in text and name in text and reason in text
        if reason != "must hold numbers":
            assert f"scenario {SCENARIO}" in text
            assert f"month {5 if case in ('one-month', 'missing') else 0}" in text


@pytest.mark.parametrize("rate", [0.0, -0.01, -0.999])
def test_legitimate_negative_rates_are_valued(book, rate):
    config = _write(book, "reference_forward", pl.lit(rate))
    assert all(item.ok for item in preflight(config))
    run(config)
    frame = pl.read_csv(book[3] / "TERM_Base_aggregate_output.csv")
    assert np.isfinite(frame["MCEV_bel_BE"].to_numpy()).all()
