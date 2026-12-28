"""Explain the change in a headline figure between two valuations.

The opening and the closing run file value the same product at two dates. The walk between
them has a disclosed order, reproduces both ends and leaves nothing out. With `s` the
headline step and `m` the months between the two dates:

1. **Expected movement.** What the opening run itself expects `m` months later: its value at
   step `s + m` less its value at step `s`.
2. **Policies.** The closing policy file is valued at the closing date on the whole opening
   basis and set beside the opening run's expected value, policy by policy. Policies that left
   lose their expected value; new business and policies added in force bring their value;
   continuing policies bring their value less what was expected. That part has three lines:
   being in force although some exits were expected, changed contract data, and what counts
   from the valuation date and so starts again: annual curves and expense inflation.
3. **Basis changes.** The inputs that differ are then switched to the closing basis one step
   at a time: parameters first, then economic curves, or in an order the caller gives. Each
   effect is the figure after the step less the figure before it. Its size depends on its place
   in the order: `interactions` also values each step alone from the same starting point, and
   the interaction is the difference.

The last step holds every closing input, so the walk ends at the closing run's own figure bit
for bit. What is left over is the residual. It is rounding, and it is always shown. Figures
reported at the time can be given too: what AVK does not reproduce of them has its own line.

A book ratio does not add up over policies, so its policy effect is one line.

The walk explains a difference in a stated order. It does not prove a cause, and the policy
effects compare values with expected values, not the cash of the period.
"""

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
import polars as pl

from avk.analysis.contributions import (
    SUM,
    ZERO_DENOMINATOR,
    Measure,
    product_measures,
    published_figures,
    published_path,
    same_bits,
    write_contributions,
)
from avk.analysis.movement_policies import (
    RESTARTED,
    expected_lives,
    group_effects,
    magnitude,
    policy_lines,
    require_same_currency,
    undefined_policies,
    write_policy_effects,
)
from avk.analysis.output_paths import named_input_paths, protect_inputs, run_input_paths
from avk.analysis.projection import ProductCase, output_folder, product_cases
from avk.assumptions.models import InterestCurveAssumption
from avk.inputs.registry import Location
from avk.model.executor import OutputRequest
from avk.products.registry import ProductRegistry
from avk.products.term.factory import TermFactory
from avk.runs.config import RunConfig, load_run_config
from avk.runs.valuation import BASE
from avk.runtime.errors import ConfigError, InputError, OutputError

PURPOSE = "A movement explanation"
# Settings that change a value without being an input: the two run files must agree on them.
SETTINGS = ("projection_term", "fiscal_start_month", "dynamic_lapse", "device")
NOTES = (
    "Effects follow the order shown; another order gives other sizes for the same change",
    "Policy effects compare values with the values the opening run expected, not the cash of "
    "the period",
)
RESTART_NOTE = (
    "annual curves, expense inflation and IFRS renewal expense years count from the valuation "
    "date; so does the opening balance of a monthly flow"
)
WALK = {
    "Product": pl.String,
    "Measure": pl.String,
    "Order": pl.Int64,
    "Step": pl.String,
    "Category": pl.String,
    "Effect": pl.Float64,
    "Value_After": pl.Float64,
    "Alone": pl.Float64,
    "Interaction": pl.Float64,
    "Policies": pl.Int64,
    "Inputs": pl.String,
    "Note": pl.String,
}


@dataclass(frozen=True)
class MovementStep:
    """Inputs switched together to the closing basis: a name, a category, logical names."""

    name: str
    category: str
    inputs: tuple[str, ...]


@dataclass(frozen=True)
class MovementExplanation:
    """The walk from the opening to the closing figures, with its policies and residuals."""

    product: str
    months: int
    walk: pl.DataFrame
    residuals: pl.DataFrame
    groups: pl.DataFrame | None
    data_changes: Mapping[str, int]  # continuing policies whose contract column differs
    files: tuple[Path, ...]
    notes: tuple[str, ...] = NOTES

    @property
    def reconciled(self) -> bool:
        """Every available residual is within the rounding of the sums it comes from."""
        return bool(self.residuals["Within_Rounding"].drop_nulls().all())


# The two sides ---------------------------------------------------------------------------


def _changed(cfg: RunConfig, **changes: Any) -> RunConfig:
    copy = cfg.model_copy(update=changes)
    copy._path = cfg._path
    return copy


def _base_run(cfg: RunConfig, product: str | None) -> RunConfig:
    """The base valuation of one product of a run file; its cases play no part."""
    if cfg.run_type not in ("Valuation", "Sensitivities"):
        raise ConfigError(f"{PURPOSE} needs Valuation run files, not {cfg.run_type}")
    codes = cfg.products_to_run if product is None else (product,)
    if len(codes) != 1 or codes[0] not in cfg.products_to_run:
        raise ConfigError(f"{PURPOSE} covers one product: name one of {list(cfg.products_to_run)}")
    if not isinstance(ProductRegistry.default().for_code(codes[0]), TermFactory):
        raise ConfigError(f"{PURPOSE} supports TERM and products made from it, not {codes[0]}")
    return _changed(
        cfg,
        run_type="Valuation",
        products_to_run=codes,
        cases=None,
        scenario_summary=None,
        output_request=None,
        output_seriatim_cf_flag=0,
    )


def _months_between(opening: RunConfig, closing: RunConfig) -> int:
    a, b = opening.valuation_date, closing.valuation_date
    if b < a:
        raise ConfigError(f"{PURPOSE}: the closing date {b} is before the opening date {a}")
    return (b.year - a.year) * 12 + b.month - a.month


def _require_same_settings(opening: RunConfig, closing: RunConfig) -> None:
    different = [name for name in SETTINGS if getattr(opening, name) != getattr(closing, name)]
    scenarios = [cfg.inputs.scenarios if cfg.inputs else None for cfg in (opening, closing)]
    if scenarios[0] != scenarios[1]:
        different.append("scenarios")
    if different:
        raise ConfigError(
            f"{PURPOSE}: the run files differ in {different}, which no step can switch; "
            "align them, or explain that change separately"
        )


def _side(cfg: RunConfig, root: str | Path | None) -> ProductCase:
    ((base,),) = product_cases(cfg, root=root, purpose=PURPOSE).values()
    return base


def _require_same_scenario_files(opening: ProductCase, closing: ProductCase) -> None:
    """The same relative name can stand for two files, so their recorded digests must agree."""
    digests = []
    for side in (opening, closing):
        assert side.report.scenarios is not None
        found = side.report.scenarios.provenance
        digests.append({k: v for k, v in found.items() if k.split(".")[-1] == "sha256"})
    if digests[0] != digests[1]:
        raise ConfigError(
            f"{PURPOSE}: the two runs read scenario files with different contents, which no "
            "step can switch; align them, or explain that change separately"
        )


def _identity(side: ProductCase) -> dict[str, tuple[str | None, str]]:
    """Format and content digest of every input the product read, by logical name."""
    inputs = side.report.inputs
    return {
        name: (inputs.location(name).format, digest)
        for name, digest in sorted(inputs.fingerprints.items())
    }


# Steps -----------------------------------------------------------------------------------


def _changed_inputs(opening: ProductCase, closing: ProductCase) -> dict[str, str]:
    """The inputs whose content differs, with their category, in the default order: changed
    parameters, then changed curves. Policy data is not among them."""
    before, after = _identity(opening), _identity(closing)
    if set(before) != set(after):
        raise ConfigError(
            f"{PURPOSE}: only one side reads {sorted(set(before) ^ set(after))}; give both run "
            "files the same inputs"
        )
    assumptions = opening.report.assumptions
    curves = {
        binding.logical_name
        for name, binding in opening.factory.assumption_spec().tables.items()
        if isinstance(assumptions.get(name), InterestCurveAssumption)
    }
    found = {
        name: "economic" if name in curves else "parameter"
        for name in before
        if before[name] != after[name] and name != opening.factory.policy_table
    }
    return dict(sorted(found.items(), key=lambda item: (item[1] == "economic", item[0])))


def _steps(
    changed: Mapping[str, str], wanted: Sequence[MovementStep] | None, known: Sequence[str]
) -> tuple[MovementStep, ...]:
    """The caller's steps, or one per changed input; a changed input in no step is not
    dropped but becomes a last step of its own."""
    if wanted is None:
        return tuple(
            MovementStep(f"{name} to the closing basis", category, (name,))
            for name, category in changed.items()
        )
    taken = [name for step in wanted for name in step.inputs]
    repeated = sorted({name for name in taken if taken.count(name) > 1})
    if repeated:
        raise ConfigError(f"{PURPOSE}: {repeated} are in more than one step")
    unknown = sorted(set(taken) - set(known))
    if unknown:
        raise ConfigError(f"{PURPOSE}: no input {unknown}; the runs read {sorted(known)}")
    rest = tuple(name for name in changed if name not in taken)
    return (*wanted, *([MovementStep("Unallocated inputs", "unallocated", rest)] if rest else []))


# Figures ---------------------------------------------------------------------------------


def _labels(measures: Sequence[Measure]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(label for item in measures for label in item.labels))


@dataclass(frozen=True)
class _Figure:
    value: float
    zero_denominator: bool

    @property
    def amount(self) -> float | None:
        return None if self.zero_denominator else self.value


def _figures(measures: Sequence[Measure], row: Iterable[float]) -> dict[str, _Figure]:
    """Headlines from the book totals of the measures' kernel columns."""
    totals = dict(zip(_labels(measures), map(float, row), strict=True))
    return {
        item.name: _Figure(
            item.headline(
                [item.sign * totals[item.labels[0]], *(totals[label] for label in item.labels[1:])]
            ),
            item.kind != SUM and totals[item.labels[1]] == 0,
        )
        for item in measures
    }


def _headlines(side: ProductCase, measures: Sequence[Measure], step: int) -> dict[str, _Figure]:
    """The book figures at one step, with no policy value kept."""
    labels = _labels(measures)
    total = np.zeros((1, len(labels), side.months))
    for start, stop in side.ranges():
        side.project(start, stop, OutputRequest(aggregate=labels), aggregate=total)
    return _figures(measures, total[0, :, step])


def _reported(
    folder: str | Path | None, code: str, step: int, measures: Sequence[Measure]
) -> dict[str, float] | None:
    if folder is None:
        return None
    found = published_figures(Path(folder), code, BASE, step)
    missing = [item.name for item in measures if item.name not in found]
    if missing:
        raise InputError(f"{PURPOSE}: the reported results in {folder} have no {missing}")
    return found


@dataclass(frozen=True)
class _Valued:
    """Every figure the walk needs, by measure."""

    months: int
    opening: Mapping[str, _Figure]
    expected: Mapping[str, _Figure]  # the opening run at the closing date
    actual: Mapping[str, _Figure]  # the closing policies on the opening basis
    steps: tuple[MovementStep, ...]
    after: tuple[Mapping[str, _Figure], ...]  # after each step, in order
    alone: tuple[Mapping[str, _Figure] | None, ...]  # each step on its own, when asked
    closing: Mapping[str, _Figure]
    opening_reported: Mapping[str, float] | None
    closing_reported: Mapping[str, float] | None
    policies: Path


def _change(before: float | None, after: float | None) -> float | None:
    return None if before is None or after is None else after - before


def _walk(measure: Measure, valued: _Valued) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The lines of one measure, and its residual with the rounding that bounds it."""
    name = measure.name
    opening, closing = valued.opening[name].amount, valued.closing[name].amount
    expected, actual = valued.expected[name].amount, valued.actual[name].amount
    lines: list[dict[str, Any]] = []

    def line(
        step: str, category: str, effect: float | None, after: float | None, **more: Any
    ) -> None:
        row = {"Order": len(lines), "Step": step, "Category": category, "Effect": effect}
        lines.append({**row, "Value_After": after, **more})

    first, last = opening, closing
    if valued.opening_reported is None:
        line("Opening value", "opening", None, first)
    else:
        first = valued.opening_reported[name]
        line("Opening value as reported", "opening", None, first)
        line("Opening not reproduced", "not reproduced", _change(first, opening), opening)
    line(
        f"Expected movement over {valued.months} months",
        "time",
        _change(opening, expected),
        expected,
    )
    size, policies = 0.0, 1
    if measure.kind == SUM:
        assert expected is not None
        running = expected
        for text, policy_effect, count in policy_lines(valued.policies, name):
            running += policy_effect
            line(
                text,
                "policies",
                policy_effect,
                running,
                Policies=count,
                Note=RESTART_NOTE if text == RESTARTED else None,
            )
        size, policies = magnitude(valued.policies, name)
    else:
        note = "a book ratio does not split by policy"
        line("Policies: all changes", "policies", _change(expected, actual), actual, Note=note)
    previous = actual
    for step, figures, single in zip(valued.steps, valued.after, valued.alone, strict=True):
        amount = figures[name].amount
        effect = _change(previous, amount)
        alone = None if single is None else _change(actual, single[name].amount)
        line(
            step.name,
            step.category,
            effect,
            amount,
            Alone=alone,
            Interaction=_change(alone, effect),
            Inputs=", ".join(step.inputs),
            Note=ZERO_DENOMINATOR if single is not None and alone is None else None,
        )
        previous = amount
    if valued.closing_reported is not None:
        last = valued.closing_reported[name]
        line("Closing not reproduced", "not reproduced", _change(closing, last), last)
    unavailable = closing is None or any(row["Value_After"] is None for row in lines)
    reason = ZERO_DENOMINATOR if unavailable else None
    residual, bound = None, None
    if not unavailable:
        assert first is not None and last is not None
        effects = [row["Effect"] for row in lines if row["Effect"] is not None]
        residual = math.fsum((last, -first, *(-effect for effect in effects)))
    line("Residual", "residual", residual, last, Note=reason)
    reported = "" if valued.closing_reported is None else " as reported"
    line(f"Closing value{reported}", "closing", None, last)
    if not unavailable:
        # One rounding per policy in each sum and difference, and a few per line of the walk.
        size += math.fsum(abs(row["Value_After"]) for row in lines)
        bound = float((3 * policies + 2 * len(lines)) * np.finfo(np.float64).eps * size)
    change = _change(first, last)
    return lines, {
        "Measure": name,
        "Opening": first,
        "Closing": last,
        "Change": change,
        "Residual": residual,
        "Residual_Over_Change": abs(residual / change) if residual is not None and change else None,
        "Rounding_Bound": bound,
        "Within_Rounding": abs(residual) <= bound
        if residual is not None and bound is not None
        else None,
        "Reason": reason,
    }


# The explanation -------------------------------------------------------------------------


def explain_movement(
    opening: str | Path | RunConfig,
    closing: str | Path | RunConfig,
    *,
    product: str | None = None,
    measures: Sequence[str] | None = None,
    steps: Sequence[MovementStep] | None = None,
    interactions: bool = False,
    opening_published: str | Path | None = None,
    closing_published: str | Path | None = None,
    group_by: str | None = None,
    minimum_group: int = 1,
    output: str | Path | None = None,
    root: str | Path | None = None,
) -> MovementExplanation:
    """Walk from the opening run's headline figures to the closing run's.

    `measures` are aggregate output columns (default: the product's case impact measures).
    `steps` gives the order in which changed inputs are switched (default: each changed
    parameter table, then each changed curve); changed inputs in no step become a last
    `Unallocated inputs` step. `opening_published` and `closing_published` are folders of the
    runs reported at the time. `group_by` names a column of both policy files; groups of fewer
    than `minimum_group` policies are pooled. Writes `movement.csv`,
    `movement_policies.parquet`, `movement_groups.csv` (with `group_by`) and `movement.json` to
    `output` (default: `movement` under the closing run's output folder).
    """
    if minimum_group < 1:
        raise ConfigError("minimum_group must be at least 1")
    opening_run = opening if isinstance(opening, RunConfig) else load_run_config(opening)
    closing_run = closing if isinstance(closing, RunConfig) else load_run_config(closing)
    before, after = _base_run(opening_run, product), _base_run(closing_run, product)
    if before.products_to_run != after.products_to_run:
        raise ConfigError(f"{PURPOSE}: the run files value different products")
    _require_same_settings(before, after)
    months = _months_between(before, after)
    start = _side(before, root)
    step = start.factory.case_impact_step
    if step + months >= start.months:
        raise ConfigError(
            f"{PURPOSE}: the opening run projects {start.months} months, too few to reach the "
            f"closing date {months} months later"
        )
    end = _side(after, root)
    _require_same_scenario_files(start, end)
    require_same_currency(start, end)
    chosen = product_measures(start, measures)
    walk_steps = _steps(_changed_inputs(start, end), steps, tuple(_identity(start)))
    old, new = (dict(side.report.inputs.locations) for side in (start, end))
    table = start.factory.policy_table

    def closing_book(names: Sequence[str]) -> ProductCase:
        """The closing policies at the closing date; `names` from the closing basis."""
        locations = {**old, table: new[table], **{name: new[name] for name in names}}
        return _side(_with_inputs(after, locations), root)

    folder = output_folder(end.report, output, "movement", root)
    names = ["movement.csv", "movement_policies.parquet", "movement.json"]
    group_name = "movement_groups.csv"
    inputs = named_input_paths(opening_run, root) | named_input_paths(closing_run, root)
    inputs.update(run_input_paths(start.report, root) | run_input_paths(end.report, root))
    for published in (opening_published, closing_published):
        if published is not None:
            inputs.add(published_path(Path(published), start.code, BASE))
    protect_inputs((folder / name for name in (*names, group_name)), inputs)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=folder, prefix=".movement-") as scratch:
            work = Path(scratch)
            figures: dict[str, dict[str, _Figure]] = {}
            undefined: dict[str, dict[str, int]] = {}
            lives = expected_lives(start, chosen)
            # The expected lives go with both sides, so that one kernel request serves them.
            written = (*chosen, *{item.name: item for item in lives.values()}.values())
            for name, where, side, at in (
                ("opening", "the opening run", start, step),
                ("expected", "the opening run at the closing date", start, step + months),
                ("actual", "the closing policies on the opening basis", closing_book(()), step),
                ("closing", "the closing run", end, step),
            ):
                path = work / f"{name}.parquet"
                (row,) = write_contributions((side,), written, at, path)
                figures[name] = _figures(written, row)
                undefined[where] = undefined_policies(path, chosen)
            sums = [item.name for item in chosen if item.kind == SUM]
            policies = work / "movement_policies.parquet"
            data_changes = write_policy_effects(
                work / "expected.parquet",
                work / "actual.parquet",
                start,
                end,
                lives,
                months,
                group_by,
                policies,
            )
            sequence, alone = [], []
            taken: tuple[str, ...] = ()
            for item in walk_steps:
                taken += item.inputs
                sequence.append(_headlines(closing_book(taken), chosen, step))
                single = closing_book(item.inputs) if interactions else None
                alone.append(None if single is None else _headlines(single, chosen, step))
            valued = _Valued(
                months=months,
                opening=figures["opening"],
                expected=figures["expected"],
                actual=figures["actual"],
                steps=walk_steps,
                after=tuple(sequence),
                alone=tuple(alone),
                closing={item.name: figures["closing"][item.name] for item in chosen},
                opening_reported=_reported(opening_published, start.code, step, chosen),
                closing_reported=_reported(closing_published, start.code, step, chosen),
                policies=policies,
            )
            reached = sequence[-1] if sequence else valued.actual
            broken = [
                k
                for k, figure in valued.closing.items()
                if figure.zero_denominator != reached[k].zero_denominator
                or not same_bits(figure.value, reached[k].value)
            ]
            if broken:
                raise OutputError(f"{PURPOSE}: the last step misses the closing run: {broken}")
            notes = NOTES + tuple(
                f"{name} is undefined for {count:,} policies in {where}: totals count them as zero"
                for where, counts in undefined.items()
                for name, count in counts.items()
            )
            rows: list[dict[str, Any]] = []
            found = []
            for measure in chosen:
                lines, residual = _walk(measure, valued)
                rows += [{"Product": start.code, "Measure": measure.name, **row} for row in lines]
                found.append(residual)
            walk = pl.DataFrame(rows, schema=WALK, orient="row")
            residuals = pl.DataFrame(
                found, infer_schema_length=None, schema_overrides={"Within_Rounding": pl.Boolean}
            )
            groups = group_effects(policies, sums, minimum_group) if group_by else None
            record = {
                "schema": "avk.movement/1",
                "product": start.code,
                "kernel_identity": start.kernel.identity,
                "step": step,
                "months": months,
                "opening": _described(start),
                "closing": _described(end),
                "order": [
                    {"name": item.name, "category": item.category, "inputs": list(item.inputs)}
                    for item in walk_steps
                ],
                "continuing_policies_with_changed_data": data_changes,
                "group_by": group_by,
                "minimum_group": minimum_group,
                "residuals": found,
                "notes": list(notes),
            }
            walk.write_csv(work / "movement.csv")
            (work / "movement.json").write_text(
                json.dumps(record, indent=2) + "\n", encoding="utf-8"
            )
            if groups is None:  # one of an earlier walk would not belong to these files
                (folder / group_name).unlink(missing_ok=True)
            else:
                groups.write_csv(work / group_name)
                names.append(group_name)
            for name in names:  # finished files only, each moved into place whole
                (work / name).replace(folder / name)
    except OSError as exc:
        raise OutputError(f"Cannot write the movement to {folder}: {exc}") from exc
    return MovementExplanation(
        start.code,
        months,
        walk,
        residuals,
        groups,
        data_changes,
        tuple(folder / name for name in names),
        notes,
    )


def _with_inputs(cfg: RunConfig, locations: Mapping[str, Location]) -> RunConfig:
    """`cfg` reading exactly these resolved input locations."""
    assert cfg.inputs is not None
    spec = cfg.inputs.model_copy(update={"tables": None, "replace": dict(locations)})
    return _changed(cfg, inputs=spec)


def _described(side: ProductCase) -> dict[str, Any]:
    """One side for the record: date, size and input digests, without any local path."""
    return {
        "valuation_date": str(side.config.valuation_date),
        "policies": side.policies,
        "inputs": {
            name: {"format": form, "sha256": digest}
            for name, (form, digest) in _identity(side).items()
        },
    }
