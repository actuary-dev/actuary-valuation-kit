"""Trace one amount of a finished run: its source, formula, components and policies.

Everything is read from the run's own folder. An amount is explained in two independent ways:
by the formula columns it is made of at the same step, and by the policies it is a sum of. What
either leaves over is reported as unresolved and never spread or hidden.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import polars as pl

from avk.outputs.names import column_name, with_column_names
from avk.products.registry import ProductRegistry
from avk.review.finished import PATH, POLICY, STEP, FinishedRun, Table
from avk.runs.build import build_identity
from avk.runs.operator.compare import ComparisonError
from avk.runs.operator.dictionary import (
    as_mapping,
    formula,
    output_dictionary,
    references,
    signed_terms,
)
from avk.runs.operator.kinds import ATTRIBUTE, summable

MONTH = "Policy_Month"
REPLICA_POLICIES = 5
REPLICA_RUN_TYPES = ("Valuation", "Sensitivities")


@dataclass(frozen=True)
class Component:
    """A column the formula reads. `output` and `amount` are None when it is not written out."""

    name: str
    step: int  # the projection step it is read at
    output: str | None
    amount: float | None
    description: str


@dataclass(frozen=True)
class Term:
    """One term of an amount that is a plain sum of written columns of the same step."""

    sign: int
    output: str
    amount: float | None


@dataclass(frozen=True)
class Evidence:
    """The policies behind the amount, from one per-policy file of the run."""

    file: str
    policies: int
    missing: int  # policies with a blank amount; they are in no sum
    total: float | None  # the sum over policies, for an amount that is one
    unresolved: float | None  # the amount less `total`
    other: float | None  # `total` less the policies in `rows`
    rows: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True)
class RunTrace:
    """Where one displayed amount of a finished run comes from."""

    product: str
    case: str
    path: str | None
    measure: str
    step: int
    amount: float | None
    currency: str | None
    file: str
    dictionary: Mapping[str, Any]
    formula: str | None  # `name@basis` of the formula column
    owner: str | None
    expression: str | None
    description: str | None
    components: tuple[Component, ...]
    terms: tuple[Term, ...]  # empty when the amount is not a plain sum of written columns
    terms_sum: float | None
    terms_gap: float | None  # the amount less `terms_sum`
    tables: tuple[Mapping[str, str], ...]  # name, file and recorded SHA-256
    evidence: Evidence | None
    replica: Mapping[str, Any] | None
    notes: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        """JSON-ready fields, without a local path."""
        return asdict(self)


def trace_run(
    folder: str | Path,
    *,
    product: str,
    measure: str,
    step: int | None = None,
    case: str = "Base",
    path: str | None = None,
    policy: str | None = None,
    visibility: str = "policy",
    top: int = 10,
) -> RunTrace:
    """Trace an amount of the completed run in `folder`. See `avk.api.trace_run`."""
    if visibility not in ("aggregate", "policy"):
        raise ComparisonError(f"Unknown visibility {visibility!r}: aggregate or policy")
    if policy is not None and visibility == "aggregate":
        raise ComparisonError("Policies are not shown at aggregate visibility")
    if top < 1:
        raise ComparisonError("Show at least one policy")
    run = FinishedRun(folder)
    info = run.products.get(product)
    if info is None:
        raise ComparisonError(f"This run has no {product}; it values {', '.join(run.codes)}")
    if case not in run.cases:
        raise ComparisonError(f"This run has no case {case!r}; it has {', '.join(run.cases)}")
    aggregate = _table(run, "aggregate", product, case, STEP)
    if aggregate is None:
        raise ComparisonError(f"{product}, {case}: the run wrote no amounts by projection step")
    measure = column_name(measure)
    if measure not in aggregate.columns or measure in (STEP, PATH):
        raise ComparisonError(f"{product} has no output {measure}")
    step = info.headline_step if step is None else step
    amounts = _Amounts(aggregate, path)
    amount = amounts.at(step)[measure]

    registry = ProductRegistry.default()
    factory = registry.for_code(product)
    run_type = str(run.settings.get("Run_Type") or "Valuation")
    entries = as_mapping(output_dictionary([product], run_type=run_type, registry=registry))
    entry = entries.get((product, measure), {})
    written = {
        _label(row): output
        for (_, output), row in entries.items()
        if output in aggregate.columns and row["Source"]
    }
    source, basis = entry.get("Source"), entry.get("Basis")
    found = formula(factory, str(source), basis) if source else None  # type: ignore[arg-type]
    components: tuple[Component, ...] = ()
    terms: tuple[Term, ...] = ()
    terms_sum = gap = None
    additive = summable(str(entry["Kind"])) if entry.get("Kind") else False
    if found is not None:
        components = tuple(
            Component(
                ref.label,
                step + ref.offset,
                written.get(ref.label),
                amounts.get(step + ref.offset, written.get(ref.label)),
                ref.description,
            )
            for ref in references(factory, found.name, found.basis)
        )
        others = {k: v for k, v in written.items() if v != measure and _sums(entries, product, v)}
        if additive and step > 0:
            signed = signed_terms(factory, found.name, found.basis, others) or ()
            terms = tuple(
                Term(sign, others[label], amounts.get(step, others[label]))
                for sign, label in signed
            )
        values = [t.sign * t.amount for t in terms if t.amount is not None]
        if terms and len(values) == len(terms):
            terms_sum = math.fsum(values)
            gap = None if amount is None else amount - terms_sum

    notes = []
    if amount is None:
        notes.append(
            "The run left this amount blank: it has no value at this step, as a per-policy "
            "amount once no policy is in force."
        )
    if step == 0:
        notes.append("Step 0 is the valuation instant; step 1 is the first projected month.")
    if found is None:
        notes.append("No formula is recorded for this output.")
    else:
        notes.append(
            "Interest curves, product parameters and the tables applied while preparing policies, "
            "such as expense rates, are read too; they are not listed."
        )
        notes += _other_build(run)
    detail, note = _detail(run, info.seriatim_steps, product, case, measure, step)
    notes += [note] if note else []
    read = [aggregate, *([detail] if detail is not None else [])]
    if altered := [table.source.name for table in read if run.altered(table)]:
        notes.append(f"Changed after the run wrote it: {', '.join(altered)}.")
    evidence = None
    if detail is not None:
        if not additive:
            notes.append(_no_sum(entry))
        evidence = _evidence(
            detail,
            step if detail.kind == "policy months" else None,
            amounts.path,
            measure,
            tuple(dict.fromkeys(t.output for t in terms)),
            amount if additive else None,
            additive=additive,
            policy=policy,
            top=top,
            show=visibility == "policy",
        )
        valued = run.valued(product, case)
        if valued is not None and evidence.policies != valued:
            notes.append(
                f"{evidence.file} holds {evidence.policies} policies at this step, but the run "
                f"valued {valued}. The file is not complete, or it changed after the run."
            )
        if visibility == "aggregate":
            notes.append("Policy rows are not shown at this visibility.")
    return RunTrace(
        product=product,
        case=case,
        path=amounts.path,
        measure=measure,
        step=step,
        amount=amount,
        currency=run.currency(product, case),
        file=aggregate.source.name,
        dictionary={k.lower(): v for k, v in entry.items() if k != "Formula"},
        formula=None if found is None else _name(found.name, found.basis),
        owner=None if found is None else found.owner,
        expression=None if found is None else found.expression,
        description=None if found is None else found.description,
        components=components,
        terms=terms,
        terms_sum=terms_sum,
        terms_gap=gap,
        tables=_tables(run, case, found.tables if found is not None else ()),
        evidence=evidence,
        replica=_replica(run, run_type, evidence),
        notes=tuple(notes),
    )


def _name(name: str, basis: object) -> str:
    return name if basis is None else f"{name}@{basis}"


def _label(row: Mapping[str, object]) -> str:
    return _name(str(row["Source"]), row["Basis"])


def _sums(entries: Mapping[tuple[str, str], Mapping[str, object]], code: str, name: str) -> bool:
    return summable(str(entries[(code, name)]["Kind"]))


def _other_build(run: FinishedRun) -> list[str]:
    """A formula comes from the engine installed now, the amounts from the one that ran."""
    ran = (run.record.get("build") or {}).get("build_id") or run.record.get("engine_version")
    now = build_identity()["build_id"]
    if ran in (None, now):
        return []
    return [
        f"The formula is that of the installed engine ({now}). The run used another build "
        f"({ran}), whose formula may differ."
    ]


def _table(run: FinishedRun, kind: str, product: str, case: str, *keys: str) -> Table | None:
    """The table of a kind, after checking that it has the key columns it is read by."""
    found = next((t for t in run.named(kind) if (t.product, t.case) == (product, case)), None)
    missing = [name for name in keys if found is not None and name not in found.columns]
    if found is not None and missing:
        raise ComparisonError(f"{found.source.name} has no column {', '.join(missing)}")
    return found


def _scan(table: Table, columns: Sequence[str]) -> pl.LazyFrame:
    """The table with its keys as text or whole numbers and `columns` as amounts.

    A CSV file is read as text and converted here, so that a large file is not read twice
    and a policy number keeps its leading zeros. An unreadable amount counts as blank."""
    path = table.source
    frame = with_column_names(
        pl.scan_parquet(path, glob=False)
        if path.suffix == ".parquet"
        else pl.scan_csv(path, infer_schema=False, glob=False)
    )
    keys = [
        pl.col(name).cast(pl.String if name in (POLICY, PATH) else pl.Int64)
        for name in (POLICY, MONTH, PATH, STEP)
        if name in table.columns
    ]
    value = [pl.col(name).cast(pl.Float64, strict=False) for name in columns]
    return frame.select(*keys, *(pl.when(v.is_finite()).then(v) for v in value))


class _Amounts:
    """The amounts of one economic path of an aggregate file, by projection step."""

    def __init__(self, table: Table, path: str | None) -> None:
        names = [c for c in table.columns if c not in (STEP, PATH, MONTH, POLICY)]
        frame = _scan(table, names)
        if PATH in table.columns:
            known = frame.select(pl.col(PATH).unique()).collect()[PATH].drop_nulls().sort()
            if path is None and len(known) > 1:
                shown = ", ".join(known.head(5)) + (", ..." if len(known) > 5 else "")
                raise ComparisonError(
                    f"This run has {len(known)} economic paths. Choose one to trace: {shown}"
                )
            path = known[0] if path is None and len(known) else path
            if path not in known:
                raise ComparisonError(f"This run has no economic path {path!r}")
            frame = frame.filter(pl.col(PATH) == path)
        elif path is not None:
            raise ComparisonError("This run has a single economic path; do not name one")
        self.path = path
        self._rows = {row[STEP]: row for row in frame.collect().iter_rows(named=True)}

    def at(self, step: int) -> dict[str, Any]:
        if step not in self._rows:
            last = max(self._rows, default=0)
            raise ComparisonError(f"Step {step} is outside the projection; its last step is {last}")
        return self._rows[step]

    def get(self, step: int, output: str | None) -> float | None:
        return self._rows.get(step, {}).get(output) if output is not None else None


def _detail(
    run: FinishedRun,
    steps: Mapping[str, int],
    product: str,
    case: str,
    measure: str,
    step: int,
) -> tuple[Table | None, str | None]:
    """The per-policy file that holds the measure at this step, or how to get one."""
    months = _table(run, "policy months", product, case, STEP, POLICY)
    if months is not None and measure in months.columns:
        return months, None
    policies = _table(run, "seriatim", product, case, POLICY)
    if policies is not None and measure in policies.columns:
        held = steps.get(measure)
        if held == step:
            return policies, None
        if held is not None:
            return None, (
                f"The per-policy file holds this output at step {held}. Trace step {held} to see "
                "its policies, or run with Output_seriatim_cf_flag 1 for every step."
            )
    return None, "No policy evidence: run with Output_seriatim_cf_flag 1 to see the policies."


def _no_sum(entry: Mapping[str, Any]) -> str:
    if entry.get("Kind") == ATTRIBUTE:
        return "This output describes a policy; its values do not add up to a book amount."
    return (
        "This output is an amount per policy or a ratio. Policy values do not add up to the book "
        "amount, which divides one total by another."
    )


def _evidence(
    table: Table,
    step: int | None,
    path: str | None,
    measure: str,
    columns: tuple[str, ...],
    amount: float | None,
    *,
    additive: bool,
    policy: str | None,
    top: int,
    show: bool,
) -> Evidence:
    wanted = (measure, *(c for c in columns if step is not None and c in table.columns))
    frame = _scan(table, wanted)
    if step is not None:
        frame = frame.filter(pl.col(STEP) == step)
    if PATH in table.columns and path is not None:
        frame = frame.filter(pl.col(PATH) == path)
    values = frame.select(measure).collect()[measure]
    total = math.fsum(values.drop_nulls()) if additive else None
    chosen = frame
    if policy is not None:
        chosen = frame.filter(pl.col(POLICY) == policy)
    size = pl.col(measure).abs()
    keep = [c for c in (POLICY, MONTH) if c in table.columns]
    rows = (
        chosen.sort(size, POLICY, descending=[True, False], nulls_last=True)
        .head(top)
        .select(*keep, *wanted)
        .collect()
    )
    if policy is not None and rows.is_empty():
        raise ComparisonError("The run has no such policy at this step")
    listed = math.fsum(rows[measure].drop_nulls())
    return Evidence(
        file=table.source.name,
        policies=len(values),
        missing=values.null_count(),
        total=total,
        unresolved=None if total is None or amount is None else amount - total,
        other=total - listed if total is not None and show else None,
        rows=tuple(rows.iter_rows(named=True)) if show else (),
    )


def _tables(run: FinishedRun, case: str, names: Sequence[str]) -> tuple[Mapping[str, str], ...]:
    """The tables the formula reads, directly or not, as the run recorded them."""
    scope = run.record.get("scope")
    scope = scope if isinstance(scope, dict) else {}
    own = ((scope.get("case_inputs") or {}).get(case) or {}).get("inputs") or {}
    known = {item.name: item for item in run.inputs}
    found = []
    for name in names:
        if name in own:
            # The record names a case's own table by its content only.
            content = own[name]
            sha = str(content.get("sha256", ""))
            found.append({"name": name, "file": f"the table of case {case}", "sha256": sha})
        elif name in known:
            item = known[name]
            found.append({"name": name, "file": item.path.name, "sha256": item.sha256})
    return tuple(found)


def _replica(
    run: FinishedRun, run_type: str, evidence: Evidence | None
) -> Mapping[str, Any] | None:
    """What `avk replicate` needs to rebuild the policies shown in Excel."""
    run_file = next((item for item in run.inputs if item.role == "run file"), None)
    if run_type not in REPLICA_RUN_TYPES or run_file is None:
        return None
    rows = evidence.rows if evidence is not None else ()
    return {
        "run_file": run_file.path.name,
        "policies": [str(row[POLICY]) for row in rows[:REPLICA_POLICIES]],
    }
