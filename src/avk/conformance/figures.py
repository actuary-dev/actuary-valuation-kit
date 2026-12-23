"""Independent figures for a product: what someone calculated without this engine."""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from avk.runtime.errors import InputError

REQUIRED = ("Column", "Step", "Value", "Tolerance")
OPTIONAL = ("Product", "Case", "Policy")


@dataclass(frozen=True)
class Figure:
    """One expected value of an aggregate output: of the book, or of one policy."""

    row: int  # in the file, the header being row 1
    product: str | None
    case: str | None  # None: the base
    policy: str | None  # None: the whole book
    column: str
    step: int
    value: float
    tolerance: float  # absolute, stated by the person who made the figure

    def __post_init__(self) -> None:
        for name, value in (("Value", self.value), ("Tolerance", self.tolerance)):
            if not math.isfinite(value):
                raise InputError(f"Figures, row {self.row}: {name} {value!r} is not a number")
        if self.tolerance < 0:
            raise InputError(f"Figures, row {self.row}: Tolerance is below 0")
        if self.step < 0:
            raise InputError(f"Figures, row {self.row}: Step {self.step} is below 0")

    @property
    def place(self) -> str:
        whose = "the book" if self.policy is None else f"policy {self.policy}"
        return f"row {self.row}: {self.column} at step {self.step} of {whose}"


def load_figures(path: str | Path) -> tuple[Figure, ...]:
    """Read a CSV of figures. Every row states its own tolerance; none is assumed."""
    path = Path(path)
    try:
        table = pl.read_csv(path, infer_schema=False, encoding="utf8")
    except (OSError, pl.exceptions.PolarsError) as error:
        raise InputError(f"Cannot read the figures in {path.name}: {error}") from error
    missing = [name for name in REQUIRED if name not in table.columns]
    unknown = [name for name in table.columns if name not in REQUIRED + OPTIONAL]
    if missing or unknown:
        told = f"no column {missing[0]}" if missing else f"an unknown column {unknown[0]}"
        raise InputError(
            f"{path.name} has {told}. Use {', '.join(REQUIRED)}, and if needed "
            f"{', '.join(OPTIONAL)}"
        )
    if table.is_empty():
        raise InputError(f"{path.name} has no figures")
    return tuple(_figures(path.name, table.iter_rows(named=True)))


def _figures(name: str, rows: Iterable[dict[str, str | None]]) -> Iterable[Figure]:
    for number, cells in enumerate(rows, start=2):
        texts = {key: (value or "").strip() for key, value in cells.items()}
        where = f"{name}, row {number}"
        if not texts["Column"]:
            raise InputError(f"{where}: Column is empty")
        if not (texts["Step"].isascii() and texts["Step"].isdigit()):
            raise InputError(f"{where}: Step {texts['Step']!r} is not a whole number from 0")
        numbers = {}
        for key in ("Value", "Tolerance"):
            try:
                numbers[key] = float(texts[key])
            except ValueError:
                numbers[key] = math.nan
            if not math.isfinite(numbers[key]):
                raise InputError(f"{where}: {key} {texts[key]!r} is not a number")
        if numbers["Tolerance"] < 0:
            raise InputError(f"{where}: Tolerance is below 0")
        yield Figure(
            number,
            texts.get("Product") or None,
            texts.get("Case") or None,
            texts.get("Policy") or None,
            texts["Column"],
            int(texts["Step"]),
            numbers["Value"],
            numbers["Tolerance"],
        )
