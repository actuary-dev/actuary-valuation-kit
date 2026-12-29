"""Read-only descriptions of products and run inputs for interactive front ends.

`catalog` describes every registered product: its bases, the logical tables it reads with
their kinds, units and field rules, its parameters and its output dictionary. `describe_run`
resolves a run file's input locations without validating or projecting, and `read_input`
reads one logical table exactly as stored, so an editor can show and change it and a run
can be composed from the edited copies through the ordinary run-file contract.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl

from avk.inputs.registry import BUILTIN_FORMATS, InputSpec
from avk.inputs.sources import IDENTIFIER_COLUMNS, ResolvedInputs, Sources
from avk.model.compiler import bound
from avk.products.registry import ProductFactory, ProductRegistry
from avk.runs.compile import product_ir
from avk.runs.config import RUN_TYPES, RunConfig, load_run_config
from avk.runs.run_file import VERSION_KEY, normalize, read_run_file, v1_key, v2_key
from avk.runtime.errors import ConfigError, InputError

CATEGORIES = (
    "Parameters",
    "Product features",
    "Mortality and morbidity",
    "Persistency",
    "Expenses and commission",
    "Interest and economic",
    "Factors and scales",
    "Reinsurance",
    "Model points",
    "Analysis",
    "Other",
)

_RULES = (
    ("Model points", ("policies_", "policy_funds_", "opening_policies", "closing_policies")),
    ("Parameters", ("product_parameters",)),
    (
        "Product features",
        (
            "ul_variants",
            "ul_funds",
            "ul_strategies",
            "ul_regulatory_caps",
            "par_variants",
            "par_bonus_rates",
            "par_regulation",
            "par_fund_mix",
            "par_declared_rates",
        ),
    ),
    ("Reinsurance", ("reinsurance_",)),
    ("Mortality and morbidity", ("mortality", "morbidity")),
    ("Persistency", ("lapse_rates_", "partial_withdrawals_")),
    (
        "Expenses and commission",
        ("expenses_", "ifrs17_initial_expenses", "ifrs17_renewal_expenses", "commissions_"),
    ),
    (
        "Interest and economic",
        (
            "interest_rates",
            "ifrs17_interest_rates",
            "locked",
            "par_spot_rates",
            "par_fund_curves",
            "par_scenario_paths",
            "ul_asset_returns",
        ),
    ),
    (
        "Factors and scales",
        ("premium_frequency_factors", "_loadings", "_scales", "_caps"),
    ),
    ("Analysis", ("opening_balances", "stresses", "correlations")),
)


def _matches(name: str, pattern: str) -> bool:
    if pattern.endswith("_"):
        return name.startswith(pattern)
    return pattern in name


def table_category(name: str) -> str:
    """The editor group of a logical table, by its name."""
    for category, patterns in _RULES:
        if any(_matches(name, pattern) for pattern in patterns):
            return category
    return "Other"


@dataclass(frozen=True)
class FieldInfo:
    """One field of a keyed product table: kind, allowed values, bounds and meaning."""

    name: str
    kind: str
    meaning: str
    allowed: tuple[float, ...] | None = None
    minimum: float | None = None
    maximum: float | None = None
    minimum_open: bool = False
    maximum_open: bool = False


@dataclass(frozen=True)
class TableInfo:
    """One logical table as a product reads it."""

    name: str
    category: str
    kinds: tuple[str, ...]
    units: tuple[str, ...]
    columns: tuple[str, ...]
    format: str | None
    fields: tuple[FieldInfo, ...] = ()


@dataclass(frozen=True)
class OutputColumn:
    """One output column: where it comes from and what its formula says."""

    name: str
    source: str
    basis: str | None
    component: str
    definition: str
    location: str


@dataclass(frozen=True)
class ProductInfo:
    """Everything a front end needs to present one product code."""

    code: str
    label: str
    family: str
    measurement_model: str
    bases: tuple[str, ...]
    policy_table: str
    companion_tables: tuple[str, ...]
    optional_companion_tables: tuple[str, ...]
    parameter_column: str
    parameters: tuple[str, ...]
    parameter_defaults: Mapping[str, float]
    supported_shocks: tuple[str, ...]
    tables: tuple[TableInfo, ...]
    outputs: tuple[OutputColumn, ...]
    seriatim: tuple[str, ...]
    headline_metrics: tuple[str, ...] = ()
    headline_step: int = 1
    run_types: tuple[str, ...] = RUN_TYPES
    seriatim_steps: Mapping[str, int] = field(default_factory=dict)
    made_from: str = ""  # the built-in product whose rules this one follows


def _family(factory: ProductFactory) -> str:
    if factory.made_from.endswith("_RIDER"):
        return "rider"
    if factory.made_from in ("UNIT_LINKED", "PARTICIPATING"):
        return "savings"
    return "protection"


def _fields(rules: tuple[Any, ...]) -> tuple[FieldInfo, ...]:
    return tuple(
        FieldInfo(
            name=rule.name,
            kind=rule.kind,
            meaning=rule.meaning,
            allowed=None if rule.allowed is None else tuple(sorted(rule.allowed)),
            minimum=rule.minimum,
            maximum=rule.maximum,
            minimum_open=bool(rule.minimum_open),
            maximum_open=bool(rule.maximum_open),
        )
        for rule in rules
    )


def describe_product(factory: ProductFactory) -> ProductInfo:
    """A product's description from its factory and compiled formulas (no kernel build)."""
    definition = factory.definition()
    ir = product_ir(definition)
    spec = factory.assumption_spec()
    rules = factory.table_rules()
    grouped: dict[str, dict[str, Any]] = {}
    for binding in spec.tables.values():
        entry = grouped.setdefault(
            binding.logical_name,
            {"kinds": [], "units": [], "columns": [], "format": None},
        )
        for key, value in (("kinds", binding.kind), ("units", binding.units)):
            if value not in entry[key]:
                entry[key].append(value)
        for column in (*binding.columns, *binding.optional_columns):
            if column not in entry["columns"]:
                entry["columns"].append(column)
        entry["format"] = entry["format"] or binding.format_name
    for name in (
        "product_parameters",
        factory.policy_table,
        *factory.companion_tables,
        *factory.optional_companion_tables,
    ):
        grouped.setdefault(name, {"kinds": [], "units": [], "columns": [], "format": None})
    tables = tuple(
        TableInfo(
            name=name,
            category=table_category(name),
            kinds=tuple(entry["kinds"]),
            units=tuple(entry["units"]),
            columns=tuple(entry["columns"]),
            format=entry["format"] or BUILTIN_FORMATS.get(name),
            fields=_fields(rules.get(name, ())),
        )
        for name, entry in sorted(grouped.items())
    )
    quantities = {quantity.key: quantity for quantity in ir.quantities}
    schema = factory.output_schema("Valuation")
    outputs = []
    for name, column, basis in schema.entries:
        quantity = quantities.get((column, basis)) or quantities.get((column, None))
        outputs.append(
            OutputColumn(
                name=name,
                source=column,
                basis=basis,
                component=quantity.owner if quantity else "",
                definition=" ".join(quantity.doc.split()) if quantity and quantity.doc else "",
                location=(
                    f"{quantity.source.file}:{quantity.source.line}"
                    if quantity is not None and getattr(quantity.source, "file", None)
                    else ""
                ),
            )
        )
    params = tuple(sorted(bound(ir).params))
    return ProductInfo(
        code=factory.code,
        made_from=factory.made_from,
        label=factory.code.replace("_", " ").title().replace("Ifrs", "IFRS"),
        family=_family(factory),
        measurement_model=factory.measurement_model,
        bases=tuple(ir.bases),
        policy_table=factory.policy_table,
        companion_tables=tuple(factory.companion_tables),
        optional_companion_tables=tuple(factory.optional_companion_tables),
        parameter_column=spec.parameter_column or spec.product,
        parameters=params,
        parameter_defaults=dict(spec.parameter_defaults),
        supported_shocks=tuple(sorted(factory.usable_shocks)),
        tables=tables,
        outputs=tuple(outputs),
        seriatim=tuple(entry[0] for entry in schema.seriatim),
        seriatim_steps={name: step for name, _, _, step in schema.seriatim},
        headline_metrics=tuple(factory.case_impact_metrics),
        headline_step=int(factory.case_impact_step),
    )


def catalog(codes: tuple[str, ...] = ()) -> list[ProductInfo]:
    """Every registered product (or the named ones), in code order."""
    registry = ProductRegistry.default()
    return [describe_product(registry.for_code(code)) for code in codes or registry.codes()]


@dataclass(frozen=True)
class RunFileContent:
    """What a run file of either version declares, under the internal (version 1) key names."""

    version: int
    settings: dict[str, Any]  # only the keys the file holds: no defaults, paths as written

    @staticmethod
    def name_of(key: str) -> str:
        """The internal name of a setting given in either version's spelling."""
        return v1_key(key)


def read_run_file_content(path: str | Path) -> RunFileContent:
    """The keys a run file declares, keyed the same way whichever version it is written in.

    An editor reads and changes these names and `spell_run_file` writes them back in the
    file's own version. Only the spelling is checked here; `load_run_config` validates."""
    path = Path(path).resolve()
    data, _ = read_run_file(path)
    if not isinstance(data, Mapping):
        raise ConfigError(f"{path.name} is not a run file")
    try:
        settings, version = normalize(data, RunConfig)
    except ValueError as exc:
        raise ConfigError(f"{path}: invalid run configuration: {exc}") from exc
    return RunFileContent(version, dict(settings))


def spell_run_file(settings: Mapping[str, Any], version: int) -> dict[str, Any]:
    """`settings` (internal key names) as the mapping a run file of `version` holds."""
    if version == 1:
        return dict(settings)
    if version == 2:
        return {VERSION_KEY: 2, **{v2_key(key): value for key, value in settings.items()}}
    raise ConfigError(f"Cannot write run-file version {version!r}: use 1 or 2")


def identifier_column(columns: Iterable[str]) -> str | None:
    """The policy identifier column of a policy or companion table, as the table spells it."""
    named = {name.strip(): name for name in columns}
    for known in sorted(IDENTIFIER_COLUMNS, reverse=True):  # Policy Number before Policy ID
        if known in named:
            return named[known]
    plain = {known.replace(" ", "_").lower() for known in IDENTIFIER_COLUMNS}
    return next((c for c in named.values() if c.strip().replace(" ", "_").lower() in plain), None)


@dataclass(frozen=True)
class InputInfo:
    """One resolved input location of a run file."""

    name: str
    source: str
    path: str | None
    format: str | None
    exists: bool
    category: str
    products: tuple[str, ...]


@dataclass(frozen=True)
class RunDescription:
    """A run file's settings and resolved inputs, without validation or projection."""

    path: Path
    settings: dict[str, Any]
    raw: dict[str, Any]
    inputs: tuple[InputInfo, ...]
    scenarios: InputInfo | None
    products: tuple[str, ...] = field(default_factory=tuple)
    version: int = 1
    declared: dict[str, Any] = field(default_factory=dict)  # `raw` under the internal names


def _config(config: str | Path | RunConfig) -> RunConfig:
    return config if isinstance(config, RunConfig) else load_run_config(config)


def _resolved(cfg: RunConfig) -> ResolvedInputs:
    base = cfg._path.parent if cfg._path else Path.cwd()
    return Sources.resolve(cfg.inputs or InputSpec.model_validate({}), base=base)


def describe_run(config: str | Path | RunConfig) -> RunDescription:
    """Settings and every resolved input location, each with its editor group and the
    run's products that read it."""
    cfg = _config(config)
    resolved = _resolved(cfg)
    registry = ProductRegistry.default()
    readers: dict[str, list[str]] = {}
    for code in cfg.products_to_run:
        try:
            factory = registry.for_code(code)
        except ConfigError:
            continue
        spec = factory.assumption_spec()
        names = {binding.logical_name for binding in spec.tables.values()}
        names.update(
            (
                "product_parameters",
                factory.policy_table,
                *factory.companion_tables,
                *factory.optional_companion_tables,
            )
        )
        for name in names:
            readers.setdefault(name, []).append(code)
    inputs = []
    for name, location in sorted(resolved.locations.items()):
        path = location.path
        inputs.append(
            InputInfo(
                name=name,
                source=location.source,
                path=path,
                format=location.format or BUILTIN_FORMATS.get(name),
                exists=path is not None and Path(path).is_file(),
                category=table_category(name),
                products=tuple(readers.get(name, ())),
            )
        )
    scenarios = None
    if cfg.inputs is not None and cfg.inputs.scenarios is not None:
        location = cfg.inputs.scenarios
        base = cfg._path.parent if cfg._path else Path.cwd()
        path = (
            str(location.path if Path(location.path).is_absolute() else base / location.path)
            if location.path
            else None
        )
        scenarios = InputInfo(
            name="scenarios",
            source=location.source,
            path=path,
            format=location.format,
            exists=path is not None and Path(path).is_file(),
            category="Interest and economic",
            products=tuple(cfg.products_to_run),
        )
    raw: dict[str, Any] = {}
    content = RunFileContent(1, {})
    if cfg._path is not None:
        raw = dict(read_run_file(cfg._path)[0])
        content = read_run_file_content(cfg._path)
    return RunDescription(
        path=cfg._path or Path.cwd(),
        settings=cfg.model_dump(mode="json", by_alias=True),
        raw=raw,
        inputs=tuple(inputs),
        scenarios=scenarios,
        products=tuple(cfg.products_to_run),
        version=content.version,
        declared=content.settings,
    )


def read_input(config: str | Path | RunConfig, name: str) -> pl.DataFrame:
    """One logical table of a run file, as stored (CSV identifier columns as text)."""
    cfg = _config(config)
    resolved = _resolved(cfg)
    if name not in resolved.locations:
        raise InputError(f"Input table {name!r} is not declared by this run file")
    return resolved.read(name)
