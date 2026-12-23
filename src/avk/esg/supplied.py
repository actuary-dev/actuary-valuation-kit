"""Scenario sets produced elsewhere, read as they are from one Parquet file.

The file has one row per scenario and month,
with the columns `Scenario` (an integer scenario number), `Seed` (the integer seed that
generated it, constant within a scenario), `Month` (0 to the horizon less one) and one column
per scenario variable the product declares, exactly those. `Settings: {Measure: ...}` names
the measure (`real_world`, `risk_neutral` or `deterministic`); there is no default.
An optional numeric `Weight` column gives each scenario's probability in every month.
Without it, scenarios are equally weighted. Paths are processed in scenario-number order.
The optional `avk.central_id` Parquet metadata identifies one of those paths.
The optional `avk.measure` metadata labels the measure the paths were built under. A
`real_world` or `risk_neutral` label must match `Measure`; a `deterministic` path may be
read under any measure.
The optional `avk.paths_per_unit` metadata or `Paths_Per_Unit` setting gives the
number of consecutive paths in each independent simulation unit.

The file is read in path tiles: the key columns first, then each variable for a range of
scenario numbers at a time (at most about `INGEST_BYTES` of rows), so the whole file never
sits in memory as one frame; its digest is computed from a stream.
"""

import hashlib
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, BinaryIO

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
MEASURE_METADATA = "avk.measure"
PATHS_PER_UNIT_METADATA = "avk.paths_per_unit"
# Most bytes of scenario rows (number, month and one variable) read at once.
INGEST_BYTES = 64 * 2**20


def validate_weights(weights: npt.NDArray[np.float64], where: str) -> None:
    if (
        not np.isfinite(weights).all()
        or ((weights < 0) | (weights > 1)).any()
        or not math.isclose(math.fsum(weights), 1.0, rel_tol=0, abs_tol=1e-12)
    ):
        raise InputError(
            f"{where}: scenario Weight values must be finite, in [0, 1] and sum to one"
        )


def validate_measure(label: str | None, measure: str, where: str) -> None:
    """A file labelled with a stochastic measure is read only under that measure."""
    if label not in (None, "deterministic", measure):
        raise InputError(
            f"{where}: the paths were generated under {label}, but Settings name {measure}"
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
        unknown = sorted(set(settings) - {"Measure", "Paths_Per_Unit"})
        if unknown:
            raise InputError(
                f"Supplied scenarios accept only the settings Measure and Paths_Per_Unit, "
                f"not {unknown}"
            )
        if settings.get("Measure") not in MEASURES:
            raise InputError(f"Supplied scenarios need Settings: Measure: one of {MEASURES}")
        size = settings.get("Paths_Per_Unit")
        if "Paths_Per_Unit" in settings and (
            isinstance(size, bool) or not isinstance(size, int) or size < 1
        ):
            raise InputError("Supplied scenarios need Paths_Per_Unit to be a positive integer")
        self.paths_per_unit: int | None = size
        self.path = path
        self.variables = tuple(variables)
        self.names = tuple(variable.name for variable in variables)
        self.measure = str(settings["Measure"])

    def generate(self, curves: Mapping[str, InterestCurveAssumption], horizon: int) -> ScenarioSet:
        import pyarrow as pa  # type: ignore[import-untyped]

        try:
            with self.path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
                fingerprint(self.path, digest)
                stream.seek(0)
                return self._read(stream, digest, horizon)
        except (OSError, UnicodeError, pa.ArrowException, pl.exceptions.PolarsError) as exc:
            raise InputError(f"Cannot read the scenario file {self.path}: {exc}") from exc

    def _read(self, stream: BinaryIO, digest: str, horizon: int) -> ScenarioSet:
        import pyarrow.parquet as pq  # type: ignore[import-untyped]

        # Polars buffers file objects on Windows. Arrow seeks to the requested columns.
        with pq.ParquetFile(stream) as source:
            raw = source.metadata.metadata or {}
            columns = source.schema_arrow.names
            keys = [key for key in (*KEYS, WEIGHT) if key in columns]
            frame = pl.from_arrow(source.read(columns=keys, use_threads=False))
            assert isinstance(frame, pl.DataFrame)
        metadata = {
            key: raw[key.encode()].decode()
            for key in (CENTRAL_ID_METADATA, MEASURE_METADATA, PATHS_PER_UNIT_METADATA)
            if key.encode() in raw
        }
        central_id = metadata.get(CENTRAL_ID_METADATA)
        where = f"Scenario file {self.path}"
        validate_measure(metadata.get(MEASURE_METADATA), self.measure, where)
        missing = sorted(set((*KEYS, *self.names)) - set(columns))
        if missing:
            raise InputError(f"{where}: missing columns {missing}")
        extra = sorted(set(columns) - set((*KEYS, WEIGHT, *self.names)))
        if extra:
            raise InputError(f"{where}: unknown scenario variables {extra}")
        for key in KEYS:
            if not frame[key].dtype.is_integer() or frame[key].null_count():
                raise InputError(f"{where}: {key} must hold integers in every row")
        frame = frame.sort("Scenario", "Month")
        numbers = frame["Scenario"].unique(maintain_order=True)
        if not len(numbers):
            raise InputError(f"{where}: expected at least one scenario")
        units = self._units(metadata.get(PATHS_PER_UNIT_METADATA), len(numbers), where)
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
        ordered = numbers.to_list()
        del frame
        variables = {}
        for variable in self.variables:
            values = np.empty((len(ordered), horizon))
            for lo, hi in _path_ranges(len(ordered), horizon):
                tile = self._read_paths(stream, variable.name, ordered[lo], ordered[hi - 1])
                validate_values(tile, (variable,), where)
                block = tile[variable.name].cast(pl.Float64).to_numpy()
                if not np.isfinite(block).all():
                    raise InputError(f"{where}: {variable.name} must be finite in every row")
                values[lo:hi] = block.reshape(hi - lo, horizon)
            variables[variable.name] = values
        ids = tuple(str(number) for number in ordered)
        central = {}
        if central_id is not None:
            if central_id not in ids:
                raise InputError(f"{where}: central scenario {central_id!r} is missing")
            central = {"central_id": central_id}
        return ScenarioSet(
            variables,
            ids,
            weights,
            self.measure,
            {"source": "parquet", "path": str(self.path), "sha256": digest, **central},
            tuple(int(seed[0]) for seed in seeds["Seed"].to_list()),
            units,
        )

    def _units(self, label: str | None, count: int, where: str) -> tuple[int, ...]:
        size = self.paths_per_unit
        if label is not None:
            try:
                declared = int(label) if label.isdecimal() else 0
            except ValueError:
                declared = 0
            if declared < 1:
                raise InputError(f"{where}: {PATHS_PER_UNIT_METADATA} must be a positive integer")
            if size is not None and size != declared:
                raise InputError(
                    f"{where}: Paths_Per_Unit {size} conflicts with "
                    f"{PATHS_PER_UNIT_METADATA} {declared}"
                )
            size = declared
        if size is None:
            return ()
        if count % size:
            raise InputError(f"{where}: the path count {count} must be a multiple of {size}")
        return tuple(i // size for i in range(count))

    def _read_paths(self, stream: BinaryIO, name: str, first: int, last: int) -> pl.DataFrame:
        """The rows of scenarios numbered `first` to `last`, in scenario and month order."""
        import pyarrow.parquet as pq

        tile = pq.read_table(
            stream,
            columns=["Scenario", "Month", name],
            filters=[("Scenario", ">=", first), ("Scenario", "<=", last)],
            use_threads=False,
            pre_buffer=False,
        )
        frame = pl.from_arrow(tile)
        assert isinstance(frame, pl.DataFrame)
        return frame.sort("Scenario", "Month")


def _path_ranges(paths: int, horizon: int) -> list[tuple[int, int]]:
    """Consecutive ranges of path positions, each read at once within `INGEST_BYTES`."""
    size = max(1, INGEST_BYTES // max(1, 24 * horizon))
    return [(lo, min(paths, lo + size)) for lo in range(0, paths, size)]
