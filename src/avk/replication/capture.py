"""What a replica workbook reproduces: AVK's own inputs and results for a policy testbed.

`capture` runs the same input gate as `avk run` (`check`), keeps the testbed's policies and
one scenario path, and lowers them into the kernel's arrays. Nothing here re-implements a
calculation: the workbook's inputs are the arrays the kernel reads, and its reference values
are the columns the kernel writes (`Capture.grids`, projected on demand, batch by batch, so
a testbed of many policies never holds every column of every policy at once).
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.lowering import lower
from avk.model.compiler import restrict
from avk.model.data import ModelPoints, ScenarioSet
from avk.model.executor import Batch, KernelInputs, OutputRequest, project
from avk.model.ir import ProductIR
from avk.model.kernel import Kernel
from avk.outputs.schema import OutputSchema
from avk.products.registry import ProductFactory
from avk.runs.cases import case_parameters
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.compile import product_kernel
from avk.runs.config import RunConfig, load_run_config
from avk.runs.valuation import valuation_run_parameters
from avk.runtime.errors import ConfigError

# A testbed is a working set for audit, not a book: the workbook's selector lists it and
# shows one policy's projection at a time.
MAX_POLICIES = 50
SUPPORTED_RUN_TYPES = ("Valuation", "Sensitivities")
# Policies per batch when reference values are streamed: bounds the grids held at once
# (a 1,750-column product over 100 years holds about 17 MB per policy).
GRID_BATCH = 8

type Key = tuple[str, str | None]


@dataclass(frozen=True)
class Capture:
    """One product, a testbed of policies and one scenario, as the kernel sees them."""

    config: RunConfig
    config_path: Path | None
    code: str
    label: str
    factory: ProductFactory
    kernel: Kernel
    ir: ProductIR  # the kernel's IR, restricted to the replicated columns
    columns: tuple[Key, ...]  # replicated columns, in the order the workbook shows them
    inputs: KernelInputs  # the testbed and scenario, in the kernel's layout
    policies: tuple[str, ...]
    raw: pl.DataFrame  # the policy table's rows for the testbed, as read
    prepared: pl.DataFrame  # the prepared model points the kernel's fields come from
    companions: Mapping[str, pl.DataFrame]
    scenario: str
    scenario_index: int
    scenario_count: int
    scenario_measure: str
    scenario_provenance: Mapping[str, str]
    scenario_seed: int | None
    case: str | None
    basis: str | None  # the basis the replica is limited to, or None for every basis
    run_parameters: Mapping[str, float | npt.NDArray[np.float64]]
    schema: OutputSchema
    table_sources: Mapping[str, Mapping[str, str]]
    fingerprints: Mapping[str, str]
    notes: tuple[str, ...] = ()
    generated: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def months(self) -> int:
        return self.inputs.months

    def label_of(self, key: Key) -> str:
        return self.kernel.columns[self.kernel.layout.keys.index(key)]

    def each_batch(
        self,
        keys: Sequence[Key],
        consume: Callable[[int, int, npt.NDArray[np.float64]], None],
        batch: int = GRID_BATCH,
    ) -> None:
        """Call `consume(start, stop, values)` per batch of testbed policies, `values` shaped
        `(len(keys), stop - start, months)` exactly as the kernel writes them; only one
        batch of grids is held at a time."""
        labels = tuple(self.label_of(key) for key in keys)
        if not labels:
            return

        def keep(result: Batch) -> None:
            order = [result.columns.index(label) for label in labels]
            consume(result.start, result.stop, result.grids[0][order])

        # Batches never change a number.
        project(
            self.kernel, self.inputs, OutputRequest(grids=labels, batch_size=batch), on_batch=keep
        )

    def policy_grid(self, keys: Sequence[Key], policy: int) -> npt.NDArray[np.float64]:
        """`(len(keys), months)` for one testbed policy."""
        found: list[npt.NDArray[np.float64]] = []

        def pick(start: int, stop: int, values: npt.NDArray[np.float64]) -> None:
            if start <= policy < stop:
                found.append(values[:, policy - start].copy())

        self.each_batch(keys, pick)
        if not found:
            raise IndexError(policy)
        return found[0]


def _product_report(report: CheckReport, product: str | None) -> tuple[str, CheckReport]:
    products = report.products or {report.config.products_to_run[0]: report}
    if product is None:
        if len(products) > 1:
            raise ConfigError(f"The run has products {sorted(products)}: choose one with --product")
        product = next(iter(products))
    if product not in products:
        raise ConfigError(f"Product {product} is not in the run (it has {sorted(products)})")
    return product, products[product]


def _select(
    frame: pl.DataFrame, policies: Sequence[str] | None, first: int | None, limit: int
) -> list[int]:
    """Testbed rows: the named policies, or the book's first `first` (default `limit`)."""
    if policies is None:
        count = min(limit if first is None else first, frame.height)
        if first is not None and first > limit:
            raise ConfigError(f"A testbed holds at most {limit} policies; {first} were asked for")
        return list(range(count))
    numbers = frame["Policy_Number"].cast(pl.String).to_list()
    where = {number: i for i, number in enumerate(numbers)}
    missing = [number for number in policies if number not in where]
    if missing:
        raise ConfigError(f"Policies {missing} are not in the prepared book")
    if len(policies) > limit:
        raise ConfigError(f"A testbed holds at most {limit} policies; {len(policies)} were named")
    return [where[number] for number in policies]


def policy_number_column(frame: pl.DataFrame) -> str | None:
    """The column holding the policy number in a table as read (`Policy Number` in the
    public formats, `Policy_Number` once prepared)."""
    for name in frame.columns:
        if name.replace(" ", "_").lower() == "policy_number":
            return name
    return None


def _rows(frame: pl.DataFrame, policies: Sequence[str]) -> pl.DataFrame:
    """The rows of `frame` for `policies`, in testbed order (several per policy allowed)."""
    column = policy_number_column(frame)
    if column is None:
        return frame.head(0)
    order = {number: i for i, number in enumerate(policies)}
    numbers = frame[column].cast(pl.String)
    picked = frame.filter(numbers.is_in(list(policies)))
    rank = picked[column].cast(pl.String).replace_strict(order, return_dtype=pl.Int64)
    return (
        picked.with_columns(rank.alias("__order"))
        .sort("__order", maintain_order=True)
        .drop("__order")
    )


def _scenario(scenarios: ScenarioSet, scenario: str | None) -> tuple[int, ScenarioSet]:
    if scenario is None:
        index = 0
    elif scenario in scenarios.ids:
        index = scenarios.ids.index(scenario)
    else:
        shown = ", ".join(scenarios.ids[:10]) + (" ..." if len(scenarios.ids) > 10 else "")
        raise ConfigError(f"Scenario {scenario!r} is not in the run's scenarios ({shown})")
    return index, ScenarioSet(
        {name: values[index : index + 1] for name, values in scenarios.variables.items()},
        (scenarios.ids[index],),
        np.ones(1),
        scenarios.measure,
        scenarios.provenance,
        (scenarios.seeds[index],) if scenarios.seeds else (),
    )


def replicated_columns(ir: ProductIR, basis: str | None) -> tuple[Key, ...]:
    """The columns a replica shows, grouped by basis (shared first, then the product's
    bases in order) and in evaluation order within a basis. With `basis`, only that basis's
    columns, the shared ones and whatever they read on other bases."""
    ordered = tuple(key for stage in ir.passes for key in stage.members)
    if basis is not None:
        if basis not in ir.bases:
            raise ConfigError(f"Basis {basis!r} is not one of the product's bases {ir.bases}")
        wanted = [key for key in ordered if key[1] in (None, basis)]
        kept = {q.key for q in restrict(ir, wanted).quantities}
        ordered = tuple(key for key in ordered if key in kept)
    groups = (None, *ir.bases)
    return tuple(sorted(ordered, key=lambda key: groups.index(key[1])))


def capture(
    config: str | Path | RunConfig,
    policies: Sequence[str] | None = None,
    *,
    first: int | None = None,
    scenario: str | None = None,
    product: str | None = None,
    basis: str | None = None,
    case: str | None = None,
    root: str | Path | None = None,
    max_policies: int = MAX_POLICIES,
) -> Capture:
    """Check the run, then lower the testbed (`policies`, or the book's `first` policies)
    on one scenario path for the product's kernel."""
    if policies is not None:
        policies = [str(number) for number in policies]
        if not policies:
            raise ConfigError("Name at least one policy for the testbed")
        if len(set(policies)) != len(policies):
            raise ConfigError("Each testbed policy is named once")
        if first is not None:
            raise ConfigError("Name the policies or take the first N, not both")
    elif first is not None and first < 1:
        raise ConfigError("A testbed has at least one policy")
    path = None if isinstance(config, RunConfig) else Path(config).resolve()
    cfg = config if isinstance(config, RunConfig) else load_run_config(config)
    if cfg.run_type not in SUPPORTED_RUN_TYPES:
        raise ConfigError(
            f"Replication reproduces a Valuation projection; Run_Type {cfg.run_type} is not "
            f"supported (use {' or '.join(SUPPORTED_RUN_TYPES)})"
        )
    report = check(cfg, root=root)
    parameters = None
    if case is not None:
        named = {item.name: item for item in report.cases}
        if case not in named:
            raise ConfigError(f"Case {case!r} is not one of the run's cases {sorted(named)}")
        parameters = case_parameters(
            named[case], cfg.projection_term * 12, dynamic_lapse=cfg.dynamic_lapse
        )
        report = report.case_reports[case]
    code, child = _product_report(report, product)
    if child.points is None or child.scenarios is None:
        raise ConfigError(f"{code}: the input gate prepared no model points")
    factory = run_factory(child.config)
    kernel = product_kernel(factory.definition(), device=child.config.device)
    columns = replicated_columns(kernel.ir, basis)
    ir = restrict(kernel.ir, columns) if basis is not None else kernel.ir
    rows = _select(child.points.frame, policies, first, max_policies)
    frame = child.points.frame[rows]
    chosen_numbers = tuple(frame["Policy_Number"].cast(pl.String).to_list())
    index, chosen = _scenario(child.scenarios, scenario)
    run_parameters = valuation_run_parameters(child.config, parameters)
    inputs = lower(
        child.contexts, ModelPoints(frame, child.points.fields), chosen, kernel, run_parameters
    )
    raw = _rows(child.inputs.read(factory.policy_table), chosen_numbers)
    companions = {name: _rows(table, chosen_numbers) for name, table in child.companions.items()}
    sources = {
        name: dict(ctx.tables[name].table.source)
        for ctx in child.contexts.values()
        for name in ctx.tables
    }
    return Capture(
        config=child.config,
        config_path=path,
        code=code,
        label=str(getattr(factory.definition(), "LABEL", code)),
        factory=factory,
        kernel=kernel,
        ir=ir,
        columns=columns,
        inputs=inputs,
        policies=chosen_numbers,
        raw=raw,
        prepared=frame,
        companions=companions,
        scenario=chosen.ids[0],
        scenario_index=index,
        scenario_count=len(child.scenarios.ids),
        scenario_measure=chosen.measure,
        scenario_provenance=dict(chosen.provenance),
        scenario_seed=chosen.seeds[0] if chosen.seeds else None,
        case=case,
        basis=basis,
        run_parameters=run_parameters,
        schema=factory.valuation_output_schema(child.config.run_type, child.points.frame),
        table_sources=sources,
        fingerprints=dict(child.inputs.fingerprints),
        notes=tuple(dict.fromkeys(child.notes)),
    )
