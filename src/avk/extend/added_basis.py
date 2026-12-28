"""What a factory needs for a reserving basis that a package adds to a product.

The formulas are in the package (`avk.extend.bases` writes them). This mixin declares their
parameters, results and book ratios, and refuses a run whose projection is too short for them.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionContext, AssumptionSpec
from avk.inputs.validation import Issue, Stage, row_finding
from avk.outputs.schema import OutputSchema
from avk.products.registry import ProductFactory


@dataclass(frozen=True)
class AddedBasis:
    """One added basis: `key` leads its columns and ends the names of its results."""

    key: str
    parameters: Mapping[str, float]  # product parameters with the values of the description
    net_premium: bool  # valued from the start of the policy, so the whole term must fit
    tables: Mapping[str, str] = field(default_factory=dict)  # second binding -> table
    reinsurance: bool = False  # the reserve before reinsurance is a result too
    capital: bool = False  # the required capital on this basis is a result too
    lives: str = "eligible_reserve_lives"  # what a book's reserve is divided by

    @property
    def results(self) -> tuple[tuple[str, str], ...]:
        """Result name and column."""
        names = ["reserve", "reserve_pp"] + (["net_premium_pp"] if self.net_premium else [])
        names += ["gross_reserve", "gross_reserve_pp"] if self.reinsurance else []
        names += ["required_capital"] if self.capital else []
        return tuple(
            (f"CASHFLOWS_{name}_{self.key}".upper(), f"{self.key}_{name}") for name in names
        )


class WithAddedBasis(ProductFactory):
    """Put before the product's own factory: `class F(WithAddedBasis, TermFactory)`."""

    added_basis: AddedBasis

    def __init_subclass__(cls, **given: Any) -> None:
        """The amounts of the basis are main results: the effect of a case and the movement
        between two valuations show them beside the reserve held."""
        super().__init_subclass__(**given)
        if "added_basis" in vars(cls):
            amounts = [
                name for name, column in cls.added_basis.results if not column.endswith("_pp")
            ]
            cls.case_impact_metrics = (*cls.case_impact_metrics, *amounts)

    def assumption_spec(self) -> AssumptionSpec:
        spec = super().assumption_spec()  # type: ignore[safe-super]
        defaults = {**spec.parameter_defaults, **self.added_basis.parameters}
        again = {name: spec.tables[table] for name, table in self.added_basis.tables.items()}
        return replace(spec, parameter_defaults=defaults, tables={**spec.tables, **again})

    def output_schema(self, run_type: str) -> OutputSchema:
        schema = super().output_schema(run_type)  # type: ignore[safe-super]
        added = tuple((name, column, None) for name, column in self.added_basis.results)
        return replace(schema, entries=schema.entries + added)

    def aggregate_ratios(self, schema: OutputSchema) -> dict[str, tuple[str, str, str, float]]:
        ratios = super().aggregate_ratios(schema)
        for name, column in self.added_basis.results:
            if column.endswith("_pp"):
                numerator = column.removesuffix("_pp")
                ratios[name] = (numerator, self.added_basis.lives, "be", 1.0)
        return ratios

    def decrement_issues(
        self,
        contexts: Mapping[str, AssumptionContext],
        points: pl.DataFrame,
        parameters: Mapping[str, float | npt.NDArray[np.float64]],
        months: int,
    ) -> list[Issue]:
        issues = super().decrement_issues(contexts, points, parameters, months)
        if not self.added_basis.net_premium:
            return issues
        short = points["Policy_Term"] * 12 >= months
        if short.any():
            years = int(points["Policy_Term"].cast(pl.Float64).max()) + 1  # type: ignore[arg-type]
            issues.append(
                row_finding(
                    "error",
                    "horizon.truncated",
                    f"{self.code}: a net premium needs the whole policy term in the projection",
                    points,
                    short,
                    column="Policy_Term",
                    accepted=f"a policy term below {months // 12} years",
                    action=f"Set Projection_Term to at least {years} years",
                    stage=Stage.BASIS,
                    identifier="Policy_Number",
                )
            )
        return issues
