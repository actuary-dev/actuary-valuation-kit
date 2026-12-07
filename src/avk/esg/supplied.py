"""Scenario sets produced elsewhere, read as they are from one Parquet file.

The file has one row per scenario and month,
with the columns `Scenario` (an integer scenario number), `Seed` (the integer seed that
generated it, constant within a scenario), `Month` (0 to the horizon less one) and one column
per scenario variable the product declares, exactly those. `Settings: {Measure: ...}` names
the measure (`real_world`, `risk_neutral` or `deterministic`); there is no default.
An optional numeric `Weight` column gives each scenario's probability in every month.
Without it, scenarios are equally weighted. Paths are processed in scenario-number order.
The optional `avk.central_id` Parquet metadata identifies one of those paths.
"""

import hashlib
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import ScenarioVariable
from avk.assumptions.models import InterestCurveAssumption
from avk.esg.base import EconomicScenarioGenerator
from avk.model.data import ScenarioSet
from avk.runtime.errors import InputError
from avk.runtime.progress import fingerprint

KEYS = ("Scenario", "Seed", "Month")
WEIGHT = "Weight"
MEASURES = ("real_world", "risk_neutral", "deterministic")
CENTRAL_ID_METADATA = "avk.central_id"


def validate_weights(weights: npt.NDArray[np.float64], where: str) -> None:
    if (
        not np.isfinite(weights).all()
        or ((weights < 0) | (weights > 1)).any()
        or not math.isclose(math.fsum(weights), 1.0, rel_tol=0, abs_tol=1e-12)
    ):
        raise InputError(
            f"{where}: scenario Weight values must be finite, in [0, 1] and sum to one"
        )


def validate_values(frame: pl.DataFrame, variables: Sequence[ScenarioVariable], where: str) -> None:
    """Each variable holds a finite number above its lower bound in every scenario and month.

    `frame` is sorted by scenario and month; the error names the first row that fails.
    """
    for variable in variables:
        column = frame[variable.name]
        if not column.dtype.is_numeric():
            raise InputError(f"{where}: {variable.name} must hold numbers, not {column.dtype}")
        values = column.cast(pl.Float64).fill_null(np.nan).to_numpy()
        valid = np.isfinite(values) & (values > variable.lower_bound)
        if not valid.all():
            row = int(np.argmin(valid))
            raise InputError(
                f"{where}: {variable.name} must be a finite number greater than "
                f"{variable.lower_bound:g} in every row; scenario {frame['Scenario'][row]}, "
                f"month {frame['Month'][row]} is not"
            )


class SuppliedScenarios(EconomicScenarioGenerator):
    """Reads a supplied scenario file; the interest curves are not used."""

    def __init__(
        self, path: Path, variables: Sequence[ScenarioVariable], settings: Mapping[str, Any]
    ) -> None:
        unknown = sorted(set(settings) - {"Measure"})
        if unknown:
            raise InputError(f"Supplied scenarios accept only the setting Measure, not {unknown}")
        if settings.get("Measure") not in MEASURES:
            raise InputError(f"Supplied scenarios need Settings: Measure: one of {MEASURES}")
        self.path = path
        self.variables = tuple(variables)
        self.names = tuple(variable.name for variable in variables)
        self.measure = str(settings["Measure"])

    def generate(self, curves: Mapping[str, InterestCurveAssumption], horizon: int) -> ScenarioSet:
        try:
            fingerprint(self.path)
            frame = pl.read_parquet(self.path)
            central_id = pl.read_parquet_metadata(self.path).get(CENTRAL_ID_METADATA)
        except (OSError, pl.exceptions.PolarsError) as exc:
            raise InputError(f"Cannot read the scenario file {self.path}: {exc}") from exc
        where = f"Scenario file {self.path}"
        missing = sorted(set((*KEYS, *self.names)) - set(frame.columns))
        if missing:
            raise InputError(f"{where}: missing columns {missing}")
        extra = sorted(set(frame.columns) - set((*KEYS, WEIGHT, *self.names)))
        if extra:
            raise InputError(f"{where}: unknown scenario variables {extra}")
        for key in KEYS:
            if not frame[key].dtype.is_integer() or frame[key].null_count():
                raise InputError(f"{where}: {key} must hold integers in every row")
        frame = frame.sort("Scenario", "Month")
        numbers = frame["Scenario"].unique(maintain_order=True)
        if not len(numbers):
            raise InputError(f"{where}: expected at least one scenario")
        months = np.tile(np.arange(horizon), len(numbers))
        if frame.height != len(months) or not np.array_equal(frame["Month"].to_numpy(), months):
            raise InputError(f"{where}: every scenario needs months 0 to {horizon - 1}, once each")
        seeds = frame.group_by("Scenario", maintain_order=True).agg(pl.col("Seed").unique())
        if (seeds["Seed"].list.len() != 1).any():
            raise InputError(f"{where}: a scenario's Seed must be the same in every month")
        weights = np.full(len(numbers), 1 / len(numbers))
        if WEIGHT in frame.columns:
            weight = frame[WEIGHT]
            if not weight.dtype.is_numeric() or weight.null_count():
                raise InputError(f"{where}: Weight must be numeric and present in every row")
            by_month = weight.cast(pl.Float64).to_numpy().reshape(len(numbers), horizon)
            weights = by_month[:, 0]
            validate_weights(weights, where)
            if not (by_month == weights[:, None]).all():
                raise InputError(f"{where}: a scenario's Weight must be the same in every month")
        validate_values(frame, self.variables, where)
        variables = {}
        for name in self.names:
            values = frame[name].cast(pl.Float64).to_numpy()
            if not np.isfinite(values).all():
                raise InputError(f"{where}: {name} must be finite in every row")
            variables[name] = values.reshape(len(numbers), horizon)
        ids = tuple(str(number) for number in numbers.to_list())
        central = {}
        if central_id is not None:
            if central_id not in ids:
                raise InputError(f"{where}: central scenario {central_id!r} is missing")
            central = {"central_id": central_id}
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        return ScenarioSet(
            variables,
            ids,
            weights,
            self.measure,
            {"source": "parquet", "path": str(self.path), "sha256": digest, **central},
            tuple(int(seed[0]) for seed in seeds["Seed"].to_list()),
        )
