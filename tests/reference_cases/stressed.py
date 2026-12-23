"""Shocks written into the input tables, for calculators that know nothing about shocks.

A case tells the engine to change a rate while it projects. Here the same change is made to
the rate table itself, before the independent calculator reads it. The two must then agree.
The documented order is: add, multiply, then keep decrement rates between 0 and 1. Prudence
margins come afterwards, inside each calculator.
"""

import shutil
from collections.abc import Callable, Mapping
from pathlib import Path

import polars as pl

from avk.testing.demo import column_class
from avk.testing.parity import compare

Shocks = Mapping[str, Mapping[str, float]]
DECREMENTS = ("mortality", "morbidity", "lapse")
UP_AND_DOWN = {
    f"{risk} {direction}": {risk: {"Multiplicative": factor}}
    for risk in ("mortality", "lapse", "expense", "inflation", "interest")
    for direction, factor in (("up", 1.2), ("down", 0.8))
}
# A certain death in the first year, an added amount, and two risks at once.
OTHERS: dict[str, dict[str, dict[str, float]]] = {
    "mortality at the limit": {"mortality": {"Additive": 1.0}},
    "lapse down with a cap": {"lapse": {"Multiplicative": 0.5, "Maximum_Decrease": 0.01}},
    "interest added": {"interest": {"Additive": 0.01}},
    "expense added": {"expense": {"Additive": 3.0}},
    "mortality and expense": {
        "mortality": {"Additive": 0.001, "Multiplicative": 1.1},
        "expense": {"Multiplicative": 1.5},
    },
}


def cases(shocks: Mapping[str, Shocks]) -> list[dict[str, object]]:
    """The `Cases` entry of a run file."""
    return [{"Name": name, "Shocks": dict(shock)} for name, shock in shocks.items()]


def _rewrite(path: Path, rows: pl.Expr, change: Callable[[pl.Expr], pl.Expr]) -> None:
    frame = pl.read_csv(path)
    assert frame.filter(rows).height, f"{path.name}: no row to change"
    frame.with_columns(
        pl.when(rows).then(change(pl.col("value"))).otherwise(pl.col("value")).alias("value")
    ).write_csv(path)


def stressed_basis(
    source: Path,
    target: Path,
    tables: Mapping[str, tuple[tuple[str, pl.Expr], ...]],
    shocks: Shocks,
) -> Path:
    """Copy the basis folder and change the rows named for each shocked risk.

    `tables` gives, per risk, the table names and the rows the documentation says it moves.
    Added amounts apply to every such row, so an added expense needs its own table entry
    (`expense added`) where only the fixed amount takes it.
    """
    shutil.copytree(source, target)
    for risk, factors in shocks.items():
        add, multiply = factors.get("Additive", 0.0), factors.get("Multiplicative", 1.0)
        added = tables.get(f"{risk} added", tables[risk])
        if "Maximum_Decrease" in factors:
            cap = factors["Maximum_Decrease"]
            for name, rows in tables[risk]:

                def fall(value: pl.Expr, cap: float = cap, multiply: float = multiply) -> pl.Expr:
                    return pl.max_horizontal(value * multiply, value - cap)

                _rewrite(target / f"{name}.csv", rows, fall)
            continue
        for name, rows in added:
            _rewrite(target / f"{name}.csv", rows, lambda value, add=add: value + add)
        for name, rows in tables[risk]:

            def change(value: pl.Expr, multiply: float = multiply, risk: str = risk) -> pl.Expr:
                moved = value * multiply
                return moved.clip(0.0, 1.0) if risk in DECREMENTS else moved

            _rewrite(target / f"{name}.csv", rows, change)
    return target


def parameter(product: str, *names: str) -> tuple[str, pl.Expr]:
    """Rows of the product parameter table."""
    return "product_parameters", (pl.col("product") == product) & pl.col("parameter").is_in(names)


EVERY = pl.lit(True)

# Shocks that hold only in projection months 13 to 24.
WINDOW = (13, 24)


def _windowed(name: str, multiply: float, *risks: str) -> dict[str, object]:
    factors = {"Multiplicative": multiply, "Start_Month": WINDOW[0], "End_Month": WINDOW[1]}
    return {
        "Name": f"{name} in months {WINDOW[0]} to {WINDOW[1]}",
        "Shocks": {risk: dict(factors) for risk in risks},
    }


HALVES = [
    {"Multiplicative": 1.5, "Start_Month": 13, "End_Month": 18},
    {"Multiplicative": 1.5, "Start_Month": 19, "End_Month": 24},
]
WINDOW_CASES = [
    # The same change given as two windows, so the same figures are expected.
    {"Name": "decrements in two windows", "Shocks": {"mortality": HALVES, "lapse": HALVES}},
    _windowed("decrements", 1.5, "mortality", "lapse"),
    _windowed("expenses", 1.5, "expense"),
    _windowed("inflation", 2.0, "inflation"),
    _windowed("interest", 1.5, "interest"),
]


def in_window(base: pl.DataFrame, changed: pl.DataFrame) -> pl.DataFrame:
    """The expense columns: `changed` inside the window and `base` outside it."""
    keys = ["Policy_Number", "Projection_Step"]
    expenses = [c for c in base.columns if "EXPENSE" in c]
    assert expenses
    inside = pl.col("Projection_Step").is_between(*WINDOW)
    base, changed = base.sort(keys), changed.sort(keys)
    return pl.concat([base.filter(~inside), changed.filter(inside)]).select(*keys, *expenses)


def case_output(output: Path, code: str, case: str, kind: str = "output") -> pl.DataFrame:
    """The engine's table of one case; `Base` is the run without a shock."""
    found = list(output.rglob(f"{code}_{case}_{kind}.csv"))
    assert len(found) == 1, f"{case}: {len(found)} tables in {output}"
    return pl.read_csv(found[0]).with_columns(pl.col("Policy_Number").cast(pl.String))


def agree(folder: Path, engine: pl.DataFrame, golden: pl.DataFrame) -> None:
    """Every column of `golden`, policy by policy, within the tolerances saved results use."""
    keys = [c for c in ("Policy_Number", "Projection_Step") if c in golden.columns]
    for frame, stem in ((engine, "engine"), (golden, "calculator")):
        frame.select(golden.columns).sort(keys).write_csv(folder / f"{stem}.csv")
    classes = {name: column_class(name, kind) for name, kind in golden.schema.items()}
    compare(folder / "engine.csv", folder / "calculator.csv", classes=classes).assert_ok()


def set_parameters(basis: Path, product: str, values: Mapping[str, float]) -> None:
    """Change named rows of the product parameter table in a basis folder."""
    for name, value in values.items():
        table, rows = parameter(product, name)
        _rewrite(basis / f"{table}.csv", rows, lambda _, value=value: pl.lit(float(value)))


def add_mass_lapse(basis: Path, product: str, share: float) -> None:
    """Tell a calculator the share of policies that leaves in the first month."""
    path = basis / "product_parameters.csv"
    frame = pl.read_csv(path)
    row = {"product": product, "parameter": "mass_lapse", "value": share}
    pl.concat([frame, pl.DataFrame([row], schema=frame.schema)]).write_csv(path)
