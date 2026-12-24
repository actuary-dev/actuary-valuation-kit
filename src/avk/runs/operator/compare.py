"""Base/shock comparison of published job results, and the trace of one displayed amount.

A comparison reads the aggregate files of two scenarios (a base and a case of one job, or
the base of two jobs) at one projection step and compares every measure product by product.
Each row says what the measure is (from the output dictionary) and why its relative change
may be undefined: a zero baseline, a missing measure, a sign change or an undefined value.
Each row also names the metric its relative change uses (`operator/changes.py`).
A book ratio is never compared as a sum: where its numerator is exported, the numerator, the
implied denominator and the split of the change between them are shown.

The two sides are checked before they are read: each job must have succeeded and its
published results must be unchanged. Inputs changed since a job read them make the
comparison stale (a warning, not an error): the results are what the job computed, but no
longer what its inputs would give.
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import polars as pl

from avk.outputs.labels import MONEY
from avk.outputs.names import column_name, with_column_names
from avk.products.registry import ProductRegistry
from avk.runs.jobs import service
from avk.runs.jobs.manifest import check_inputs, check_results, read_record
from avk.runs.jobs.records import Manifest, ResultEntry, Sources
from avk.runs.jobs.store import Job, read, store_folder
from avk.runs.operator.assumptions import data_tables, read_digest
from avk.runs.operator.changes import (
    CHANGE_OVER_ABSOLUTE_BASE,
    relative_change,
    require_metric,
)
from avk.runs.operator.dictionary import as_mapping, formula, output_dictionary
from avk.runs.operator.kinds import ATTRIBUTE, BOOK_RATIO, PER_POLICY, summable
from avk.runs.pairing import currency_of, pair_currency
from avk.runtime.errors import AvkError

Visibility = Literal["aggregate", "policy"]
STEP_KEY = "Projection_Step"
SCENARIO_KEY = "Scenario"
POLICY_KEY = "Policy_Number"
MONTH_KEY = "Policy_Month"

ROW_SCHEMA = {
    "Product": pl.String,
    "Measure": pl.String,
    "Path": pl.String,
    "Kind": pl.String,
    "Units": pl.String,
    "Step": pl.Int64,
    "Base": pl.Float64,
    "Shock": pl.Float64,
    "Change": pl.Float64,
    "Relative_Change": pl.Float64,
    "Status": pl.String,
    "Base_Numerator": pl.Float64,
    "Shock_Numerator": pl.Float64,
    "Base_Denominator": pl.Float64,
    "Shock_Denominator": pl.Float64,
    "Numerator_Effect": pl.Float64,
    "Denominator_Effect": pl.Float64,
    "Source": pl.String,
    "Basis": pl.String,
    "Owner": pl.String,
    "Change_Metric": pl.String,
}


class ComparisonError(AvkError):
    """Two results cannot be compared: a job is incomplete, a scenario or step is missing,
    or a published result changed after publication."""


@dataclass(frozen=True)
class Side:
    """Where one side of a comparison comes from."""

    job_id: str
    scenario: str
    run_type: str | None
    valuation_date: str | None
    engine_version: str
    kernel_identities: Mapping[str, str]
    inputs_digest: str  # the assumption tables the job read (manifest inputs, no policy data)
    assumption_set: str | None = None  # the declared set recorded at submission, if any
    governance: str | None = None  # "governed" or "research" when submitted that way
    engine_source: str | None = None  # None in jobs of older engines

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "scenario": self.scenario,
            "run_type": self.run_type,
            "valuation_date": self.valuation_date,
            "engine_version": self.engine_version,
            "kernel_identities": dict(self.kernel_identities),
            "inputs_digest": self.inputs_digest,
            "assumption_set": self.assumption_set,
            "governance": self.governance,
        }


@dataclass(frozen=True)
class Comparison:
    base: Side
    shock: Side
    step: int
    rows: pl.DataFrame
    warnings: tuple[str, ...] = ()
    stale: bool = False
    change_metric: str = CHANGE_OVER_ABSOLUTE_BASE  # what every `Relative_Change` divides by
    # Product to the recorded currency of its amounts; both are named when the sides differ.
    currencies: Mapping[str, str | None] = field(default_factory=dict)

    def row(self, product: str, measure: str, path: str | None = None) -> dict[str, Any]:
        found = self.rows.filter(
            (pl.col("Product") == product)
            & (pl.col("Measure") == measure)
            & (pl.col("Path").is_null() if path is None else pl.col("Path") == path)
        )
        if found.height != 1:
            raise ComparisonError(f"No comparison row for {product} {measure}")
        return found.row(0, named=True)


# Pure comparison --------------------------------------------------------------------------


def _number(value: Any) -> float | None:
    if value is None:
        return None
    number = float(value)
    return number


def _status(base: float | None, shock: float | None) -> list[str]:
    flags: list[str] = []
    if base is None:
        flags.append("missing in base")
    if shock is None:
        flags.append("missing in shock")
    if flags:
        return flags
    assert base is not None and shock is not None
    if math.isnan(base) or math.isnan(shock):
        return ["undefined value"]
    if base == 0.0 and shock == 0.0:
        return ["both zero"]
    if base == 0.0:
        return ["zero baseline"]
    if (base < 0.0 < shock) or (shock < 0.0 < base):
        flags.append("sign change")
    return flags


def _change(
    base: float | None, shock: float | None, metric: str
) -> tuple[float | None, float | None]:
    if base is None or shock is None or math.isnan(base) or math.isnan(shock):
        return None, None
    return shock - base, relative_change(base, shock, metric)


def _checked_metric(metric: str) -> str:
    try:
        return require_metric(metric).id
    except ValueError as error:
        raise ComparisonError(str(error)) from error


def _step_row(frame: pl.DataFrame, step: int) -> pl.DataFrame:
    if STEP_KEY not in frame.columns:
        raise ComparisonError(f"An aggregate file without {STEP_KEY} cannot be compared")
    return frame.filter(pl.col(STEP_KEY) == step)


def compare_frames(
    base: Mapping[str, pl.DataFrame],
    shock: Mapping[str, pl.DataFrame],
    *,
    step: int = 1,
    dictionary: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
    measures: Iterable[str] | None = None,
    change_metric: str = CHANGE_OVER_ABSOLUTE_BASE,
) -> tuple[pl.DataFrame, tuple[str, ...]]:
    """Compare aggregate files product by product at one step.

    `base` and `shock` map a product code to its aggregate frame. Returns one row per
    product, measure (and scenario path, for a multi-path run) with the warnings found.
    `change_metric` is what `Relative_Change` divides by; every row names it.
    """
    change_metric = _checked_metric(change_metric)
    if step < 0:
        raise ComparisonError("A projection step is never negative")
    dictionary = dictionary or {}
    wanted = None if measures is None else list(dict.fromkeys(map(column_name, measures)))
    warnings: list[str] = []
    if step == 0:
        warnings.append(
            "step 0 is the internal valuation instant; step 1 is the valuation-date row"
        )
    rows: list[dict[str, Any]] = []
    for product in sorted(set(base) | set(shock)):
        left = base.get(product)
        right = shock.get(product)
        if left is None or right is None:
            side = "base" if left is None else "shock"
            warnings.append(f"{product} is only in the {'shock' if left is None else 'base'}")
            present = right if left is None else left
            assert present is not None
            names = [c for c in present.columns if c not in (STEP_KEY, SCENARIO_KEY)]
            for name in wanted if wanted is not None else names:
                info = dictionary.get((product, name), {})
                rows.append(
                    {
                        "Product": product,
                        "Measure": name,
                        "Kind": info.get("Kind"),
                        "Units": info.get("Units"),
                        "Step": step,
                        "Status": f"missing in {side}",
                        "Source": info.get("Source"),
                        "Basis": info.get("Basis"),
                        "Owner": info.get("Owner"),
                        "Change_Metric": change_metric,
                    }
                )
            continue
        left_rows, right_rows = _step_row(left, step), _step_row(right, step)
        if left_rows.height == 0 or right_rows.height == 0:
            horizon = min(int(str(left[STEP_KEY].max())), int(str(right[STEP_KEY].max())))
            raise ComparisonError(f"{product}: step {step} is beyond the horizon (0 to {horizon})")
        multi = SCENARIO_KEY in left.columns or SCENARIO_KEY in right.columns
        if multi and not (SCENARIO_KEY in left.columns and SCENARIO_KEY in right.columns):
            raise ComparisonError(f"{product}: one side has scenario paths and the other not")
        paths: list[str | None] = (
            sorted(
                set(left_rows[SCENARIO_KEY].cast(pl.String))
                | set(right_rows[SCENARIO_KEY].cast(pl.String))
            )
            if multi
            else [None]
        )
        columns = [
            c
            for c in dict.fromkeys((*left.columns, *right.columns))
            if c not in (STEP_KEY, SCENARIO_KEY)
        ]
        selected = columns if wanted is None else wanted
        for path in paths:
            if path is None:
                one_left, one_right = left_rows.row(0, named=True), right_rows.row(0, named=True)
            else:
                lf = left_rows.filter(pl.col(SCENARIO_KEY).cast(pl.String) == path)
                rf = right_rows.filter(pl.col(SCENARIO_KEY).cast(pl.String) == path)
                one_left = lf.row(0, named=True) if lf.height else {}
                one_right = rf.row(0, named=True) if rf.height else {}
            for name in selected:
                info = dictionary.get((product, name), {})
                b = _number(one_left.get(name)) if name in one_left else None
                s = _number(one_right.get(name)) if name in one_right else None
                change, relative = _change(b, s, change_metric)
                flags = _status(b, s)
                row: dict[str, Any] = {
                    "Product": product,
                    "Measure": name,
                    "Path": path,
                    "Kind": info.get("Kind"),
                    "Units": info.get("Units"),
                    "Step": step,
                    "Base": b,
                    "Shock": s,
                    "Change": change,
                    "Relative_Change": relative,
                    "Source": info.get("Source"),
                    "Basis": info.get("Basis"),
                    "Owner": info.get("Owner"),
                    "Change_Metric": change_metric,
                }
                if info.get("Kind") == ATTRIBUTE:
                    flags.append("policy attribute: not additive")
                if info.get("Kind") in (BOOK_RATIO, PER_POLICY):
                    flags.append("ratio: not additive")
                    exported = info.get("Numerator_Output")
                    sign = float(info.get("Ratio_Sign") or 1.0)
                    if exported and exported in one_left and exported in one_right:
                        parts = _ratio_parts(
                            b, s, _number(one_left[exported]), _number(one_right[exported]), sign
                        )
                        row.update(parts)
                        if parts["Base_Denominator"] is None or parts["Shock_Denominator"] is None:
                            flags.append("denominator not implied (zero or undefined ratio)")
                    else:
                        flags.append("numerator and denominator not in the outputs")
                row["Status"] = "; ".join(flags) if flags else "ok"
                rows.append(row)
    frame = (
        pl.DataFrame(rows, schema=ROW_SCHEMA, orient="row")
        if rows
        else pl.DataFrame(schema=ROW_SCHEMA)
    )
    return frame, tuple(warnings)


def _ratio_parts(
    base: float | None,
    shock: float | None,
    base_numerator: float | None,
    shock_numerator: float | None,
    sign: float,
) -> dict[str, float | None]:
    """A book ratio R = sign x N / D: the exported numerators, the implied denominators and
    the change split into a numerator effect sign x (N1 - N0) / D1 and a denominator effect
    sign x N0 x (1 / D1 - 1 / D0); the two effects add to the change."""

    def implied(ratio: float | None, numerator: float | None) -> float | None:
        if ratio is None or numerator is None or ratio == 0.0 or math.isnan(ratio):
            return None
        if math.isnan(numerator):
            return None
        return sign * numerator / ratio

    d0, d1 = implied(base, base_numerator), implied(shock, shock_numerator)
    parts: dict[str, float | None] = {
        "Base_Numerator": base_numerator,
        "Shock_Numerator": shock_numerator,
        "Base_Denominator": d0,
        "Shock_Denominator": d1,
        "Numerator_Effect": None,
        "Denominator_Effect": None,
    }
    if d0 and d1 and base_numerator is not None and shock_numerator is not None:
        parts["Numerator_Effect"] = sign * (shock_numerator - base_numerator) / d1
        parts["Denominator_Effect"] = sign * base_numerator * (1.0 / d1 - 1.0 / d0)
    return parts


# Job-backed comparison --------------------------------------------------------------------


@dataclass(frozen=True)
class Published:
    """A succeeded job's published results, checked."""

    job_id: str
    folder: Path
    manifest: Manifest
    warnings: tuple[str, ...]
    stale: bool

    def entries(self, scenario: str, suffix: str) -> dict[str, ResultEntry]:
        found = {}
        for entry in self.manifest.results:
            if entry.scenario == scenario and entry.product and entry.name.endswith(suffix):
                if entry.name == f"{entry.product}_{scenario}{suffix}":
                    found[entry.product] = entry
        return found

    def path(self, entry: ResultEntry) -> Path:
        return self.folder / entry.parquet.file

    def side(self, scenario: str) -> Side:
        governance = getattr(self.manifest, "governance", None)
        return Side(
            job_id=self.job_id,
            scenario=scenario,
            run_type=self.manifest.run.run_type,
            valuation_date=self.manifest.run.valuation_date,
            engine_version=self.manifest.engine.version,
            kernel_identities={
                code: product.kernel_identity for code, product in self.manifest.products.items()
            },
            inputs_digest=read_digest(
                {name: entry.model_dump() for name, entry in self.manifest.inputs.items()},
                data_tables(self.manifest.run.products),
            ),
            assumption_set=governance.assumption_set if governance is not None else None,
            governance=governance.mode if governance is not None else None,
            engine_source=self.manifest.engine.source_sha256,
        )


def published(job_id: str, store: str | Path | None) -> Published:
    """The job's published results after checking that it succeeded, that its results are
    unchanged and whether the inputs it read have changed since (stale)."""
    folder = store_folder(store)
    job = Job(folder, job_id)
    job.file()
    current = service.status(job_id, store=folder)
    if current.state != "succeeded":
        detail = f": {current.error}" if current.error else ""
        hint = (
            "; wait for it or resume it"
            if current.state in ("queued", "running", "interrupted")
            else ""
        )
        raise ComparisonError(
            f"Job {job_id} is {current.state}{detail}; only a succeeded job can be compared{hint}"
        )
    result = service.result(job_id, store=folder)
    problems = check_results(result.folder, result.manifest)
    if problems:
        raise ComparisonError(f"Job {job_id}: " + "; ".join(problems))
    warnings: list[str] = []
    attempt = job.attempt(result.manifest.attempt_id or "")
    sources = read(attempt.sources_path, Sources)
    if sources is None:
        warnings.append(f"job {job_id}: the record of the inputs it read is missing")
    else:
        warnings += [f"stale: {p}" for p in check_inputs(sources.inputs, job_id)]
    stale = any(w.startswith("stale:") for w in warnings)
    return Published(job_id, result.folder, result.manifest, tuple(warnings), stale)


def _scenario(found: Published, wanted: str | None, *, other_than: str | None) -> str:
    scenarios = list(found.manifest.run.scenarios) or ["Base"]
    if wanted is None:
        choices = [s for s in scenarios if s != other_than]
        if len(choices) != 1:
            raise ComparisonError(
                f"Job {found.job_id} has scenarios {scenarios}: name the one to compare"
            )
        return choices[0]
    if wanted not in scenarios:
        raise ComparisonError(f"Job {found.job_id} has no scenario {wanted!r}; it has {scenarios}")
    return wanted


def _frames(
    found: Published, scenario: str, products: Sequence[str] | None
) -> dict[str, pl.DataFrame]:
    entries = found.entries(scenario, "_aggregate_output")
    if products is not None:
        entries = {code: entry for code, entry in entries.items() if code in products}
    return {
        code: with_column_names(pl.read_parquet(found.path(entry)))
        for code, entry in entries.items()
    }


def _differences(left: Side, right: Side) -> list[str]:
    """What two jobs did not have in common."""
    found = [
        f"{code}: the two jobs ran different formulas (kernel identity)"
        for code in sorted(set(left.kernel_identities) & set(right.kernel_identities))
        if left.kernel_identities[code] != right.kernel_identities[code]
    ]
    sources = {left.engine_source, right.engine_source}
    if left.engine_version != right.engine_version:
        found.append("the two jobs ran different engine versions")
    elif len(sources) > 1 and None not in sources:
        found.append("the two jobs ran the same engine version from different source")
    if left.valuation_date != right.valuation_date:
        found.append(f"valuation dates differ: {left.valuation_date} and {right.valuation_date}")
    return found


def _currency(found: Published, scenario: str, product: str) -> str | None:
    return currency_of(read_record(found.folder), product, scenario)


def _same_money(
    rows: pl.DataFrame, base: Mapping[str, str | None], shock: Mapping[str, str | None]
) -> tuple[pl.DataFrame, list[str]]:
    """The rows without the change of amounts that the two sides give in different currencies."""
    mixed = [code for code in base if base[code] and shock[code] and base[code] != shock[code]]
    if not mixed:
        return rows, []
    money = (
        pl.col("Product").is_in(mixed)
        & pl.col("Units").str.starts_with(MONEY).fill_null(False)
        & pl.col("Change").is_not_null()
    )
    gone = ("Change", "Relative_Change", "Numerator_Effect", "Denominator_Effect")
    return rows.with_columns(
        *(pl.when(money).then(None).otherwise(pl.col(name)).alias(name) for name in gone),
        pl.when(money).then(pl.lit("different currency")).otherwise("Status").alias("Status"),
    ), [
        f"{code}: the base is in {base[code]} and the shock in {shock[code]}, so no amount is "
        "subtracted"
        for code in mixed
    ]


def compare_jobs(
    base_job: str,
    shock_job: str | None = None,
    *,
    store: str | Path | None = None,
    base_scenario: str = "Base",
    shock_scenario: str | None = None,
    step: int = 1,
    measures: Iterable[str] | None = None,
    products: Sequence[str] | None = None,
    change_metric: str = CHANGE_OVER_ABSOLUTE_BASE,
) -> Comparison:
    """Compare a base scenario with a shock: a case of the same job (`shock_job` omitted) or
    a scenario of another job (its base by default)."""
    change_metric = _checked_metric(change_metric)
    base = published(base_job, store)
    shock = base if shock_job is None or shock_job == base_job else published(shock_job, store)
    base_name = _scenario(base, base_scenario, other_than=None)
    if shock is base:
        shock_name = _scenario(base, shock_scenario, other_than=base_name)
    else:
        shock_name = _scenario(shock, shock_scenario or "Base", other_than=None)
    if shock is base and shock_name == base_name:
        raise ComparisonError("The base and the shock are the same scenario of the same job")
    codes = sorted({*base.manifest.run.products, *shock.manifest.run.products})
    dictionary = as_mapping(output_dictionary(codes, registry=ProductRegistry.default()))
    rows, found = compare_frames(
        _frames(base, base_name, products),
        _frames(shock, shock_name, products),
        step=step,
        dictionary=dictionary,
        measures=measures,
        change_metric=change_metric,
    )
    before = {code: _currency(base, base_name, code) for code in codes}
    after = {code: _currency(shock, shock_name, code) for code in codes}
    rows, mixed = _same_money(rows, before, after)
    currencies = {
        code: pair_currency(before[code], after[code], ("base", "shock")) for code in codes
    }
    warnings = list(dict.fromkeys((*base.warnings, *shock.warnings, *found, *mixed)))
    left, right = base.side(base_name), shock.side(shock_name)
    if shock is not base:
        warnings += _differences(left, right)
    stale = base.stale or shock.stale
    return Comparison(left, right, step, rows, tuple(warnings), stale, change_metric, currencies)


# Trace and drilldown ----------------------------------------------------------------------


@dataclass(frozen=True)
class Trace:
    """How one displayed amount was produced, and the policies that make it up."""

    side: Side
    product: str
    measure: str
    step: int
    value: float | None
    dictionary: Mapping[str, Any]
    expression: str | None
    description: str | None
    dependencies: tuple[str, ...]
    tables: Mapping[str, str]  # tables the formula looks up (directly or not): name to SHA-256
    visibility: Visibility
    policies: pl.DataFrame | None  # policy/month contributions (policy visibility only)
    policy_count: int | None
    reproduced: float | None  # the sum of policy values, for an additive measure
    notes: tuple[str, ...] = field(default=())
    currency: str | None = None  # of the product's amounts in this scenario, as recorded
    policies_missing: int | None = None  # policies without a value; they count as 0 in the sum

    def as_dict(self) -> dict[str, Any]:
        return {
            "side": self.side.as_dict(),
            "product": self.product,
            "measure": self.measure,
            "step": self.step,
            "value": self.value,
            "dictionary": {k: v for k, v in self.dictionary.items() if k != "Formula"},
            "expression": self.expression,
            "description": self.description,
            "dependencies": list(self.dependencies),
            "tables": dict(self.tables),
            "visibility": self.visibility,
            "currency": self.currency,
            "policy_count": self.policy_count,
            "policies_missing": self.policies_missing,
            "reproduced": self.reproduced,
            "notes": list(self.notes),
        }


def drilldown(
    found: Published,
    product: str,
    measure: str,
    step: int,
    scenario: str,
    *,
    policy: str | None = None,
    columns: Sequence[str] = (),
) -> pl.DataFrame | None:
    """The policy/month rows behind one aggregate amount: policy number, policy month and the
    measure (and `columns`), from the per-policy-month file. None when the job wrote none."""
    entry = found.entries(scenario, "_output").get(product)
    if entry is None:
        return None
    measure = column_name(measure)
    wanted = list(dict.fromkeys((POLICY_KEY, MONTH_KEY, measure, *map(column_name, columns))))
    names = {column_name(column.name) for column in entry.columns}
    if measure not in names:
        raise ComparisonError(f"{product} policy-month results have no column {measure}")
    frame = with_column_names(pl.scan_parquet(found.path(entry))).filter(pl.col(STEP_KEY) == step)
    if policy is not None:
        frame = frame.filter(pl.col(POLICY_KEY).cast(pl.String) == policy)
    return frame.select([c for c in wanted if c in names]).collect()


def _exported_dependencies(product: str, dependencies: Iterable[str]) -> dict[str, str]:
    """Formula dependencies (`name@basis`) that are also output columns: their output names."""
    frame = output_dictionary([product])
    outputs: dict[str, str] = {}
    for row in frame.filter(pl.col("Table") != "seriatim").iter_rows(named=True):
        label = row["Source"] if row["Basis"] is None else f"{row['Source']}@{row['Basis']}"
        outputs.setdefault(label, row["Output"])
    return {dep: outputs[dep] for dep in dependencies if dep in outputs}


def trace(
    job_id: str,
    *,
    store: str | Path | None = None,
    product: str,
    measure: str,
    step: int = 1,
    scenario: str = "Base",
    policy: str | None = None,
    visibility: Visibility = "policy",
    top: int = 10,
) -> Trace:
    """Trace one amount of a succeeded job: its dictionary entry, its formula, the tables it
    reads (with the digests the job recorded) and, with policy visibility and a
    per-policy-month file, the largest policy contributions and their sum."""
    if visibility not in ("aggregate", "policy"):
        raise ComparisonError(f"Unknown visibility {visibility!r}: aggregate or policy")
    measure = column_name(measure)
    found = published(job_id, store)
    scenario = _scenario(found, scenario, other_than=None)
    frames = _frames(found, scenario, [product])
    if product not in frames:
        raise ComparisonError(f"Job {job_id} has no {product} results for {scenario}")
    aggregate = _step_row(frames[product], step)
    if aggregate.height == 0:
        raise ComparisonError(f"{product}: step {step} is beyond the horizon")
    if measure not in aggregate.columns:
        raise ComparisonError(f"{product} has no output {measure}")
    if SCENARIO_KEY in aggregate.columns:
        raise ComparisonError("Trace a multi-path run through its per-path files")
    value = _number(aggregate[measure][0])
    registry = ProductRegistry.default()
    info = as_mapping(output_dictionary([product], registry=registry)).get((product, measure), {})
    notes = []
    if step == 0:
        notes.append("step 0 is the internal valuation instant; step 1 is the valuation-date row")
    found_formula = (
        formula(registry.for_code(product), str(info["Source"]), info.get("Basis"))  # type: ignore[arg-type]
        if info.get("Source")
        else None
    )
    read_tables = {
        name: entry.sha256
        for name, entry in found.manifest.inputs.items()
        if found_formula is not None and name in found_formula.tables
    }
    policies = None
    count = missing = reproduced = None
    kind = info.get("Kind")
    additive = kind is None or summable(str(kind))
    exported = _exported_dependencies(product, found_formula.dependencies if found_formula else ())
    detail = drilldown(
        found, product, measure, step, scenario, policy=policy, columns=tuple(exported.values())
    )
    if detail is None:
        notes.append(
            "The run wrote no policy results by month. To trace an amount to its policies, "
            "run again with per-policy cash flows on (Output_seriatim_cf_flag 1)."
        )
    else:
        count, missing = detail.height, detail[measure].null_count()
        if additive and policy is None:
            reproduced = math.fsum(float(v) for v in detail[measure].fill_null(0.0))
        if not additive and kind == ATTRIBUTE:
            notes.append("a policy attribute: policy values do not sum to a book amount")
        elif not additive:
            notes.append(
                "a ratio: policy values do not sum to the book amount "
                "(sum the numerator and the denominator)"
            )
        if visibility == "policy":
            policies = (
                detail.with_columns(pl.col(measure).abs().alias("_size"))
                .sort("_size", descending=True, nulls_last=True)
                .drop("_size")
                .head(top if policy is None else detail.height)
            )
        else:
            notes.append("aggregate visibility: policy rows are not shown")
    return Trace(
        side=found.side(scenario),
        product=product,
        measure=measure,
        step=step,
        value=value,
        dictionary=info,
        expression=found_formula.expression if found_formula else None,
        description=found_formula.description if found_formula else None,
        dependencies=found_formula.dependencies if found_formula else (),
        tables=read_tables,
        visibility=visibility,
        policies=policies,
        policy_count=count,
        reproduced=reproduced,
        notes=(*found.warnings, *notes),
        currency=_currency(found, scenario, product),
        policies_missing=missing,
    )
