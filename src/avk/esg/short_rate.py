"""Seeded one-factor Hull-White interest-rate scenarios on the product's declared curves.

The short rate is `r(t) = f(t) + c(t) + z(t)` for `t` in years from the valuation date:

- `f` is the instantaneous forward rate of the `Reference` variable's curve. An annual
  effective rate `R` for curve year `n` gives `f = log(1 + R)` throughout that year, so the
  curve's monthly rate `(1 + R) ** (1 / 12) - 1` compounds to the curve's discount factor.
- `c(t) = sigma**2 * (1 - exp(-a * t))**2 / (2 * a**2)` fits the model to that curve.
- `z` is an Ornstein-Uhlenbeck factor, `dz = (mu - a * z) dt + sigma dW`, from `z(0) = 0`,
  with `mu = 0` under `risk_neutral` and `mu = -lambda * sigma` under `real_world`, where
  `lambda` is the market price of risk.

Curve month `j` covers months `j` to `j + 1` after the valuation date. Its factor
increment `Y(j)` is the integral of `c + z` over that month. The factor at the month ends and
its monthly integrals are sampled exactly from their joint normal distribution, so the
monthly grid adds no discretisation bias. A driven variable whose own curve gives the
deterministic monthly rate `d(j)` becomes `d(j) + (1 + d(j)) * expm1(Y(j))`, which is
`(1 + d(j)) * exp(Y(j)) - 1`: its spread over the Reference curve is kept, every driven
variable moves with the same factor, and zero volatility returns `d(j)` exactly. The
product's timing rule then places the rates on projection months.

The Reference variable has one-month lag timing, so its rate for projection month `t`
covers months `t - 1` to `t`. The numeraire is the bank account at those rates, and the
pathwise discount factor to the end of month `t` is the product of `1 / (1 + rate)` over
months 1 to `t`. Under `risk_neutral` its expectation is the curve's discount factor.

Path `k` draws two standard normals per curve month, in month order, from PCG64 seeded with
`numpy.random.SeedSequence(Seed, spawn_key=(k,))`. Its values depend only on the settings,
the curves and `k`, so any subset or order of path ids reproduces the same paths.
"""

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt

from avk.assumptions.context import ScenarioVariable
from avk.assumptions.models import InterestCurveAssumption
from avk.esg.base import DeferredScenarios, EconomicScenarioGenerator
from avk.esg.deterministic import DeterministicCurveESG, placement_index
from avk.model.data import ScenarioSet
from avk.runtime.errors import InputError

type FloatArray = npt.NDArray[np.float64]

MONTH = 1 / 12
RATE_VARIABLES = ("roi", "vroi", "reference_forward", "ifrs_current")
"""Driven by default when the product declares them."""
LOCKED_VARIABLES = ("ifrs_locked_in", "ifrs_reference_forward")
"""Bases fixed at initial recognition: they keep their deterministic curves."""
_REQUIRED = frozenset({"Scenarios", "Seed", "Measure", "Mean_Reversion", "Volatility"})
_SETTINGS = _REQUIRED | {"First_Scenario", "Reference", "Variables", "Market_Price_Of_Risk"}
_MAX_ID = 2**63 - 1
_CHUNK = 256  # paths simulated together; the values do not depend on it
_VALIDATE = 1024  # paths generated at a time to validate a deferred set
_NAME = "HullWhiteRatesESG"


def _integer(
    settings: Mapping[str, Any], name: str, minimum: int, default: int | None = None
) -> int:
    value = settings.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise InputError(f"{_NAME}: {name} must be an integer >= {minimum}")
    return value


def _number(settings: Mapping[str, Any], name: str, minimum: float | None) -> float:
    value = settings[name]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InputError(f"{_NAME}: {name} must be a finite number")
    try:
        number = float(value)
    except OverflowError:
        number = math.inf
    if not math.isfinite(number) or (minimum is not None and number < minimum):
        bound = "" if minimum is None else f" >= {minimum:g}"
        raise InputError(f"{_NAME}: {name} must be a finite number{bound}")
    return number


@dataclass(frozen=True)
class HullWhiteSettings:
    scenarios: int
    first: int
    seed: int
    measure: Literal["risk_neutral", "real_world"]
    mean_reversion: float
    volatility: float
    market_price_of_risk: float
    reference: str
    variables: tuple[str, ...]

    @classmethod
    def parse(
        cls, settings: Mapping[str, Any], declared: Sequence[ScenarioVariable]
    ) -> "HullWhiteSettings":
        unknown = set(settings) - _SETTINGS
        if unknown:
            raise InputError(f"{_NAME}: unknown Settings {sorted(map(str, unknown))}")
        missing = _REQUIRED - set(settings)
        if missing:
            raise InputError(f"{_NAME}: missing Settings {sorted(missing)}")
        scenarios = _integer(settings, "Scenarios", 1)
        first = _integer(settings, "First_Scenario", 1, default=1)
        if first > _MAX_ID - scenarios + 1:
            raise InputError(f"{_NAME}: scenario ids must not exceed {_MAX_ID}")
        seed = _integer(settings, "Seed", 0)
        measure = settings["Measure"]
        if measure not in ("risk_neutral", "real_world"):
            raise InputError(f"{_NAME}: Measure must be risk_neutral or real_world")
        mean_reversion = _number(settings, "Mean_Reversion", 0.0)
        volatility = _number(settings, "Volatility", 0.0)
        price = 0.0
        if measure == "real_world":
            if "Market_Price_Of_Risk" not in settings:
                raise InputError(f"{_NAME}: Market_Price_Of_Risk is required under real_world")
            price = _number(settings, "Market_Price_Of_Risk", None)
        elif "Market_Price_Of_Risk" in settings:
            raise InputError(f"{_NAME}: Market_Price_Of_Risk is allowed only under real_world")

        by_name = {variable.name: variable for variable in declared}
        reference = settings.get("Reference", "reference_forward")
        if not isinstance(reference, str) or reference not in by_name:
            raise InputError(f"{_NAME}: Reference must name a declared variable")
        if by_name[reference].timing != "lag" or by_name[reference].months != 1:
            raise InputError(
                f"{_NAME}: Reference {reference} must use one-month lag timing, so that the "
                "rate for month t covers months t - 1 to t"
            )
        if "Variables" in settings:
            names = settings["Variables"]
            if (
                not isinstance(names, list)
                or not names
                or any(not isinstance(name, str) for name in names)
            ):
                raise InputError(f"{_NAME}: Variables must list declared variable names")
            if len(set(names)) != len(names):
                raise InputError(f"{_NAME}: Variables must be unique")
            undeclared = sorted(set(names) - by_name.keys())
            if undeclared:
                raise InputError(f"{_NAME}: Variables lists undeclared variables {undeclared}")
            locked = sorted(set(names) & set(LOCKED_VARIABLES))
            if locked:
                raise InputError(f"{_NAME}: {locked} keep their locked-in deterministic basis")
            if reference not in names:
                raise InputError(f"{_NAME}: Variables must include the Reference {reference}")
        else:
            names = [name for name in RATE_VARIABLES if name in by_name]
        for name in names:
            if by_name[name].timing == "fiscal_lead":
                raise InputError(
                    f"{_NAME}: {name} has fiscal_lead timing, which would place a "
                    "driven rate before the month it covers"
                )
        variables = tuple(variable.name for variable in declared if variable.name in names)
        return cls(
            scenarios,
            first,
            seed,
            measure,
            mean_reversion,
            volatility,
            price,
            reference,
            variables,
        )

    def ids(self) -> range:
        return range(self.first, self.first + self.scenarios)

    def as_json(self) -> str:
        settings: dict[str, Any] = {
            "Scenarios": self.scenarios,
            "First_Scenario": self.first,
            "Seed": self.seed,
            "Measure": self.measure,
            "Mean_Reversion": self.mean_reversion,
            "Volatility": self.volatility,
            "Reference": self.reference,
            "Variables": list(self.variables),
        }
        if self.measure == "real_world":
            settings["Market_Price_Of_Risk"] = self.market_price_of_risk
        return json.dumps(settings, sort_keys=True)


def _ratio1(y: float) -> float:
    """`(1 - exp(-y)) / y`."""
    return 1.0 if y == 0 else -math.expm1(-y) / y


def _ratio2(y: float) -> float:
    """`(y - 1 + exp(-y)) / y**2`, by its series near zero."""
    if y < 0.5:
        return math.fsum((-y) ** (n - 2) / math.factorial(n) for n in range(2, 32))
    return (math.expm1(-y) + y) / y**2


def _ratio3(y: float) -> float:
    """`(y - 3/2 + 2 exp(-y) - exp(-2y) / 2) / y**3`, by its series near zero."""
    if y < 0.5:
        return math.fsum(
            (-1) ** (n + 1) * (2 ** (n - 1) - 2) * y ** (n - 3) / math.factorial(n)
            for n in range(3, 40)
        )
    return (y - 1.5 + 2 * math.exp(-y) - math.exp(-2 * y) / 2) / y**3


def integral_variance(mean_reversion: float, volatility: float, years: float) -> float:
    """Variance of the integral of `z` from the valuation date to `years`."""
    return volatility**2 * years**3 * _ratio3(mean_reversion * years)


@dataclass(frozen=True)
class MonthlyScheme:
    """Exact one-month transition of the factor `z` and its integral `J` over the month.

    `z(j + 1) = decay * z(j) + state_drift + e1` and
    `J(j) = slope * z(j) + integral_drift + e2`, where `(e1, e2)` is normal with
    `e1 = l00 * N1` and `e2 = l10 * N1 + l11 * N2` for independent standard normals.
    """

    decay: float
    slope: float
    state_drift: float
    integral_drift: float
    l00: float
    l10: float
    l11: float

    @classmethod
    def build(cls, mean_reversion: float, volatility: float, drift: float) -> "MonthlyScheme":
        h, y = MONTH, mean_reversion * MONTH
        ratio = _ratio1(y)
        state_variance = volatility**2 * h * _ratio1(2 * y)
        covariance = volatility**2 * h**2 * ratio**2 / 2
        l00 = l10 = l11 = 0.0
        if state_variance > 0:
            l00 = math.sqrt(state_variance)
            l10 = covariance / l00
            l11 = math.sqrt(max(integral_variance(mean_reversion, volatility, h) - l10**2, 0.0))
        return cls(
            math.exp(-y), h * ratio, drift * h * ratio, drift * h**2 * _ratio2(y), l00, l10, l11
        )


def convexity(mean_reversion: float, volatility: float, horizon: int) -> FloatArray:
    """The integral of `c` over each curve month: half the growth of `integral_variance`."""
    totals = [
        integral_variance(mean_reversion, volatility, month / 12) / 2
        for month in range(horizon + 1)
    ]
    return np.diff(np.array(totals, dtype=np.float64))


def _draws(seed: int, path: int, horizon: int) -> FloatArray:
    sequence = np.random.SeedSequence(seed, spawn_key=(path,))
    return np.random.Generator(np.random.PCG64(sequence)).standard_normal((horizon, 2))


class HullWhiteRatesESG(EconomicScenarioGenerator):
    """Risk-neutral or real-world rate paths from one Hull-White factor."""

    SETTINGS = _SETTINGS

    def __init__(
        self,
        variables: Sequence[ScenarioVariable],
        settings: Mapping[str, Any],
        *,
        base: Path | None = None,
    ) -> None:
        self.baseline = DeterministicCurveESG(variables)
        self.settings = HullWhiteSettings.parse(settings, variables)
        self.provenance = {
            "generator": _NAME,
            "version": "1",
            "settings": self.settings.as_json(),
        }

    def factor(self, horizon: int, start: int = 0, stop: int | None = None) -> FloatArray:
        """`Y(j)` for the paths in positions `[start, stop)` (rows, in id order) and every
        curve month (columns)."""
        settings = self.settings
        scheme = MonthlyScheme.build(
            settings.mean_reversion,
            settings.volatility,
            -settings.market_price_of_risk * settings.volatility,
        )
        drift = convexity(settings.mean_reversion, settings.volatility, horizon)
        ids = settings.ids()[start:stop]
        result = np.empty((len(ids), horizon))
        for first in range(0, len(ids), _CHUNK):
            chunk = ids[first : first + _CHUNK]
            draws = np.stack([_draws(settings.seed, path, horizon) for path in chunk])
            state_shock = scheme.l00 * draws[:, :, 0]
            integral_shock = scheme.l10 * draws[:, :, 0] + scheme.l11 * draws[:, :, 1]
            state = np.zeros(len(chunk))
            block = result[first : first + len(chunk)]
            # Elementwise IEEE arithmetic: each path's values do not depend on its chunk.
            for month in range(horizon):
                block[:, month] = (
                    state * scheme.slope
                    + scheme.integral_drift
                    + integral_shock[:, month]
                    + drift[month]
                )
                state = state * scheme.decay + scheme.state_drift + state_shock[:, month]
        return result

    def generate_paths(
        self, curves: Mapping[str, InterestCurveAssumption], horizon: int, start: int, stop: int
    ) -> dict[str, FloatArray]:
        """Generate only the paths in positions `[start, stop)`, in id order."""
        settings = self.settings
        if not 0 <= start < stop <= settings.scenarios:
            raise ValueError(f"paths {start} to {stop} lie outside the scenario set")
        baseline = self.baseline.generate(curves, horizon)
        # Overflow becomes a non-finite rate, which the check below reports.
        with np.errstate(over="ignore", invalid="ignore"):
            growth = self.factor(horizon, start, stop)
            for row in growth:
                np.expm1(row, out=row)  # one contiguous path at a time
        count = stop - start
        ids = settings.ids()[start:stop]
        paths = {
            name: np.repeat(values, count, axis=0) for name, values in baseline.variables.items()
        }
        months = np.arange(horizon)
        for variable in self.baseline.variables:
            if variable.name not in settings.variables:
                continue
            curve = curves[variable.curve]
            index = placement_index(horizon, variable, curve.valuation_month)
            placed = index >= 0
            if (months[placed] - index[placed] < 1).any():
                raise InputError(
                    f"{_NAME}: {variable.name} timing places a driven rate before the "
                    "month it covers"
                )
            rate = curve.monthly(horizon)[:, curve.column(variable.column)]
            with np.errstate(over="ignore", invalid="ignore"):
                raw = rate + (1 + rate) * growth
            values = np.zeros((count, horizon))
            values[:, placed] = raw[:, index[placed]]
            valid = np.isfinite(values) & (values > variable.lower_bound)
            if not valid.all():
                row, month = np.argwhere(~valid)[0]
                raise InputError(
                    f"{_NAME}: {variable.name} is not finite or not above "
                    f"{variable.lower_bound:g} in scenario {ids[row]}, month {month}; "
                    "the Volatility is too high for this horizon"
                )
            paths[variable.name] = values
        return paths

    def _header(
        self, curves: Mapping[str, InterestCurveAssumption], horizon: int
    ) -> dict[str, Any]:
        settings = self.settings
        count = settings.scenarios
        return {
            "ids": tuple(str(path) for path in settings.ids()),
            "weights": np.full(count, 1 / count),
            "measure": settings.measure,
            "provenance": {**self.baseline.generate(curves, horizon).provenance, **self.provenance},
            "seeds": (settings.seed,) * count,
            "units": tuple(range(count)),
        }

    def generate(self, curves: Mapping[str, InterestCurveAssumption], horizon: int) -> ScenarioSet:
        variables = self.generate_paths(curves, horizon, 0, self.settings.scenarios)
        return ScenarioSet(variables, **self._header(curves, horizon))

    def generate_deferred(
        self, curves: Mapping[str, InterestCurveAssumption], horizon: int
    ) -> DeferredScenarios:
        """Validate every path now, a range at a time, and keep none of them."""
        count = self.settings.scenarios
        for start in range(0, count, _VALIDATE):
            self.generate_paths(curves, horizon, start, min(count, start + _VALIDATE))
        return DeferredScenarios(
            partial(self.generate_paths, curves, horizon), **self._header(curves, horizon)
        )
