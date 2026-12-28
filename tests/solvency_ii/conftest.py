"""Small invented books, and a run file that puts one on an invented curve."""

import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from avk.demo.generate import generate
from avk.runs.solvency_ii_curve import extrapolated

POINT, LIQUID, ULTIMATE = 20, 0.036, 0.033
POLICIES = 24
type RunFile = Callable[..., Path]


@pytest.fixture(scope="session")
def curve(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """120 invented rates that follow the 2027 extrapolation from year 20."""
    years = np.arange(1.0, 121)
    rates = extrapolated(0.02 + 0.015 * (1 - np.exp(-years / 8)), POINT, LIQUID, ULTIMATE, 0.11)
    path = tmp_path_factory.mktemp("curve") / "curve.csv"
    pl.DataFrame(
        {
            "maturity": np.arange(1, 121),
            "rate": rates.round(5),
            "rate_with_adjustment": (rates + 0.0019).round(5),
            "rate_up": (rates + np.maximum(0.01, rates * 0.4)).round(5),
            "rate_down": (rates * 0.6).round(5),
        }
    ).write_csv(path)
    return path


@pytest.fixture(scope="session")
def run_file(tmp_path_factory: pytest.TempPathFactory, curve: Path) -> RunFile:
    """The path of a Solvency II run file for one product's small book."""
    books: dict[str, Path] = {}

    def write(product: str, label: str, **block: object) -> Path:
        if product not in books:
            books[product] = tmp_path_factory.mktemp(product.lower())
            generate(books[product], product, POLICIES, 7)
        folder = books[product]
        config = json.loads((folder / "valuation.json").read_text(encoding="utf-8"))
        config.update(
            Run_Type="SolvencyII",
            Output_path=str(folder / label),
            Solvency_II={
                "Currency": "INR",
                "Curve": {"Path": str(curve)},
                "Reinsurer_Default_Probability": 0.0,
                **block,
            },
        )
        path = folder / f"{label}.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        return path

    return write
