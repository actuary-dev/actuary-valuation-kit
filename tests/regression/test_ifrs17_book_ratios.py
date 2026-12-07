"""IFRS 17 aggregate per-policy columns are book ratios, as in ordinary valuation.

A column such as `cashflows_gross_reserve_pp_reserving` is the book's held amount divided
by its eligible lives. The IFRS 17 measurement and roll-forward tables, including the
opening and prior-assumption snapshots, must not add the policies' own ratios together.
"""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate
from avk.runs.check import run_factory
from avk.runs.config import load_run_config
from avk.testing.parity import compare

PRODUCTS = ("TERM", "ACCIDENTAL_DEATH_RIDER", "CREDIT_LIFE", "UNIT_LINKED")
IDENTIFIERS = ("Policy Number", "Policy ID")


def _ratio_columns(run_file: Path) -> set[str]:
    """The aggregate columns the run's own factory reports as book ratios."""
    config = load_run_config(run_file)
    factory = run_factory(config)
    return set(factory.aggregate_ratios(factory.output_schema(config.run_type)))


def _aggregate(folder: Path, mode: str, product: str, snapshot: str = "") -> Path:
    return folder / "output" / mode / snapshot / f"{product}_Base_aggregate_output.csv"


def _duplicate_book(folder: Path) -> None:
    """Every policy twice, the copy under a new number, in every policy-level table."""
    for path in folder.glob("*.csv"):
        frame = pl.read_csv(path, infer_schema_length=0)
        column = next((c for c in IDENTIFIERS if c in frame.columns), None)
        if column is not None:
            copy = frame.with_columns((pl.col(column) + "-copy").alias(column))
            pl.concat([frame, copy]).write_csv(path)


@pytest.mark.parametrize("product", PRODUCTS)
def test_measurement_ratios_match_ordinary_valuation(tmp_path, product):
    """Same book, same date: every ratio both tables report agrees from step 1 on."""
    generate(tmp_path, product, 8, 209)
    for mode in ("valuation", "measurement"):
        run(tmp_path / f"{mode}.json")
    valuation = _aggregate(tmp_path, "valuation", product)
    measurement = _aggregate(tmp_path, "measurement", product)
    shared = sorted(
        _ratio_columns(tmp_path / "valuation.json")
        & set(pl.read_csv(measurement, n_rows=0).columns)
    )
    assert shared == sorted(_ratio_columns(tmp_path / "measurement.json"))
    if product == "UNIT_LINKED":
        # Its IFRS 17 table reports no per-policy ratio today; a future one is checked here.
        assert not shared
        return
    assert shared, "the IFRS 17 aggregate reports per-policy ratios"
    tables = {}
    for name, path in (("valuation", valuation), ("measurement", measurement)):
        frame = pl.read_csv(path).filter(pl.col("Projection_Step") >= 1)
        tables[name] = tmp_path / f"{name}.parquet"
        frame.select("Projection_Step", *shared).write_parquet(tables[name])
    classes = {"Projection_Step": "identifier", **dict.fromkeys(shared, "value")}
    compare(tables["measurement"], tables["valuation"], classes=classes).assert_ok()


@pytest.mark.parametrize(
    ("product", "mode", "snapshots"),
    [
        ("TERM", "measurement", ("",)),
        ("CREDIT_LIFE", "measurement", ("",)),
        ("TERM", "rollforward", ("", "Opening", "Prior assumptions")),
        ("DISABILITY_RIDER", "rollforward", ("", "Opening", "Prior assumptions")),
    ],
)
def test_ratios_do_not_change_when_every_policy_is_duplicated(tmp_path, product, mode, snapshots):
    frames = {}
    for copies in (1, 2):
        folder = tmp_path / f"copies-{copies}"
        generate(folder, product, 8, 209)
        if copies == 2:
            _duplicate_book(folder)
        run(folder / f"{mode}.json")
        frames[copies] = {s: pl.read_csv(_aggregate(folder, mode, product, s)) for s in snapshots}
    ratios = sorted(_ratio_columns(tmp_path / "copies-1" / f"{mode}.json"))
    assert ratios
    for snapshot in snapshots:
        single, double = frames[1][snapshot], frames[2][snapshot]
        # The book amounts double, so the duplication took effect.
        np.testing.assert_allclose(
            double["MCEV_bel_BE"].to_numpy(), 2 * single["MCEV_bel_BE"].to_numpy(), rtol=1e-12
        )
        for column in ratios:
            # Twice the numerator over twice the lives; summation order differs by an ulp.
            np.testing.assert_allclose(
                double[column].to_numpy(),
                single[column].to_numpy(),
                rtol=1e-12,
                atol=1e-9,
                equal_nan=True,
                err_msg=f"{snapshot or 'closing'} {column}",
            )
