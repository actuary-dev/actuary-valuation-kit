"""Measure how much of each product is reached by an isolated case shock."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.analysis.contributions import Measure, OrderedSum, product_measures
from avk.analysis.output_paths import protect_inputs, run_input_paths
from avk.analysis.projection import Array, ProductCase, base_product_cases, project_case
from avk.model.emit.common import BLOCK
from avk.model.executor import OutputRequest
from avk.products.shock_scope import ShockChannel
from avk.runs.cases import Case, Shock
from avk.runs.check import check
from avk.runs.config import RunConfig
from avk.runtime.errors import ConfigError, OutputError

Mask = npt.NDArray[np.bool_]
SCHEMA = {
    "Product": pl.String,
    "Case": pl.String,
    "Shock": pl.String,
    "Side": pl.String,
    "Rate_Source": pl.String,
    "Policies": pl.Int64,
    "Affected_Policies": pl.Int64,
    "Amount_At_Risk_Years": pl.Float64,
    "Affected_Amount_At_Risk_Years": pl.Float64,
    "Affected_Share": pl.Float64,
    "Effect_Measure": pl.String,
    "Effect_Base": pl.Float64,
    "Effect_Shocked": pl.Float64,
    "Effect_Change": pl.Float64,
}
MONTH = "policy_month"  # positive once cover has started
OVERRIDES = "Case overrides are outside this report. Each shock is applied to the base inputs."
DEFINITIONS = {
    "Policies": "Policies on cover with positive base exposure times opening lives in the window.",
    "Affected_Policies": "Eligible policies whose rate differs in at least one eligible month.",
    "Amount_At_Risk_Years": "Base exposure times base opening lives, summed and divided by 12.",
    "Affected_Amount_At_Risk_Years": "Amount at risk years in eligible months with a rate change.",
    "Affected_Share": "Affected amount at risk years divided by amount at risk years.",
    "Effects": "Best-estimate totals in eligible months, with one row per effect measure.",
    "Window": "Months covered by the shock, excluding month zero.",
    "Fallback": "Without a channel, policies with any step-1 headline change out of all policies.",
    "Overrides": OVERRIDES,
}


@dataclass(frozen=True)
class ShockScope:
    """Exposure and effects by shock, with scope warnings and any written files."""

    rows: pl.DataFrame
    warnings: tuple[str, ...]
    files: tuple[Path, ...] = ()


class _Reach:
    """Accumulate one rate source in fixed blocks of policies."""

    def __init__(self, channel: ShockChannel) -> None:
        self.source_policies = 0
        self.policies = 0
        self.affected = 0
        self.amount = OrderedSum()
        self.affected_amount = OrderedSum()
        self.effects = {effect: (OrderedSum(), OrderedSum()) for effect in channel.effects}
        self.undefined = dict.fromkeys(channel.effects, 0)

    def add(
        self,
        members: Mask,
        weight: Array,
        eligible: Mask,
        affected: Mask,
        effects: dict[str, tuple[Array, Array]],
    ) -> None:
        self.source_policies += int(members.sum())
        eligible = eligible & members[:, None]
        affected = affected & members[:, None]
        self.policies += int(eligible.any(axis=1).sum())
        self.affected += int(affected.any(axis=1).sum())
        self.amount.add(np.where(eligible, weight, 0.0).sum(axis=1) / 12)
        self.affected_amount.add(np.where(affected, weight, 0.0).sum(axis=1) / 12)
        for effect, values in effects.items():
            missing = eligible & (np.isnan(values[0]) | np.isnan(values[1]))
            self.undefined[effect] += int(missing.any(axis=1).sum())
            for total, value in zip(self.effects[effect], values, strict=True):
                total.add(np.where(eligible, value, 0.0).sum(axis=1))

    def rows(self, side: str, source: str) -> Iterator[tuple[object, ...]]:
        amount, affected = self.amount.value(), self.affected_amount.value()
        share = affected / amount if amount else None
        for name, (before, after) in self.effects.items():
            base, changed = before.value(), after.value()
            yield (
                side,
                source,
                self.policies,
                self.affected,
                amount,
                affected,
                share,
                name,
                base,
                changed,
                changed - base,
            )


def _window(shock: Shock, months: int) -> Mask:
    covered = np.zeros(months, dtype=bool)
    for window in shock.windows or (shock,):
        stop = months if window.end is None else window.end + 1
        covered[max(1, window.start or 1) : stop] = True
    return covered


def _different(before: Array, after: Array) -> Mask:
    return np.asarray((before != after) & ~(np.isnan(before) & np.isnan(after)))


def _channel_rows(
    base: ProductCase, changed: ProductCase, shock: Shock, channels: tuple[ShockChannel, ...]
) -> tuple[list[tuple[object, ...]], bool, dict[str, int]]:
    names = dict.fromkeys(
        name
        for channel in channels
        for name in (channel.rate, channel.exposure, channel.lives, *channel.effects)
    )
    names[MONTH] = None
    request = OutputRequest(grids=tuple(base.label(name, "be") for name in names))
    covered = _window(shock, base.months)
    groups = [
        {source: _Reach(channel) for source in (("flat", "table") if channel.flat else ("table",))}
        for channel in channels
    ]
    sides_differ = False
    for start, stop in base.ranges(BLOCK):
        before = base.project(start, stop, request).grids
        after = before if changed is base else changed.project(start, stop, request).grids
        assert before is not None and after is not None
        grids = dict(zip(names, zip(before[0], after[0], strict=True), strict=True))
        reached: dict[str, Mask] = {}
        for channel, sources in zip(channels, groups, strict=True):
            weight = grids[channel.exposure][0] * grids[channel.lives][0]
            eligible = (weight > 0) & covered & (grids[MONTH][0] > 0)
            affected = eligible & _different(*grids[channel.rate])
            if channel.side in reached:
                reached[channel.side] |= affected
            else:
                reached[channel.side] = affected
            flat = np.zeros(stop - start, dtype=bool)
            if channel.flat is not None:
                field, value = channel.flat
                flat = base.points.frame[field].slice(start, stop - start).to_numpy() == value
            effects = {effect: grids[effect] for effect in channel.effects}
            for source, reach in sources.items():
                reach.add(flat if source == "flat" else ~flat, weight, eligible, affected, effects)
        if "direct" in reached and "ceded" in reached:
            sides_differ |= bool(np.any(reached["direct"] != reached["ceded"]))
    rows = [
        row
        for channel, sources in zip(channels, groups, strict=True)
        for source, reach in sources.items()
        if reach.source_policies or len(sources) == 1
        for row in reach.rows(channel.side, source)
    ]
    undefined: dict[str, int] = {}
    for sources in groups:
        for reach in sources.values():
            for effect, count in reach.undefined.items():
                undefined[effect] = undefined.get(effect, 0) + count
    return rows, sides_differ, {effect: count for effect, count in undefined.items() if count}


def _headline(measure: Measure, columns: dict[str, Array]) -> Array:
    value = columns[measure.labels[0]]
    if len(measure.labels) == 1:
        return value
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.asarray(measure.sign * value / columns[measure.labels[1]])


def _headline_row(base: ProductCase, changed: ProductCase) -> tuple[object, ...]:
    if changed is base:
        return ("all", "all", base.policies, 0, None, None, None, None, None, None, None)
    measures = product_measures(base, None)
    labels = tuple(dict.fromkeys(label for measure in measures for label in measure.labels))
    request = OutputRequest(slices=tuple((label, 1) for label in labels))
    count = 0
    for start, stop in base.ranges(BLOCK):
        before = dict(zip(labels, base.project(start, stop, request).slices[0], strict=True))
        after = dict(zip(labels, changed.project(start, stop, request).slices[0], strict=True))
        affected = np.zeros(stop - start, dtype=bool)
        for measure in measures:
            affected |= _different(_headline(measure, before), _headline(measure, after))
        count += int(affected.sum())
    return ("all", "all", base.policies, count, None, None, None, None, None, None, None)


def _isolated(case: Case) -> Iterator[tuple[str, Shock | None, Case]]:
    for name, shock in case.shocks.items():
        yield name, shock, Case(case.name, {name: shock})
    if case.mass_lapse:
        yield "mass_lapse", None, Case(case.name, {}, mass_lapse=case.mass_lapse)


def _warnings(
    rows: pl.DataFrame, label: str, differs: bool, undefined: dict[str, int]
) -> Iterator[str]:
    for effect, count in undefined.items():
        yield (
            f"{label}: {effect} is undefined for {count} policies, before or after the shock. "
            "The totals count them as zero."
        )
    for side in ("direct", "ceded"):
        exposed = rows.filter((pl.col("Side") == side) & (pl.col("Policies") > 0))
        if exposed.is_empty() or exposed["Affected_Policies"].max() != 0:
            continue
        flat = exposed.filter(pl.col("Rate_Source") == "flat")
        message = f"{label} moves no {side} rate despite exposure."
        if exposed["Effect_Change"].fill_null(0.0).abs().max():
            message += " Its cashflows change only with the lives that reach later months."
        if not flat.is_empty():
            count = int(flat["Policies"][0])
            message += f" There are {count} exposed policies on flat rates."
            message += " The shock does not move flat rates."
        yield message
    if differs:
        yield f"{label} reaches different policy-months on the direct and ceded sides."


def shock_scope(
    config: str | Path | RunConfig,
    *,
    case: str | None = None,
    output: str | Path | None = None,
    root: str | Path | None = None,
) -> ShockScope:
    """Project each case shock on its own and report its reach across the base book."""
    report = check(config, root=root)
    if report.config.run_type not in ("Valuation", "Sensitivities"):
        raise ConfigError("Shock scope needs a Valuation or Sensitivities run file")
    if not report.cases:
        raise ConfigError("Shock scope needs at least one named case in the run file")
    named = {item.name: item for item in report.cases}
    if case is not None and case not in named:
        raise ConfigError(f"Shock scope: no case {case!r} in the run file; it has {list(named)}")
    selected = (named[case],) if case is not None else report.cases
    files: tuple[Path, ...] = ()
    if output is not None:
        folder = Path(output).resolve()
        csv, summary = folder / "shock_scope.csv", folder / "shock_scope.json"
        files = (csv, summary)
        protect_inputs(files, run_input_paths(report, root))
    products = base_product_cases(report, purpose="Shock scope")
    tables = []
    warnings = []
    for item in selected:
        if item.overrides:
            warnings.append(f"{item.name}. {OVERRIDES}")
        for name, shock, isolated in _isolated(item):
            label = f"{item.name} / {name}"
            neutral = shock is not None and all(
                window.additive == 0 and window.multiplicative == 1
                for window in shock.windows or (shock,)
            )
            affected = False
            for code, base in products.items():
                changed = base if neutral else project_case(base, isolated)
                channels = base.factory.shock_channels.get(name, ())
                if shock is not None and channels:
                    entries, differs, undefined = _channel_rows(base, changed, shock, channels)
                else:
                    entries, differs, undefined = [_headline_row(base, changed)], False, {}
                table = pl.DataFrame(
                    [(code, item.name, name, *row) for row in entries], schema=SCHEMA, orient="row"
                )
                tables.append(table)
                affected |= bool(table["Affected_Policies"].max())
                warnings.extend(_warnings(table, f"{code} {label}", differs, undefined))
            if neutral:
                warnings.append(f"{label} is neutral (multiplier 1 and addition 0).")
            elif not affected:
                warnings.append(f"{label} changes nothing in the reported scope.")

    rows = pl.concat(tables) if tables else pl.DataFrame(schema=SCHEMA)
    if files:
        csv, summary = files
        try:
            csv.parent.mkdir(parents=True, exist_ok=True)
            rows.write_csv(csv)
            summary.write_text(
                json.dumps(
                    {"rows": rows.to_dicts(), "warnings": warnings, "definitions": DEFINITIONS},
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            raise OutputError(f"Cannot write shock scope to {csv.parent}: {exc}") from exc
    return ShockScope(rows, tuple(warnings), files)
