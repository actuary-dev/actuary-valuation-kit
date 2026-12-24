"""What a run needs to know about Whole life with guaranteed additions; the rest is inherited."""

from collections.abc import Mapping
from dataclasses import replace

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionContext, AssumptionSpec
from avk.inputs.validation import Issue, Stage, row_finding
from avk.outputs.schema import OutputSchema
from avk.products.savings.factory import NonparSavingsFactory
from avk_ext_whole_life.formulas import WholeLife

LAST_AGE = 100


class WholeLifeFactory(NonparSavingsFactory):
    code = "WHOLE_LIFE"
    definition_class = WholeLife

    def assumption_spec(self) -> AssumptionSpec:
        """The savings assumptions, and the addition rate a run may replace."""
        spec = super().assumption_spec()
        defaults = {**spec.parameter_defaults, "guaranteed_addition_rate": 0.02}
        return replace(spec, parameter_defaults=defaults)

    def output_schema(self, run_type: str) -> OutputSchema:
        schema = super().output_schema(run_type)
        added = (("CASHFLOWS_ADDITIONS_IN_FORCE_BE", "additions_in_force", None),)
        return replace(schema, entries=schema.entries + added)

    def decrement_issues(
        self,
        contexts: Mapping[str, AssumptionContext],
        points: pl.DataFrame,
        parameters: Mapping[str, float | npt.NDArray[np.float64]],
        months: int,
    ) -> list[Issue]:
        """Cover for life has one term and one sum assured."""
        issues = super().decrement_issues(contexts, points, parameters, months)
        rules = (
            (
                points["Policy_Term"] != LAST_AGE - points["Age_at_Entry"],
                "Policy Term (Years)",
                f"{LAST_AGE} less the age at policy start",
            ),
            (
                points["Maturity_Sum_Assured"] != points["Death_Sum_Assured"],
                "Maturity Sum Assured",
                "the death sum assured",
            ),
        )
        for wrong, column, accepted in rules:
            if wrong.any():
                issues.append(
                    row_finding(
                        "error",
                        "whole_life.terms",
                        f"{self.code}: {column} is not {accepted}",
                        points,
                        wrong,
                        column=column,
                        accepted=accepted,
                        action=f"Set {column} to {accepted}",
                        stage=Stage.BASIS,
                        identifier="Policy_Number",
                    )
                )
        return issues
