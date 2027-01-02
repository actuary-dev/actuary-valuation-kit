"""Build exactly the manifest's assumptions once per run, with shared table validation."""

from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from datetime import date
from functools import partial
from types import MappingProxyType
from typing import Any, Literal, Self

import polars as pl
from pydantic import ConfigDict, ValidationError, model_validator

from avk.assumptions.models import (
    ExpenseAssumption,
    InterestCurveAssumption,
    ProductParameters,
    TabularAssumption,
)
from avk.inputs.formats import FormatSpec, read
from avk.inputs.policies import PreparationConfig
from avk.inputs.public_formats import PUBLIC_READERS
from avk.inputs.registry import FrozenSpec
from avk.inputs.sources import ResolvedInputs
from avk.model.data import Axis
from avk.model.lang import Above, Below, Binding, Unknown
from avk.model.manifest import Manifest
from avk.runtime.errors import ConfigError

Units = Literal["probability", "fraction", "amount", "annual_effective", "mixed"]


@dataclass(frozen=True)
class AssumptionBinding:
    """How one logical table is read, and the assumption kind that validates it."""

    logical_name: str
    columns: tuple[str, ...]
    model: type[TabularAssumption]
    kind: str
    units: Units
    below: Below
    above: Above
    unknown: Unknown = "error"
    format_name: str | None = None
    optional_columns: tuple[str, ...] = ()
    transform: Callable[[TabularAssumption], TabularAssumption] | None = None

    @property
    def fractional_age(self) -> Literal["floor", "not_applicable"]:
        return "floor" if self.kind == "age_sex" else "not_applicable"


def declare(
    declared: Mapping[str, Binding],
    name: str,
    model: type[TabularAssumption],
    kind: str,
    units: Units,
    *,
    columns: tuple[str, ...] | None = None,
    below: Below | None = None,
    above: Above | None = None,
    logical_name: str | None = None,
    format_name: str | None = None,
    optional_columns: tuple[str, ...] = (),
) -> AssumptionBinding:
    """Loader details for the table bound as `name` (see `model.manifest.table_bindings`).
    Rules the formulas already declare (the integer axis, unknown keys, the value column)
    are taken from there and may not be restated; anything else must be given here."""
    binding = declared.get(name)
    axes = binding.axes if binding else ()
    integer = [axis for axis in axes if axis.kind == "int"]
    if integer:
        if below is not None or above is not None:
            raise ConfigError(f"{name}: integer-axis rules are declared by the formulas")
        below, above = integer[0].below, integer[0].above
    if below is None or above is None:
        raise ConfigError(f"{name}: below and above rules must be declared")
    unknown: Unknown = "error"
    for axis in axes:
        if axis.kind == "keymap" and axis.unknown is not None:
            unknown = axis.unknown
            break
    if binding and binding.value:
        if columns is not None:
            raise ConfigError(f"{name}: the value column is declared by the formulas")
        columns = (binding.value,)
    if columns is None:
        raise ConfigError(f"{name}: value columns must be declared")
    return AssumptionBinding(
        logical_name or name,
        columns,
        model,
        kind,
        units,
        below,
        above,
        unknown,
        format_name,
        optional_columns,
    )


@dataclass(frozen=True)
class ScenarioVariable:
    """One economic variable a generator derives from a bound interest curve.

    `timing` places the curve's unshifted monthly rate `raw` on projection month `t`:
    - `lag`: `raw[t - months]`, zero before month `months`;
    - `fiscal_lag`: as `lag`, with `months` reduced by the months elapsed since the
      fiscal-year start at the valuation date;
    - `fiscal_lead`: `raw[t - 1 + elapsed]` from month 1, ending one month early.
      This aligns locked-in rates to the elapsed months of the reporting year.

    Every value must exceed `lower_bound`. The variables are monthly rates and returns
    that formulas apply as `1 + value`, so the default excludes -1 and below.
    """

    name: str
    curve: str
    column: str
    timing: Literal["lag", "fiscal_lag", "fiscal_lead"]
    months: int = 0
    fiscal_start_month: int | Literal["fiscal_start_month"] | None = None
    lower_bound: float = -1.0

    def __post_init__(self) -> None:
        if self.months < 0:
            raise ValueError(f"{self.name}: months must be nonnegative")
        fiscal = self.timing != "lag"
        if fiscal != (self.fiscal_start_month is not None):
            raise ValueError(f"{self.name}: fiscal_start_month is required only by fiscal timing")
        if isinstance(self.fiscal_start_month, int) and not 1 <= self.fiscal_start_month <= 12:
            raise ValueError(f"{self.name}: fiscal_start_month must be between 1 and 12")


def own_settings(product: str) -> str:
    """The name of the copy of shared settings that a case makes for one product."""
    return f"{product} in this case"


@dataclass
class AssumptionSpec:
    """One run's requirements. Build a fresh spec per run: it caches validated payloads,
    which are shared across that run's basis contexts and must not reach another run."""

    product: str
    tables: Mapping[str, AssumptionBinding]
    scenario_variables: tuple[ScenarioVariable, ...] = ()
    cache: dict[str, TabularAssumption] = field(default_factory=dict)
    parameters: ProductParameters | None = None
    parameter_column: str | None = None
    parameter_defaults: Mapping[str, float] = field(default_factory=dict)

    def settings_of(self, inputs: ResolvedInputs) -> str:
        """The product whose rows of `product_parameters` are read. A product made from another
        reads that product's, or its own copy once a case has changed it alone."""
        copied = own_settings(self.product)
        if copied in inputs.read("product_parameters")["product"]:
            return copied
        return self.parameter_column or self.product

    def load_parameters(self, inputs: ResolvedInputs) -> ProductParameters:
        if self.parameters is None:
            self.parameters = ProductParameters.load_product_config(
                inputs, self.settings_of(inputs)
            )
            if self.parameter_defaults:
                self.parameters = ProductParameters(
                    product_name=self.parameters.product_name,
                    variables={**self.parameter_defaults, **self.parameters.variables},
                )
        return self.parameters


class AssumptionContext(FrozenSpec):
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)
    product: str
    basis: str
    valuation_date: date
    manifest: Manifest
    tables: Mapping[str, TabularAssumption]
    params: Mapping[str, float]
    curves: Mapping[str, ExpenseAssumption]
    source_hashes: Mapping[str, str]

    @model_validator(mode="after")
    def exact_manifest(self) -> Self:
        for name, expected in (
            ("tables", self.manifest.tables),
            ("params", self.manifest.params),
            ("curves", self.manifest.curves),
        ):
            actual = getattr(self, name)
            if set(actual) != expected:
                raise ValueError(
                    f"{self.product}/{self.basis}/{name}: expected {sorted(expected)}, "
                    f"got {sorted(actual)}"
                )
            object.__setattr__(self, name, MappingProxyType(dict(actual)))
        object.__setattr__(self, "source_hashes", MappingProxyType(dict(self.source_hashes)))
        return self


LOADERS = 4  # tables validated at a time
_SHARED: ContextVar[dict[Any, TabularAssumption] | None] = ContextVar(
    "avk_shared_tables", default=None
)


@contextmanager
def shared_tables() -> Iterator[None]:
    """Within one run, checks that meet a table with the same content and the same reading
    rules share its validated payload. Nothing reaches another run."""
    token = _SHARED.set({})
    try:
        yield
    finally:
        _SHARED.reset(token)


def _format(binding: AssumptionBinding, inputs: ResolvedInputs) -> str:
    return (
        inputs.location(binding.logical_name).format
        or binding.format_name
        or inputs.format_of(binding.logical_name)
    )


def _load(
    spec: AssumptionSpec,
    binding: AssumptionBinding,
    inputs: ResolvedInputs,
    config: PreparationConfig,
    frame: pl.DataFrame,
) -> TabularAssumption:
    rule = Axis("binding", "int", 0, 0, binding.below, binding.above, (), None)
    fmt = FormatSpec(
        binding.logical_name,
        {"logical_name": binding.logical_name, "sha256": inputs.fingerprints[binding.logical_name]},
        (rule,),
        binding.columns,
        spec.product,
        config.projection_term * 12,
        binding.units,
        binding.optional_columns,
    )
    selected_format = _format(binding, inputs)
    fields: dict[str, Any] = {
        "kind": binding.kind,
        "units": binding.units,
        "fractional_age": binding.fractional_age,
        "below": binding.below,
        "above": binding.above,
        "unknown": binding.unknown,
    }
    if binding.model is InterestCurveAssumption:
        fields["valuation_month"] = config.valuation_date.month
    shared = _SHARED.get() if selected_format in PUBLIC_READERS else None
    if shared is None:
        return binding.model(table=read(selected_format, frame, fmt), **fields)
    key = (
        selected_format,
        *(tuple(fmt.source.items()), fmt.axes, fmt.columns, fmt.product, fmt.units),
        *(fmt.projection_months, fmt.optional_columns, tuple(frame.schema.items())),
        *(binding.model, tuple(fields.items())),
    )
    if key not in shared:
        shared[key] = binding.model(table=read(selected_format, frame, fmt), **fields)
    return shared[key]


def _cached(
    spec: AssumptionSpec,
    name: str,
    inputs: ResolvedInputs,
    config: PreparationConfig,
    load: Callable[[], TabularAssumption] | None = None,
) -> TabularAssumption:
    if name not in spec.cache:
        try:
            if load is None:
                binding = spec.tables[name]
                load = partial(
                    _load, spec, binding, inputs, config, inputs.read(binding.logical_name)
                )
            item = load()
            transform = spec.tables[name].transform
            spec.cache[name] = transform(item) if transform else item
        except ValidationError as exc:
            raise ConfigError(f"{spec.product}: invalid assumption {name}: {exc}") from exc
    return spec.cache[name]


def load_declared(
    spec: AssumptionSpec, inputs: ResolvedInputs, config: PreparationConfig
) -> dict[str, TabularAssumption]:
    """Read and validate every table and curve the specification declares, once per run.

    This is the input gate: a product's declared inputs are checked even before a formula
    reaches them. Contexts (`build_context`) then hold only what the formulas reach and reuse
    these validated objects rather than reading again.

    Tables are read in order. Those in the kit's own formats are validated side by side; a
    format plug-in keeps to this thread. The first failure in name order is the one reported,
    as when each table is loaded in turn.
    """
    names = sorted(spec.tables)
    loads: dict[str, Callable[[], TabularAssumption]] = {}
    with ThreadPoolExecutor(LOADERS, "avk-table") as pool:
        for name in names:
            if name in spec.cache:
                continue
            binding = spec.tables[name]
            try:
                own = _format(binding, inputs) in PUBLIC_READERS
                frame = inputs.read(binding.logical_name)
            except Exception:
                break  # raised again below, after any earlier table's failure
            load = partial(_load, spec, binding, inputs, config, frame)
            loads[name] = pool.submit(copy_context().run, load).result if own else load
        return {name: _cached(spec, name, inputs, config, loads.get(name)) for name in names}


def build_context(
    spec: AssumptionSpec,
    manifest: Manifest,
    basis: str,
    inputs: ResolvedInputs,
    config: PreparationConfig,
) -> AssumptionContext:
    """The frozen context for one basis: exactly the manifest's tables, curves and parameters."""
    tables: dict[str, TabularAssumption] = {}
    curves: dict[str, ExpenseAssumption] = {}
    try:
        for name in sorted(manifest.tables | manifest.curves):
            if name not in spec.tables:
                raise ConfigError(
                    f"{spec.product}/{basis}: missing assumption specification {name}"
                )
            assumption = _cached(spec, name, inputs, config)
            if name in manifest.curves:
                # A curve a formula reads is a schedule (an interest curve feeds the generator).
                if not isinstance(assumption, ExpenseAssumption):
                    raise ConfigError(f"{spec.product}/{basis}: {name} is not a schedule")
                curves[name] = assumption
            else:
                tables[name] = assumption
        parameters = spec.load_parameters(inputs) if manifest.params else None
        params = (
            {name: parameters.require(name) for name in sorted(manifest.params)}
            if parameters
            else {}
        )
        names = {spec.tables[name].logical_name for name in manifest.tables | manifest.curves}
        if params:
            names.add("product_parameters")
        return AssumptionContext(
            product=spec.product,
            basis=basis,
            valuation_date=config.valuation_date,
            manifest=manifest,
            tables=tables,
            params=params,
            curves=curves,
            source_hashes={name: inputs.fingerprints[name] for name in names},
        )
    except ValidationError as exc:
        raise ConfigError(f"{spec.product}/{basis}: invalid assumption context: {exc}") from exc
