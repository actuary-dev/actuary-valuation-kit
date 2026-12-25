"""Small universal life books on a copy of the invented demo basis, with chosen policies,
rates, charges and parameters."""

import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from avk.demo.generate import generate

CODE = "UNIVERSAL_LIFE"
VALUATION = date(2025, 12, 31)
MONTHS = 31 * 12


def start_for(duration: int) -> str:
    """The issue date that gives `duration` policy months at the valuation date."""
    month = VALUATION.year * 12 + VALUATION.month - duration
    return f"{month // 12:04d}-{month % 12 + 1:02d}-01"


def policy_row(number: str, duration: int = 61, **values: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "Policy Number": number,
        "Policy Start Date": start_for(duration),
        "Policy Term (Years)": 20,
        "Premium Payment Term": 20,
        "Age at Policy Start": 40,
        "Gender": "M",
        "Distribution Channel": 0,
        "Face Amount": 100000.0,
        "Death Benefit Option": "Level",
        "Planned Premium": 2400.0,
        "Premium Frequency": 12,
        "Premium Pattern": 0,
        "Account Value": 10000.0,
        "Minimum Credited Rate": 0.02,
        "Grace Months Elapsed": 0,
        "Currency": "INR",
    }
    row.update(values)
    return row


class Book:
    """A run folder with its own copy of the demo basis and a book of chosen rows."""

    def __init__(self, folder: Path, source: Path) -> None:
        self.folder = folder
        shutil.copytree(source / "basis", folder / "basis")
        cfg = json.loads((source / "valuation.json").read_text())
        replace = cfg["Inputs"]["Replace"]
        for location in replace.values():
            if "Path" in location:
                location["Path"] = str(folder / "basis" / Path(location["Path"]).name)
        replace["policies_universal_life"] = {"Path": str(folder / "policies.csv")}
        cfg["Output_path"] = str(folder / "output")
        cfg["Output_seriatim_cf_flag"] = 1
        self.cfg = cfg

    @property
    def basis(self) -> Path:
        return self.folder / "basis"

    def policies(self, rows: list[dict[str, Any]]) -> "Book":
        pl.DataFrame(rows).write_csv(self.folder / "policies.csv")
        return self

    def table(self, name: str, value: float) -> "Book":
        """Set every value of a basis table."""
        path = self.basis / f"{name}.csv"
        pl.read_csv(path).with_columns(pl.lit(value).alias("value")).write_csv(path)
        return self

    def no_decrements(self) -> "Book":
        return self.table("mortality", 0.0).table("surrender_rates_universal_life", 0.0)

    def interest(self, annual: float) -> "Book":
        """A flat annual rate on every field of the interest curve."""
        return self.table("interest_rates", annual)

    def parameters(self, **values: float) -> "Book":
        path = self.basis / "product_parameters.csv"
        frame = pl.read_csv(path)
        for name, value in values.items():
            rows = (pl.col("product") == CODE) & (pl.col("parameter") == name)
            assert frame.filter(rows).height == 1, name
            frame = frame.with_columns(
                pl.when(rows).then(pl.lit(value)).otherwise(pl.col("value")).alias("value")
            )
        frame.write_csv(path)
        return self

    def run_file(self, **settings: Any) -> Path:
        cfg = {**self.cfg, **settings}
        path = self.folder / f"run-{len(list(self.folder.glob('run-*.json')))}.json"
        path.write_text(json.dumps(cfg))
        return path

    def run(self, **settings: Any) -> pl.DataFrame:
        """Run and return the per-policy-month output."""
        from avk.api import run

        path = self.run_file(**settings)
        run(path)
        output = Path(json.loads(path.read_text())["Output_path"])
        return pl.read_csv(output / f"{CODE}_Base_output.csv").with_columns(
            pl.col("Policy_Number").cast(pl.String)
        )


def at(frame: pl.DataFrame, number: str, step: int) -> dict[str, Any]:
    selected = frame.filter(
        (pl.col("Policy_Number") == number) & (pl.col("Projection_Step") == step)
    )
    assert selected.height == 1
    return selected.row(0, named=True)


@pytest.fixture(scope="session")
def demo_folder(tmp_path_factory):
    folder = tmp_path_factory.mktemp("universal-life-demo")
    generate(folder, CODE, 40, 209)
    return folder


@pytest.fixture
def book(demo_folder, tmp_path):
    return Book(tmp_path, demo_folder)
