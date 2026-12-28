"""Small invented books, and a run file that puts one on an invented curve."""

import json
from collections.abc import Callable
from datetime import date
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


@pytest.fixture
def balance_book(run_file, tmp_path):
    """Separate policy inputs for each date, combined without changing their common basis."""

    def write(label, products, when="2025-12-31", slice_=slice(None), *, roll=False, **settings):
        books = {}
        combined = {}
        for product in products:
            single = run_file(product, f"balance-{label}", **settings)
            config = json.loads(single.read_text())
            inputs = config["Inputs"]["Replace"]
            name = next(key for key in inputs if key.startswith("policies"))
            source = inputs[name]
            points = pl.read_csv(source["Path"], infer_schema_length=None)
            if roll:
                start = pl.col("Policy Start Date").str.to_date()
                term = pl.col("Policy Term (Years)")
                points = points.filter(
                    start.dt.offset_by(term.cast(pl.String) + "y") > date(2026, 12, 31)
                )
                if product == "PARTICIPATING":
                    points = points.filter(
                        (pl.col("Premium Frequency") == 1) & (pl.col("Policy Status") == 0)
                    )
                    end = date.fromisoformat(when)
                    months = (end.year - start.dt.year()) * 12 + end.month - start.dt.month()
                    paid = pl.min_horizontal(
                        ((months + 11) // 12).clip(lower_bound=0),
                        pl.col("Premium Payment Term (Years)"),
                    )
                    points = points.with_columns(
                        paid.alias("Instalments Paid"),
                        (paid * pl.col("Annualised Premium")).alias("Premiums Paid To Date"),
                    )
            points = points[slice_]
            if "Valuation Date" in points.columns:
                points = points.with_columns(pl.lit(when).alias("Valuation Date"))
            target = tmp_path / f"{label}-{product}.csv"
            points.write_csv(target)
            source["Path"] = str(target)
            if product == "UNIT_LINKED":
                funds = inputs["policy_funds_ul"]
                joined = pl.read_csv(funds["Path"], infer_schema_length=None).join(
                    points.select("Policy Number"), on="Policy Number", how="semi"
                )
                targets = tmp_path / f"{label}-funds.csv"
                joined.with_columns(pl.lit(when).alias("Valuation Date")).write_csv(targets)
                funds["Path"] = str(targets)
            config.update(Valuation_Date=when, Output_path=str(tmp_path / label))
            single = tmp_path / f"{label}-{product}.json"
            reference = {
                **config,
                "Solvency_II": {
                    **config["Solvency_II"],
                    "Balance_Sheet": {},
                },
            }
            single.write_text(json.dumps(reference), encoding="utf-8")
            books[product] = single
            combined.update(inputs)
        config["Products_to_run"] = list(products)
        config["Inputs"]["Replace"] = combined
        path = tmp_path / f"{label}.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        return path, books

    return write


def without_decrements(before, after, tmp_path):
    basis = json.loads(before.read_text())["Inputs"]["Replace"]
    for name in (
        "mortality",
        "reinsurance_mortality",
        *(f"lapse_rates_{p}" for p in ("term", "ul", "par")),
    ):
        target = tmp_path / f"{name}.csv"
        pl.read_csv(basis[name]["Path"]).with_columns(pl.lit(0.0).alias("value")).write_csv(target)
    params = pl.read_csv(basis["product_parameters"]["Path"])
    params.with_columns(
        pl.when(pl.col("parameter") == "Inflation")
        .then(pl.lit("0"))
        .otherwise(pl.col("value"))
        .alias("value")
    ).write_csv(tmp_path / "product_parameters.csv")
    for path in (before, after):
        inputs = json.loads(path.read_text())["Inputs"]
        for name, source in inputs["Replace"].items():
            target = tmp_path / f"{name}.csv"
            if target.is_file():
                source["Path"] = str(target)
        config = json.loads(path.read_text())
        config["Inputs"] = inputs
        path.write_text(json.dumps(config), encoding="utf-8")


def edit(path, **changes):
    config = json.loads(path.read_text())
    config.update(changes)
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


@pytest.fixture
def opening_fault(balance_book, curve, tmp_path):
    def write(fault):
        before, _ = balance_book("opening", ("TERM",), Capital={}, Balance_Sheet={})
        after, _ = balance_book(
            "closing",
            ("TERM",),
            "2026-12-31",
            Capital={},
            Balance_Sheet={"Opening_Run": before.name},
        )
        a, b = (json.loads(p.read_text())["Solvency_II"] for p in (before, after))
        if fault == "type":
            edit(before, Run_Type="Valuation", Solvency_II=None)
        elif fault == "day" or fault == "later":
            edit(before, Valuation_Date="2025-12-30" if fault == "day" else "2027-12-31")
        elif fault == "term":
            edit(before, Projection_Term=1)
        elif fault == "curve":
            short = tmp_path / "short.csv"
            pl.read_csv(curve).head(30).write_csv(short)
            b["Curve"]["Path"] = str(short)
            edit(before, Projection_Term=32, Solvency_II=a)
            edit(after, Projection_Term=30, Solvency_II=b)
        elif fault in ("blocks", "no_sheet", "currency", "earlier_capital"):
            if fault == "currency":
                a["Currency"] = "USD"
            else:
                if fault != "earlier_capital":
                    a.pop("Balance_Sheet")
                if fault != "no_sheet":
                    a.pop("Capital")
            edit(before, Solvency_II=a)
        else:
            if fault == "missing":
                b["Balance_Sheet"]["Opening_Run"] = "gone.json"
            else:
                b.pop("Capital")
            edit(after, Solvency_II=b)
        return after

    return write
