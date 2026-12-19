"""Economic scenarios are prepared separately from the liability calculator."""

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence

import numpy as np
import numpy.typing as npt

from avk.assumptions.models import InterestCurveAssumption
from avk.model.data import ScenarioSet

type FloatArray = npt.NDArray[np.float64]
type PathRange = Callable[[int, int], Mapping[str, FloatArray]]


class EconomicScenarioGenerator(ABC):
    @abstractmethod
    def generate(
        self, curves: Mapping[str, InterestCurveAssumption], horizon: int
    ) -> ScenarioSet: ...

    def generate_paths(
        self, curves: Mapping[str, InterestCurveAssumption], horizon: int, start: int, stop: int
    ) -> Mapping[str, FloatArray]:
        """The variables of the paths in positions `[start, stop)` of `generate`'s set.

        The default generates the whole set and slices it. A generator whose paths are
        independent overrides it to generate only the range.
        """
        full = self.generate(curves, horizon)
        if not 0 <= start < stop <= len(full.ids):
            raise ValueError(f"paths {start} to {stop} lie outside the scenario set")
        return {name: values[start:stop] for name, values in full.variables.items()}

    def generate_deferred(
        self, curves: Mapping[str, InterestCurveAssumption], horizon: int
    ) -> ScenarioSet:
        """The set a run reads. The default is `generate`; a generator that overrides
        `generate_paths` can return a `DeferredScenarios` that holds no paths."""
        return self.generate(curves, horizon)


class DeferredScenarios(ScenarioSet):
    """A scenario set that generates its paths a range at a time.

    It holds every path's id, weight, seed and simulation unit, the measure and provenance. `tile`
    generates only the paths `[start, stop)`, in id order. `variables` generates every path
    on first use and keeps them, so a reader that needs the whole set still sees it.
    Build a changed set with `ScenarioSet(...)`, not `dataclasses.replace`.
    """

    _paths: PathRange
    _variables: Mapping[str, FloatArray] | None

    def __init__(
        self,
        paths: PathRange,
        ids: Sequence[str],
        weights: npt.ArrayLike,
        measure: str,
        provenance: Mapping[str, str],
        seeds: Sequence[int] = (),
        units: Sequence[int] = (),
    ) -> None:
        # Validate the header as a set with one zero per path.
        header = ScenarioSet(
            {"header": np.zeros((len(ids), 1))},
            tuple(ids),
            np.asarray(weights, dtype=np.float64),
            measure,
            provenance,
            tuple(seeds),
            tuple(units),
        )
        for name in ("ids", "weights", "measure", "provenance", "seeds", "units"):
            object.__setattr__(self, name, getattr(header, name))
        object.__setattr__(self, "_paths", paths)
        object.__setattr__(self, "_variables", None)

    @property
    def variables(self) -> Mapping[str, FloatArray]:
        held: Mapping[str, FloatArray] | None = self._variables
        if held is None:
            held = self.tile(0, len(self.ids)).variables
            object.__setattr__(self, "_variables", held)
        return held

    def tile(self, start: int, stop: int) -> ScenarioSet:
        """The paths `[start, stop)` with their ids, seeds and units, to project together.

        Its weights are equal within the tile: use this set's `weights` for statistics.
        """
        if not 0 <= start < stop <= len(self.ids):
            raise ValueError(f"paths {start} to {stop} lie outside the scenario set")
        count = stop - start
        return ScenarioSet(
            self._paths(start, stop),
            self.ids[start:stop],
            np.full(count, 1 / count),
            self.measure,
            self.provenance,
            self.seeds[start:stop],
            self.units[start:stop],
        )
