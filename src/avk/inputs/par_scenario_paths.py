"""Public input format for the participating scenario library."""

import math
from typing import TypedDict

import polars as pl

from avk.runtime.errors import InputError

TABLE = "par_scenario_paths"
FORMAT = "avk_par_scenario_paths_v1"


class PathDefinition(TypedDict):
    id: int
    name: str
    kind: str
    size: float | None
    recovery_years: int | None
    expense_inflation_add: float | None


_PARAMETERS = {
    "central": (),
    "equity_shift": ("size",),
    "crash": ("size", "recovery_years"),
    "flat": ("size",),
    "fixed_income_shift": ("size",),
    "inflation": ("size", "expense_inflation_add"),
}


def read_paths(frame: pl.DataFrame) -> list[PathDefinition]:
    columns = tuple(PathDefinition.__annotations__)
    if set(frame.columns) != set(columns) or frame.is_empty():
        raise InputError(f"{TABLE}: require a nonempty table with exactly {columns}")
    paths: list[PathDefinition] = []
    for row in frame.iter_rows(named=True):
        identifier, name, kind = row["id"], row["name"], row["kind"]
        if type(identifier) is not int or identifier <= 0:
            raise InputError(f"{TABLE}: id must be a positive integer")
        where = f"{TABLE}, id {identifier}"
        if not isinstance(name, str) or not name.strip():
            raise InputError(f"{where}: name must contain text")
        if not isinstance(kind, str) or kind not in _PARAMETERS:
            raise InputError(f"{where}: unknown kind {kind!r}")
        for field in columns[3:]:
            value = row[field]
            if field in _PARAMETERS[kind]:
                if type(value) not in (int, float) or not math.isfinite(value):
                    raise InputError(f"{where}: {kind} requires {field} to be finite")
            elif value is not None:
                raise InputError(f"{where}: {field} must be blank for {kind}")
        size, years, inflation = row["size"], row["recovery_years"], row["expense_inflation_add"]
        if kind == "crash" and (not 0 <= size < 1 or type(years) is not int or years < 1):
            raise InputError(
                f"{where}: crash needs size in [0, 1) and positive integer recovery_years"
            )
        if (kind == "flat" and size <= -1) or (kind == "inflation" and inflation <= -1):
            raise InputError(f"{where}: annual effective rates must exceed -1")
        paths.append(
            PathDefinition(
                id=identifier,
                name=name,
                kind=kind,
                size=size,
                recovery_years=years,
                expense_inflation_add=inflation,
            )
        )
    if len({path["id"] for path in paths}) != len(paths):
        raise InputError(f"{TABLE}: ids must be unique")
    if len({path["name"] for path in paths}) != len(paths):
        raise InputError(f"{TABLE}: names must be unique")
    if sum(path["kind"] == "central" for path in paths) != 1:
        raise InputError(f"{TABLE}: exactly one central path is required")
    return sorted(paths, key=lambda path: path["id"])
