"""Declared measure classifications (`measures.csv`): the register that overrides an inferred kind.

The output dictionary reads the kind of most output columns from their formulas. This
register declares the kind and units of the columns where that reading is weakest or wrong:

- every seriatim column that the product does not declare as a ratio, because Studio and
  the operator total policy values only for summable seriatim columns; and
- every aggregate column that the inference would otherwise leave to its default rule.

A declaration says how a value may be combined. It never changes the value. Each entry
records the formula reading that justifies it. `PROPOSED` entries were read from the
formulas by an engineer and await review by the model's actuarial owner; an entry becomes
`REVIEWED` only with that owner's approval, recorded in the change that sets it.
"""

import csv
from dataclasses import dataclass
from importlib.resources import files

PROPOSED = "proposed"
REVIEWED = "reviewed"

AGGREGATE = "aggregate"
SERIATIM = "seriatim"


@dataclass(frozen=True)
class Declared:
    """The declared kind and units of one output column, with the reading behind them."""

    kind: str
    units: str
    note: str
    sign: str | None = None  # None keeps the sign read from the formula
    status: str = PROPOSED


def _register() -> dict[tuple[str, str, str], Declared]:
    """The declarations of `measures.csv`: each row covers every pair of its products and
    columns, and no column is declared twice."""
    text = files("avk.runs.operator").joinpath("measures.csv").read_text(encoding="utf-8")
    register: dict[tuple[str, str, str], Declared] = {}
    for row in csv.DictReader(text.splitlines()):
        declared = Declared(row["kind"], row["units"], row["note"], row["sign"] or None)
        for product in row["products"].split():
            for column in row["columns"].split():
                key = (product, row["table"], column)
                if key in register:
                    raise ValueError(f"{key} is declared twice")
                register[key] = declared
    return register


REGISTER = _register()
