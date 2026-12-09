"""Small immediate annuity books built from the invented demo, with chosen policies,
mortality, interest and parameters."""

import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from avk.demo.generate import generate

CODE = "IMMEDIATE_ANNUITY"


class Book:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.config = generate(folder, CODE, 40, 209)

    @property
    def basis(self) -> Path:
        return self.folder / "basis"

    def policies(self, rows: list[dict[str, Any]]) -> "Book":
        defaults = {
            "Policy Start Date": "2025-12-01",
            "Age at Policy Start": 65,
            "Gender": "M",
            "Monthly Income": 100.0,
            "Guarantee Period (Months)": 0,
            "Payment Timing": "Arrears",
            "Annuitant Status": "Alive",
        }
        frame = pl.DataFrame(
            [{"Policy Number": f"P{i}", **defaults, **row} for i, row in enumerate(rows)]
        )
        frame.write_csv(self.folder / "policies.csv")
        return self

    def mortality(self, rate) -> "Book":
        """Annual rate by (age, female); a number sets every age."""
        path = self.basis / "annuitant_mortality.csv"
        frame = pl.read_csv(path)
        values = [
            float(rate(age, field == "female")) if callable(rate) else float(rate)
            for age, field in zip(frame["age"], frame["field"], strict=True)
        ]
        frame.with_columns(pl.Series("value", values)).write_csv(path)
        return self

    def interest(self, annual: float) -> "Book":
        """A flat annual rate on every field of the interest curve."""
        path = self.basis / "interest_rates.csv"
        pl.read_csv(path).with_columns(pl.lit(annual).alias("value")).write_csv(path)
        return self

    def parameters(self, **values: float) -> "Book":
        path = self.basis / "product_parameters.csv"
        frame = pl.read_csv(path)
        for name, value in values.items():
            mask = (pl.col("product") == CODE) & (pl.col("parameter") == name)
            assert frame.filter(mask).height == 1, name
            frame = frame.with_columns(
                pl.when(mask).then(pl.lit(float(value))).otherwise(pl.col("value")).alias("value")
            )
        frame.write_csv(path)
        return self

    def run_file(self, name: str = "valuation", **settings: Any) -> Path:
        cfg = json.loads(self.config.read_text())
        cfg.update({"Output_path": str(self.folder / "output" / name), **settings})
        path = self.folder / f"{name}.json"
        path.write_text(json.dumps(cfg, indent=2))
        return path


@pytest.fixture
def book(tmp_path: Path) -> Book:
    return Book(tmp_path)


def outputs(folder: Path, name: str = "valuation") -> tuple[pl.DataFrame, pl.DataFrame]:
    """The aggregate and seriatim valuation tables of a completed run."""
    output = folder / "output" / name
    return (
        pl.read_csv(output / f"{CODE}_Base_aggregate_output.csv"),
        pl.read_csv(output / f"{CODE}_Base_seriatim_output.csv"),
    )
