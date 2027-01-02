"""Invented Treasury scenarios for the United States demo, in the published file layout.

Only the columns that a reserve run reads are written. No figure comes from a published scenario.
"""

from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.runs.us_scenarios import MONTH, SCENARIO, yield_column

NOTE = "Invented for this demo"  # a column that no reader uses
ASSET_TERM = 10
LONG, SLOPE, LOWEST = 0.042, 0.005, 0.0005  # the 10-year yield, less the 1-year yield, the floor
# How far each test scenario moves the 10-year yield, over how many years, and whether it returns.
MOVES = (
    (0.03, 2, False),
    (0.03, 10, False),
    (0.02, 5, True),
    (0.015, 20, False),
    (-0.02, 2, False),
    (-0.02, 10, False),
    (-0.015, 5, True),
    (0.01, 10, False),
    (0.0, 1, False),  # scenario 9, the baseline
    (0.01, 2, True),
    (-0.01, 2, True),
    (-0.01, 20, False),  # scenario 12, the path of the deterministic reserve
    (0.02, 1, False),
    (-0.025, 20, False),
    (-0.005, 5, False),
    (0.005, 5, False),
)


def _write(path: Path, long: npt.NDArray[np.float64], short: npt.NDArray[np.float64]) -> None:
    count, months = long.shape
    pl.DataFrame(
        {
            NOTE: pl.Series(["yes"] + [None] * (count * months - 1), dtype=pl.String),
            SCENARIO: np.repeat(np.arange(1, count + 1), months),
            MONTH: np.tile(np.arange(months), count),
            yield_column(1): np.maximum(short, LOWEST).ravel().round(6),
            yield_column(ASSET_TERM): np.maximum(long, LOWEST).ravel().round(6),
        }
    ).write_csv(path)


def reserve_settings(
    folder: Path, months: int, exclusion: str, stochastic: str
) -> dict[str, str | float]:
    """Invented scenarios, yields and spreads for the two reserve methods."""
    exclusion_scenarios(folder / exclusion, months)
    stochastic_scenarios(folder / stochastic, months)
    return {
        "Exclusion_Scenario_File": exclusion,
        "Scenario_File": stochastic,
        "Starting_Yield": 0.045,
        "Asset_Term_Years": ASSET_TERM,
        "Reinvestment_Spread": 0.01,
        "Alternative_Spread": 0.009,
    }


def exclusion_scenarios(path: Path, months: int) -> None:
    """The 16 scenarios of the exclusion test: straight moves, some of them back again."""
    year = np.arange(months + 1) / 12
    moves = [
        size
        * (
            np.interp(year, (0, years, 2 * years), (0, 1, 0))
            if back
            else np.minimum(year / years, 1)
        )
        for size, years, back in MOVES
    ]
    long = LONG + np.stack(moves)
    _write(path, long, long - SLOPE)


def stochastic_scenarios(path: Path, months: int, count: int = 100, seed: int = 20) -> None:
    """Yields that wander around their mean, with a 1-year yield that wanders below."""
    draws = np.random.default_rng(seed).standard_normal((2, months, count))
    kept = np.exp(-np.array([0.1, 0.3]) / 12)
    moved = np.array([0.009, 0.006]) / np.sqrt(12)
    gaps = np.zeros((2, months + 1, count))
    for month in range(months):
        gaps[:, month + 1] = kept[:, None] * gaps[:, month] + moved[:, None] * draws[:, month]
    long = LONG + gaps[0].T
    _write(path, long, long - SLOPE + gaps[1].T)
