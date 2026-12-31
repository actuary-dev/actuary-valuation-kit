"""The time value of guarantees on the paths of section 1 of docs/solvency-ii.md."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path

import numpy as np
import polars as pl

from avk.assumptions.context import ScenarioVariable
from avk.esg.multi_asset import MultiAssetSettings, _correlation_root
from avk.esg.short_rate import HullWhiteRatesESG, _draws, convexity
from avk.esg.supplied import KEYS, WEIGHT, SuppliedScenarios
from avk.model.emit.common import BLOCK
from avk.model.kernel import Kernel
from avk.model.measures.stress import Array
from avk.products.participating.bindings import CODE as PARTICIPATING
from avk.products.registry import ProductFactory
from avk.products.unit_linked.bindings import SCENARIO_ASSETS
from avk.runs.blocks import parts
from avk.runs.cases import case_parameters
from avk.runs.check import CheckReport
from avk.runs.solvency_ii_cashflows import CASHFLOWS, RETURNS, on_rates, treaty_duration, values_at
from avk.runs.solvency_ii_life import (
    EVERY_POLICY,
    _future_bonuses,
    _participating_expenses,
    _surrender,
    _with_parameters,
    _with_the_treaty,
    life_cases,
)
from avk.runs.solvency_ii_settings import Guarantees
from avk.runs.stages import stage
from avk.runs.stress_capital import CHUNK_BYTES, _blocks_per_call, _grids, _lower_batch
from avk.runs.valuation import kernel_label
from avk.runtime.errors import InputError

ON_PATHS = {"UNIVERSAL_LIFE", "UNIT_LINKED", PARTICIPATING}
SOURCE = "mc_fund_return_source"
ROUNDING = 1e-9  # paths without volatility have no sampling error, and miss the curve by rounding


def _pairs(values: Array) -> Array:
    return (values[::2] + values[1::2]) / 2


def standard_error(values: Array) -> float:
    """Of the plain mean over paths that come in mirrored pairs, one after the other."""
    pairs = _pairs(values)
    return float(pairs.std(ddof=1) / np.sqrt(len(pairs)))


@dataclass(frozen=True)
class Paths:
    """Monthly growth relative to the curve, and each asset's growth relative to the path."""

    rates: Array
    assets: Mapping[str, Array] = field(default_factory=dict)
    participating_shares: str | None = None
    _fits: dict[int, tuple[Array, Array]] = field(default_factory=dict, init=False, repr=False)

    @cached_property
    def tests(self) -> dict[tuple[str, int], Array]:
        years = self.rates.shape[1] // 12
        tests = {}
        for name, factors in {"discount_ratio": self.rates, **self.assets}.items():
            if not np.isfinite(factors).all() or (factors <= 0).any():
                raise InputError(f"Guarantees: {name} needs finite positive growth factors")
            for year in sorted({min(y, years) for y in (1, 10, 30)}):
                with np.errstate(all="ignore"):
                    ratios = np.prod(factors[:, 1 : 12 * year + 1], axis=1)
                    if name == "discount_ratio":
                        ratios = 1 / ratios
                    error = standard_error(ratios)
                    mean = ratios.mean()
                if not abs(mean - 1) <= 4 * error + ROUNDING:
                    raise InputError(
                        f"Guarantees: {name} test failed at maturity {year} years "
                        f"(mean {mean}, standard error {error}). Check the paths and the curve, "
                        "or take more paths"
                    )
                tests[name, year] = ratios
        return tests

    def _fit(self, count: int) -> tuple[Array, Array]:
        """The weights of the first `count` paths by pair, and the columns of the regression that
        they equal: the ones closest to equal weights that reprice the curve."""
        if count in self._fits:
            return self._fits[count]
        n = count // 2
        ones = np.ones(n)
        ratios = [v[:count] for (name, _), v in self.tests.items() if name == "discount_ratio"]
        z = np.column_stack([ones, *(_pairs(v) - 1 for v in ratios)])
        w = None
        if n > z.shape[1]:
            target = np.zeros(z.shape[1])
            target[0] = 1
            w = np.linalg.lstsq(z.T, target, rcond=1e-9)[0]
        if w is None or not (w > 0).all():
            w, z = ones / n, ones[:, None]
        self._fits[count] = w, z
        return w, z

    def weights(self, count: int) -> Array:
        return np.repeat(self._fit(count)[0] / 2, 2) if count else np.empty(0)

    def error(self, values: Array) -> float:
        w, z = self._fit(len(values))
        if z.shape[1] == 1:
            return standard_error(values)
        pairs = _pairs(values)
        fit, _, rank, _ = np.linalg.lstsq(z, pairs, rcond=1e-9)
        residual = pairs - z @ fit
        return float(np.sqrt((residual @ residual) / (len(w) - rank) * (w @ w)))

    def notes(self, capital: int) -> list[str]:
        return [
            f"Solvency II: {label} uses equal weights for {count} paths. There are too few "
            "pairs or a fitted weight is not positive."
            for label, count in (("the best estimate", len(self.rates)), ("capital", capital))
            if count and self._fit(count)[1].shape[1] == 1
        ]


def _asset_factors(
    settings: Guarantees, folder: Path, months: int
) -> tuple[float, dict[str, Array]]:
    model = MultiAssetSettings.parse(
        dict(
            Scenarios=settings.paths,
            Seed=settings.seed,
            # Only read the matrix and volatilities. The risk-free rate here is stochastic.
            Measure="real_world",
            Assets=settings.assets,
            Correlations=settings.correlations,
        ),
        [ScenarioVariable(name, "", "", "lag", 1) for name in ("interest_rate", *SCENARIO_ASSETS)],
        folder,
    )
    vol = {asset.variable: asset.volatility for asset in model.assets}
    if "interest_rate" not in vol:
        raise InputError("Guarantees.Assets needs a row for interest_rate")
    i = list(vol).index("interest_rate")
    sigma = vol.pop("interest_rate")
    keep = np.arange(len(model.assets)) != i
    rho = model.correlation[keep, i]
    root = _correlation_root(model.correlation[np.ix_(keep, keep)] - np.outer(rho, rho))
    s = np.array(list(vol.values())) / np.sqrt(12)
    factors = {name: np.ones((settings.paths, months)) for name in vol}
    for j in range(settings.paths // 2):
        # HullWhiteRatesESG numbers its draws from one. Give each pair a separate substream.
        n0 = _draws(model.seed, j + 1, months - 1)[:, :1]
        rng = np.random.default_rng(np.random.SeedSequence(model.seed, spawn_key=(j + 1, 0)))
        z = rho * n0 + rng.standard_normal((months - 1, len(s))) @ root.T
        for offset, sign in enumerate((1, -1)):
            x = np.exp(sign * s * z - s**2 / 2)
            for values, column in zip(factors.values(), x.T, strict=True):
                values[2 * j + offset, 1:] = column
    return sigma, factors


def factors(settings: Guarantees, rates: Array, folder: Path) -> Paths:
    """One factor per projection month. Month zero is the valuation instant."""
    months = len(rates)
    if settings.file:
        file = folder / settings.file
        try:
            names = set(pl.read_parquet_schema(file)) - {*KEYS, WEIGHT}
        except (OSError, pl.exceptions.PolarsError) as exc:
            raise InputError(f"Cannot read Guarantees.File {file}: {exc}") from exc
        returns = sorted(n for n in names if n.startswith("ret_"))
        names.difference_update(returns)
        if len(names) != 1:
            raise InputError(f"{file}: supply one rate column for Guarantees")
        name = names.pop()
        source = SuppliedScenarios(
            file,
            [ScenarioVariable(n, "", "", "lag", 1) for n in (name, *returns)],
            {"Measure": "risk_neutral"},
        )
        paths = source.generate({}, months)
        if len(paths.ids) != settings.paths or not (paths.weights == paths.weights[0]).all():
            raise InputError(f"{file}: supply {settings.paths} paths with equal weights")
        result: Array = (1 + paths.variables[name]) / (1 + rates)
        result[:, 0] = 1
        assets = {n: (1 + paths.variables[n]) / (1 + paths.variables[name]) for n in returns}
        for values in assets.values():
            values[:, 0] = 1
        return Paths(result, assets, settings.participating_shares)
    a, sigma = settings.mean_reversion, settings.interest_volatility
    assets = {}
    if settings.assets:
        with np.errstate(over="ignore", invalid="ignore"):
            sigma, assets = _asset_factors(settings, folder, months)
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
            "Guarantees: check the volatility of interest rates and Mean_Reversion for this term"
        ) from exc
    return Paths(result, assets, settings.participating_shares)


@dataclass
class PathValues:
    """What one product is worth on the paths, today."""

    means: dict[str, Array]  # each policy's amounts
    net: Array  # the whole book on each path, after reinsurance
    gross: Array  # and before it
    factors: Paths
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
    paths: Paths,
    capital: int = 0,
    mass_lapse: float = 0.0,
    *,
    limit: int | None = None,
) -> PathValues:
    """Every policy on every path, and on the first `capital` paths with each change as well. An
    article chooses policies by their mean rise, so the rises are kept until all paths are done."""
    points = child.points
    assert points is not None
    count, months, size = points.frame.height, len(rates), child.config.batch_size
    flows = CASHFLOWS[factory.made_from]
    cases = life_cases(factory.made_from, 1, months) if capital else {}
    lapse = child.config.dynamic_lapse
    shocks = {
        name: {**parameters, **case_parameters(case, months, dynamic_lapse=lapse)}
        for name, case in cases.items()
    }
    participating = factory.made_from == PARTICIPATING
    if participating:
        assert paths.participating_shares is not None
        w = points.frame["F_equity_weight"][0] if count else 0.0
        child = on_rates(child, rates)
        parameters = {**parameters, "mc_bonus_rule": 1.0}
        for shock in shocks.values():
            shock["mc_bonus_rule"] = 1.0
        shares = paths.assets[paths.participating_shares]
    elif flows.units:
        mc = child.contexts["mc"]
        context = mc.model_copy(update={"params": {**mc.params, SOURCE: 1.0}})
        frame = points.frame.with_columns(
            pl.lit(0.0).alias(n) for n in points.frame.columns if n.endswith("_Alpha")
        )
        child = replace(
            child,
            contexts={**child.contexts, "mc": context},
            points=replace(points, frame=frame),
        )
    weights = paths.weights(limit or len(paths.rates))
    for_capital = paths.weights(capital)
    sources = {**flows.sources(), **(flows.extra_sources() if capital else {})}
    names = {name: kernel_label(kernel, *key) for name, key in sources.items()}
    changes = (*cases, "lapse_mass") if capital else ()
    averages = {name: np.zeros(count) for name in ("gross", "recoverable", "duration")}
    if capital and participating:
        changes = (*changes, "expense")
        averages["bonuses"] = np.zeros(count)
    result = PathValues(
        averages,
        np.zeros(len(weights)),
        np.zeros(len(weights)),
        paths,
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
        # Only the scenario variables change between paths. Lower the policies once per block.
        base = _lower_batch(child, kernel, parameters, lo, hi)
        for k, weight in enumerate(weights):
            moved = (1 + rates) * paths.rates[k] - 1
            scenarios = {
                n: moved[None, :] if n in RETURNS else v for n, v in base.scenarios.items()
            }
            for n, x in paths.assets.items():
                if n in scenarios:
                    scenarios[n] = ((1 + moved) * x[k] - 1)[None, :]
            if participating:
                fund = (1 + moved) * (w * shares[k] + 1 - w) - 1
                scenarios["par_fund_return"] = fund[None, :]
            inputs = replace(base, scenarios=scenarios)
            grid = _grids(kernel, inputs, names, batch_size=size)
            gross, net, duration = _today(factory, grid, moved)
            averages["gross"][lo:hi] += weight * gross
            averages["recoverable"][lo:hi] += weight * (gross - net)
            averages["duration"][lo:hi] += weight * duration
            if capital and participating:
                averages["bonuses"][lo:hi] += weight * _future_bonuses(grid, moved)[:, 0]
            for block in blocks:
                result.gross[k] += gross[block].sum()
                result.net[k] += net[block].sum()
            if k >= capital:
                continue
            lives, paid = _surrender(factory, {n: v[:, :1] for n, v in grid.items()}, moved)
            lives, paid = lives[:, 0], paid[:, 0]
            changed = {"lapse_mass": [np.where(lives > 0, paid, value) for value in (gross, net)]}
            if flows.expenses:
                inflation = child.contexts[flows.basis].params[flows.inflation]
                rise = _participating_expenses(grid, moved, inflation)[:, 0]
                means["expense"] += for_capital[k] * rise
                rises["expense"][k] = rise
            for name, values in shocks.items():
                moved_inputs = _with_parameters(inputs, kernel, values, name)
                shocked = _grids(kernel, moved_inputs, names, batch_size=size)
                changed[name] = _today(factory, grid, moved, shocked)
            for name, (after_gross, after_net) in changed.items():
                share = mass_lapse if name == "lapse_mass" else 1.0
                means[name] += for_capital[k] * share * (after_gross - gross)
                rises[name][k] = share * (after_net - net)
        for name in changes:
            counts = (means[name] > 0) | (name in EVERY_POLICY)
            for block in blocks:
                result.before_reinsurance[name] += float((means[name] * counts)[block].sum())
                result.losses[name] += (rises[name][:, block] * counts[block]).sum(axis=1)
    return result
