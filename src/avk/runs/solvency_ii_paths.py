"""Universal life on the interest paths of section 1 of docs/solvency-ii.md."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import polars as pl

from avk.assumptions.context import ScenarioVariable
from avk.esg.short_rate import HullWhiteRatesESG, convexity
from avk.esg.supplied import KEYS, WEIGHT, SuppliedScenarios
from avk.model.emit.common import BLOCK
from avk.model.kernel import Kernel
from avk.model.measures.stress import Array
from avk.products.registry import ProductFactory
from avk.runs.blocks import parts
from avk.runs.cases import case_parameters
from avk.runs.check import CheckReport
from avk.runs.solvency_ii_cashflows import CASHFLOWS, on_rates, treaty_duration, values_at
from avk.runs.solvency_ii_life import EVERY_POLICY, _with_parameters, _with_the_treaty, life_cases
from avk.runs.solvency_ii_settings import Guarantees
from avk.runs.stages import stage
from avk.runs.stress_capital import CHUNK_BYTES, _blocks_per_call, _grids, _lower_batch
from avk.runs.valuation import kernel_label
from avk.runtime.errors import InputError

UNIVERSAL = "UNIVERSAL_LIFE"
ROUNDING = 1e-9  # paths without volatility have no sampling error, and miss the curve by rounding


def standard_error(values: Array) -> float:
    """Of the mean over paths that come in mirrored pairs, one after the other."""
    pairs = (values[::2] + values[1::2]) / 2
    return float(pairs.std(ddof=1) / np.sqrt(len(pairs)))


def factors(settings: Guarantees, rates: Array, folder: Path) -> Array:
    """One factor per projection month. Month zero is the valuation instant."""
    months = len(rates)
    if settings.file:
        file = folder / settings.file
        try:
            names = set(pl.read_parquet_schema(file)) - {*KEYS, WEIGHT}
        except (OSError, pl.exceptions.PolarsError) as exc:
            raise InputError(f"Cannot read Guarantees.File {file}: {exc}") from exc
        if len(names) != 1:
            raise InputError(f"{file}: supply one rate column for Guarantees")
        name = names.pop()
        source = SuppliedScenarios(
            file, [ScenarioVariable(name, "", "", "lag", 1)], {"Measure": "risk_neutral"}
        )
        paths = source.generate({}, months)
        if len(paths.ids) != settings.paths or not (paths.weights == paths.weights[0]).all():
            raise InputError(f"{file}: supply {settings.paths} paths with equal weights")
        result: Array = (1 + paths.variables[name]) / (1 + rates)
        result[:, 0] = 1
        return result
    a, sigma = settings.mean_reversion, settings.interest_volatility
    assert a is not None and sigma is not None
    generator = HullWhiteRatesESG(
        [ScenarioVariable("reference_forward", "", "", "lag", 1)],
        {
            "Scenarios": settings.paths // 2,
            "Seed": settings.seed,
            "Mean_Reversion": a,
            "Volatility": sigma,
            "Measure": "risk_neutral",
        },
    )
    # factor uses MonthlyScheme and the ESG's seeded draws. Mirror only the random part.
    result = np.ones((settings.paths, months))
    try:
        with np.errstate(over="raise", invalid="raise"):
            y = generator.factor(months - 1)
            result[::2, 1:] = np.exp(y)
            result[1::2, 1:] = np.exp(2 * convexity(a, sigma, months - 1) - y)
    except (OverflowError, FloatingPointError) as exc:
        raise InputError(
            "Check Guarantees.Interest_Volatility and Mean_Reversion for this term"
        ) from exc
    return result


def path_tests(paths: Array) -> dict[int, Array]:
    """Discount ratios on the available months, in consecutive pairs."""
    if not np.isfinite(paths).all() or (paths <= 0).any():
        raise InputError("Guarantees: every monthly growth factor must be finite and positive")
    years = paths.shape[1] // 12
    tests = {}
    for year in sorted({min(y, years) for y in (1, 10, 30)}):
        with np.errstate(all="ignore"):
            ratios = 1 / np.prod(paths[:, 1 : 12 * year + 1], axis=1)
            error = standard_error(ratios)
            mean = ratios.mean()
        if not abs(mean - 1) <= 4 * error + ROUNDING:  # also when either is not a number
            raise InputError(
                f"Guarantees: discount test failed at maturity {year} years "
                f"(mean {mean}, standard error {error}). Check the paths and curve"
            )
        tests[year] = ratios
    return tests


@dataclass
class PathValues:
    """What one product is worth on the paths, today."""

    means: dict[str, Array]  # each policy's amounts
    net: Array  # the whole book on each path, after reinsurance
    gross: Array  # and before it
    capital: int  # the number of paths that the changes use
    # The rise after each change, on each path, for the policies that count; before
    # reinsurance only its mean.
    losses: dict[str, Array] = field(default_factory=dict)
    before_reinsurance: dict[str, float] = field(default_factory=dict)


def _today(
    factory: ProductFactory,
    grid: Mapping[str, Array],
    rates: Array,
    changed: Mapping[str, Array] | None = None,
) -> list[Array]:
    """Each policy's value today before and after reinsurance, and the treaty's duration; after a
    change, its values alone. In small parts, which need no new memory each time."""
    found: list[tuple[Array, ...]] = []
    with stage("measurement"):
        for part in parts(0, len(next(iter(grid.values())))):
            own = {name: column[slice(*part)] for name, column in grid.items()}
            if changed is None:
                duration = treaty_duration(factory, own, rates)
                found.append((*values_at(factory, own, rates, 0), duration))
            else:
                after = {name: column[slice(*part)] for name, column in changed.items()}
                found.append(values_at(factory, _with_the_treaty(factory, own, after), rates, 0))
        return [np.concatenate(arrays) for arrays in zip(*found, strict=True)]


def project_paths(
    child: CheckReport,
    factory: ProductFactory,
    kernel: Kernel,
    parameters: Mapping[str, float | Array],
    rates: Array,
    paths: Array,
    capital: int = 0,
    mass_lapse: float = 0.0,
) -> PathValues:
    """Every policy on every path, and on the first `capital` paths with each change as well. An
    article chooses policies by their mean rise, so the rises are kept until all paths are done."""
    assert child.points is not None
    count, months, size = child.points.frame.height, len(rates), child.config.batch_size
    flows = CASHFLOWS[factory.made_from]
    cases = life_cases(factory.made_from, 1, months) if capital else {}
    lapse = child.config.dynamic_lapse
    shocks = {
        name: {**parameters, **case_parameters(case, months, dynamic_lapse=lapse)}
        for name, case in cases.items()
    }
    sources = {**flows.sources(), **(flows.extra_sources() if capital else {})}
    names = {name: kernel_label(kernel, *key) for name, key in sources.items()}
    changes = (*cases, "lapse_mass") if capital else ()
    result = PathValues(
        {name: np.zeros(count) for name in ("gross", "recoverable", "duration")},
        np.zeros(len(paths)),
        np.zeros(len(paths)),
        capital,
        {name: np.zeros(capital) for name in changes},
        dict.fromkeys(changes, 0.0),
    )
    kept = CHUNK_BYTES // (8 * BLOCK * max(1, capital * len(changes)))
    chunk = BLOCK * max(1, min(kept, _blocks_per_call(2 * len(names), months)))
    for lo in range(0, count, chunk):
        hi = min(count, lo + chunk)
        blocks = [slice(at, at + BLOCK) for at in range(0, hi - lo, BLOCK)]
        rises = {name: np.zeros((capital, hi - lo)) for name in changes}
        means = {name: np.zeros(hi - lo) for name in changes}  # of the rise before reinsurance
        for k, factor in enumerate(paths):
            moved = (1 + rates) * factor - 1
            inputs = _lower_batch(on_rates(child, moved), kernel, parameters, lo, hi)
            grid = _grids(kernel, inputs, names, batch_size=size)
            gross, net, duration = _today(factory, grid, moved)
            for name, amounts in zip(result.means, (gross, gross - net, duration), strict=True):
                result.means[name][lo:hi] += amounts
            for block in blocks:
                result.gross[k] += gross[block].sum()
                result.net[k] += net[block].sum()
            if k >= capital:
                continue
            lives = grid["lives_end"][:, 0]
            paid = lives * grid["surrender_value_pp"][:, 0]
            changed = {"lapse_mass": [np.where(lives > 0, paid, value) for value in (gross, net)]}
            for name, values in shocks.items():
                moved_inputs = _with_parameters(inputs, kernel, values)
                shocked = _grids(kernel, moved_inputs, names, batch_size=size)
                changed[name] = _today(factory, grid, moved, shocked)
            for name, (after_gross, after_net) in changed.items():
                share = mass_lapse if name == "lapse_mass" else 1.0
                means[name] += share * (after_gross - gross) / capital
                rises[name][k] = share * (after_net - net)
        for name in changes:
            counts = (means[name] > 0) | (name in EVERY_POLICY)
            for block in blocks:
                result.before_reinsurance[name] += float((means[name] * counts)[block].sum())
                result.losses[name] += (rises[name] * counts)[:, block].sum(axis=1)
    for amounts in result.means.values():
        amounts /= len(paths)
    return result
