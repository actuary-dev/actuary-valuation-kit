"""How the engine names result columns, for the modules that may not import the engine.

A value column is in capitals (`MCEV_BEL_BE`); a column that says what a row is keeps its
written form. Runs stored by earlier versions hold names such as `MCEV_bel_BE`, and
`column_name` reads either. tests/test_semantic.py holds this rule to the engine's own.
"""

from __future__ import annotations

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
        "portfolio",
        "cohort",
        "profitability",
    }
)


def column_name(name: str) -> str:
    """The current name of a result column, given in any spelling."""
    return name if name in ROW_LABELS else name.upper()
