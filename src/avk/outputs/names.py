"""Names of output files and of their columns.

A value column is a variable, so its name is in capitals: `MCEV_BEL_BE`. The columns that
say what a row is about (`ROW_LABELS`) keep their written form. Result files written before
this rule hold names such as `MCEV_bel_BE`; `with_column_names` gives a table read from any
file the current names, so old and new results are read, compared and traced alike.
"""

from collections.abc import Iterable

import polars as pl

# Columns that identify a row. Every other column of a result file holds a value.
SOLVENCY_BALANCE = "solvency_ii_balance_sheet"
SOLVENCY_MOVEMENT = "solvency_ii_own_funds_movement"

ROW_LABELS = frozenset(
    {
        "Scenario",
        "Projection_Step",
        "Projection_Year",
        "Policy_Number",
        "Policy Number",
        "Policy ID",
        "Policy_Month",
        "Calendar_Month",
        "Product",
        "Case",
        "Output_Column",
        "Group",
        "Item",
        "Basis_Version",
        "Currency",
        "As_Of",
        "Capital_Pooling",
        "Capital_Source",
        "Rule_Version",
        "Curve",
        "Maturity",
        "Remark",
        "portfolio",
        "cohort",
        "profitability",
    }
)


def file_name(product: str, scenario: str, kind: str) -> str:
    """Return the base name. The sink adds the file extension."""
    return f"{product}_{scenario}_{kind}"


def output_name(*parts: str) -> str:
    """The name of a value column: its parts joined, in capitals."""
    return "_".join(parts).upper()


def column_name(name: str) -> str:
    """The current name of a result column, given in any spelling."""
    return name if name in ROW_LABELS else name.upper()


def column_names(names: Iterable[str]) -> dict[str, str]:
    """The columns whose name is not the current one, with the current name."""
    return {name: column_name(name) for name in names if column_name(name) != name}


def with_column_names[Frame: (pl.DataFrame, pl.LazyFrame)](frame: Frame) -> Frame:
    """The table under the current column names. A table that has them is returned as is."""
    names = frame.columns if isinstance(frame, pl.DataFrame) else frame.collect_schema().names()
    renamed = column_names(names)
    return frame.rename(renamed) if renamed else frame
