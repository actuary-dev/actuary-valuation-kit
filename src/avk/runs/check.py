"""Shared pre-flight orchestration: definitions, contexts, model points and scenarios.

Product-generic: everything product-specific comes through the `ProductFactory` contract.
"""

import json
import logging
import mmap
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from avk.assumptions.context import (
    AssumptionContext,
    AssumptionSpec,
    ScenarioVariable,
    build_context,
    load_declared,
)
from avk.assumptions.models import InterestCurveAssumption, ProductParameters, TabularAssumption
from avk.esg import registry as generators
from avk.inputs.book import BookFindings, DayMonthRule, UniqueIdentifierRule, near_names
from avk.inputs.registry import InputSpec
from avk.inputs.sources import ResolvedInputs, Sources, map_spool, policy_spool, release_pages
from avk.inputs.validation import Issue, Stage, batch_scope, book_issues, row_finding
from avk.model.compiler import bound
from avk.model.data import ModelPoints, ScenarioSet, Table
from avk.model.manifest import Manifest
from avk.products.registry import ProductFactory, ProductRegistry
from avk.runs.batching import group_by_code
from avk.runs.compile import product_ir
from avk.runs.config import RunConfig, load_run_config
from avk.runs.us_scenarios import Scenarios
from avk.runtime.errors import AvkError, ConfigError, Finding, InputError, OutputError, findings_of
from avk.runtime.progress import checked

if TYPE_CHECKING:
    from avk.runs.capital_settings import CapitalSettings
    from avk.runs.cases import Case
    from avk.runs.ifrs17_settings import MeasurementSettings
    from avk.runs.stresses import Stress
    from avk.runs.us_gaap_inputs import Group


@dataclass(frozen=True)
class _Origin:
    """Where one product's policy rows came from when a file holds several products: per source,
    its path and the data rows taken from it. No parts: the rows are the file's own."""

    parts: tuple[tuple[str | None, pl.Series], ...] = ()

    def locate(self, finding: Finding, table: str) -> Finding:
        """The same finding with the rows of its source. The sample keeps to one file."""
        if not self.parts or finding.row is None or finding.table not in (None, table):
            return finding
        placed = [(item, self._place(item.row)) for item in finding.sample if item.row is not None]
        file = placed[0][1][0]
        return replace(
            finding,
            file=file or finding.file,
            sample=tuple(replace(item, row=row) for item, (path, row) in placed if path == file),
        )

    def _place(self, row: int) -> tuple[str | None, int]:
        for path, rows in self.parts:
            if row <= rows.len():
                return path, int(rows[row - 1])
            row -= rows.len()
        raise IndexError("policy row outside the product's sources")


@dataclass
class CheckReport:
    config: RunConfig
    inputs: ResolvedInputs
    tables: dict[str, Table] = field(default_factory=dict)
    assumptions: dict[str, TabularAssumption] = field(default_factory=dict)
    dumps: dict[str, pl.DataFrame] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    contexts: dict[str, AssumptionContext] = field(default_factory=dict)
    points: ModelPoints[pl.DataFrame] | None = None
    horizon: dict[str, Any] | None = None
    scenarios: ScenarioSet | None = None
    reserve_paths: dict[str, Scenarios] = field(default_factory=dict)
    products: dict[str, "CheckReport"] = field(default_factory=dict)
    cases: tuple["Case", ...] = ()  # the run's named cases, parsed and validated once
    case_reports: dict[str, "CheckReport"] = field(default_factory=dict)
    stresses: tuple["Stress", ...] = ()
    capital_settings: "CapitalSettings | None" = None
    measurement: "MeasurementSettings | None" = None
    rollforward_balances: pl.DataFrame | None = None
    gaap_groups: list["Group"] = field(default_factory=list)
    streamed_policies: bool = False
    recognition_snapshot: bool = False
    # Companion policy tables, read once per run (`ProductFactory.companion_tables`).
    companions: dict[str, pl.DataFrame] = field(default_factory=dict)
    prepared_mapping: mmap.mmap | None = field(default=None, repr=False)
    findings: list[Finding] = field(default_factory=list)
    origin: "_Origin" = field(default_factory=lambda: _Origin(), repr=False)
    _ifrs_capital: "CheckReport | None" = field(
        default=None, repr=False, compare=False, kw_only=True
    )

    def release_prepared_pages(self) -> None:
        """Give the memory of the prepared book back; its file is read again when needed."""
        if self.prepared_mapping is not None:
            release_pages(self.prepared_mapping)

    @property
    def product_summaries(self) -> tuple[str, ...]:
        products = self.products or {self.config.products_to_run[0]: self}
        summaries = []
        for code, child in products.items():
            assert child.points is not None and child.scenarios is not None
            if self.config.us_annuity_reserves is not None:
                paths = ", ".join(f"{len(s.ids)} {kind}" for kind, s in self.reserve_paths.items())
                detail = (
                    f"The VM-22 files contain {paths} scenarios."
                    if paths
                    else "No VM-22 scenarios supplied."
                )
                summaries.append(f"{code} has {child.points.frame.height} contracts. {detail}")
                continue
            summaries.append(
                f"{code}: {child.points.frame.height} policies; "
                f"{len(child.tables)} tables; "
                f"bases {', '.join(child.contexts)}; "
                f"{child.config.projection_term * 12} months; "
                f"{len(child.scenarios.ids)} scenario{'' if len(child.scenarios.ids) == 1 else 's'}"
            )
        return tuple(summaries)

    @property
    def ok(self) -> bool:
        return True  # validation failures raise before a report is returned

    @property
    def all_findings(self) -> tuple[Finding, ...]:
        """Warnings and notes of the run and its cases, each once and warnings first."""
        return _ordered(_report_findings(self))


def run_factory(cfg: RunConfig) -> ProductFactory:
    if len(cfg.products_to_run) != 1:
        raise ConfigError("Preparation currently supports one product per run")
    if cfg.products_to_run == ("US_UNIVERSAL_LIFE",) and (tax := cfg.us_7702):
        from avk.products.us_universal_life.factory import TaxBenefitFactory

        return TaxBenefitFactory(tax.interest, tax.mortality)
    # Technical provisions value the IFRS 17 measurement cashflows of the same products.
    return output_factory(cfg.products_to_run[0], cfg.run_type)


def output_factory(code: str, run_type: str) -> ProductFactory:
    """Select the same measurement definition for reporting and preparation."""
    if run_type in ("IFRS17", "TechnicalProvisions"):
        from avk.products.credit_life.factory import IfrsCreditLifeFactory
        from avk.products.rider.factory import (
            IfrsAccidentalDeathFactory,
            IfrsCriticalIllnessFactory,
            IfrsDisabilityFactory,
        )
        from avk.products.term.factory import IfrsTermFactory, TermFactory, measured
        from avk.products.unit_linked.factory import IfrsUnitLinkedFactory

        factories: dict[str, type[ProductFactory]] = {
            "TERM": IfrsTermFactory,
            "ACCIDENTAL_DEATH_RIDER": IfrsAccidentalDeathFactory,
            "CRITICAL_ILLNESS_RIDER": IfrsCriticalIllnessFactory,
            "DISABILITY_RIDER": IfrsDisabilityFactory,
            "CREDIT_LIFE": IfrsCreditLifeFactory,
            "UNIT_LINKED": IfrsUnitLinkedFactory,
        }
        if code in factories:
            return factories[code]()
        factory = ProductRegistry.default().for_code(code)
        # A product made from term is measured on its own formulas, as term is on its own.
        return measured(factory) if isinstance(factory, TermFactory) else factory
    return ProductRegistry.default().for_code(code)


def _resolve_inputs(cfg: RunConfig, base_root: Path) -> ResolvedInputs:
    if cfg.inputs is None:
        raise ConfigError("Inputs is required. Set Inputs.Tables to the table list.")
    return Sources.resolve(cfg.inputs, base=cfg._path.parent if cfg._path else base_root)


def _gate_config(config: str | Path | RunConfig) -> RunConfig:
    if isinstance(config, RunConfig):
        return config
    try:
        return load_run_config(config)
    except ConfigError as exc:
        exc.findings = tuple(
            replace(item, file=item.file or str(Path(config).resolve()))
            for item in findings_of(exc)
        )
        raise


def _scenario_variables(cfg: RunConfig, spec: AssumptionSpec) -> tuple[ScenarioVariable, ...]:
    return tuple(
        replace(variable, fiscal_start_month=cfg.fiscal_start_month)
        if variable.fiscal_start_month == "fiscal_start_month"
        else variable
        for variable in spec.scenario_variables
    )


def _scenario_curves(
    spec: AssumptionSpec, assumptions: dict[str, TabularAssumption]
) -> dict[str, InterestCurveAssumption]:
    curves: dict[str, InterestCurveAssumption] = {}
    for name in sorted({variable.curve for variable in spec.scenario_variables}):
        curve = assumptions.get(name)
        if not isinstance(curve, InterestCurveAssumption):
            raise ConfigError(f"{spec.product}: {name} is not an interest curve")
        curves[name] = curve
    return curves


def _check_declarations(code: str, spec: AssumptionSpec, declared: Manifest) -> None:
    """The loading specification covers exactly what the definition binds."""
    tables = declared.tables | declared.curves
    unused = set(spec.tables) - tables
    if unused:
        raise ConfigError(f"{code}: assumption specification for unbound tables {sorted(unused)}")
    missing = tables - set(spec.tables)
    if missing:
        raise ConfigError(f"{code}: missing assumption specification {sorted(missing)}")
    generated = {variable.name for variable in spec.scenario_variables}
    if declared.scen_vars != generated:
        raise ConfigError(
            f"{code}: scenario variables bound {sorted(declared.scen_vars)} "
            f"but declared {sorted(generated)}"
        )


def _companions(
    factory: ProductFactory, inputs: ResolvedInputs, report: CheckReport
) -> dict[str, pl.DataFrame]:
    """The factory's companion policy tables, each read once per run."""
    required = factory.required_companions(report.tables)
    for name in required:
        if name not in report.companions:
            report.companions[name] = inputs.read(name)
    return {name: report.companions[name] for name in required}


def _finding_context(finding: Finding, factory: ProductFactory, inputs: ResolvedInputs) -> Finding:
    table = finding.table
    about_rows = finding.column is not None or finding.sample or finding.code.startswith("policy.")
    if table is None and about_rows:
        table = factory.policy_table
    file = finding.file
    if file is None and table is not None and table in inputs.locations:
        file = inputs.location(table).path
    return replace(
        finding,
        product=factory.code if finding.product is None else finding.product,
        table=table,
        file=file,
    )


def _policy_error(
    factory: ProductFactory, inputs: ResolvedInputs, code: str, message: str
) -> InputError:
    finding = Finding("error", message, code, table=factory.policy_table)
    return InputError(message, findings=[_finding_context(finding, factory, inputs)])


@contextmanager
def _carry_findings(report: CheckReport, factory: ProductFactory | None = None) -> Iterator[None]:
    """Keep diagnostics from completed checks when a later check fails."""
    try:
        yield
    except AvkError as exc:
        findings = findings_of(exc)
        if factory is not None:
            findings = tuple(_finding_context(item, factory, report.inputs) for item in findings)
        exc.findings = (*_report_findings(report, explained_by=findings), *findings)
        raise


def _unread_settings(factory: ProductFactory, held: Mapping[str, float]) -> list[Issue]:
    """One warning about the settings a basis asks for although no formula reads them."""
    neutral = factory.unread_settings
    names = [name for name in neutral if name in held and held[name] != neutral[name]]
    if not names:
        return []
    return [
        Issue(
            "warning",
            f"{factory.code} does not use these settings of the basis, so no figure depends on "
            f"them: {', '.join(names)}",
            "basis.unread_parameter",
            table="product_parameters",
            action="Do not rely on these settings",
            count=len(names),
            total=len(neutral),
            stage=Stage.BASIS,
        )
    ]


def _raise_errors(issues: list[Issue], report: CheckReport, factory: ProductFactory) -> None:
    findings = [
        _finding_context(report.origin.locate(item, factory.policy_table), factory, report.inputs)
        for item in issues
    ]
    errors = [item.message for item in findings if item.severity == "error"]
    if errors:
        raise InputError("\n".join(errors), findings=findings)
    report.notes.extend(item.message for item in findings if item.severity == "warning")
    report.findings.extend(findings)


# A governed run presents complete reserves: a projection that stops before a policy's
# runoff ends is refused there, while an ordinary (research) run carries the warning.
_COMPLETE_RUNOFF: ContextVar[bool] = ContextVar("avk_complete_runoff", default=False)
GOVERNED_RUNOFF = (
    " A governed run requires the full runoff: lengthen Projection_Term, or submit the "
    "run as research."
)


@contextmanager
def complete_runoff(required: bool = True) -> Iterator[None]:
    """Within the block, `check` refuses a projection that ends before any policy's runoff
    (the factory's `runoff_issues`) instead of noting it."""
    token = _COMPLETE_RUNOFF.set(required)
    try:
        yield
    finally:
        _COMPLETE_RUNOFF.reset(token)


def _check_runoff(factory: ProductFactory, report: CheckReport) -> None:
    from avk.products import horizon

    assert report.points is not None
    points = report.points.frame
    years = report.config.projection_term
    months = years * 12
    valuation = report.config.valuation_date
    steps = factory.validator().final_steps(points, report.tables)
    if steps is not None and len(steps):
        latest = steps.max()
        assert isinstance(latest, int)
        truncated = (steps >= months).sum()
        report.horizon = {
            "projection_years": years,
            "required_years": horizon.required_years(latest),
            "policies": points.height,
            "truncated": truncated,
            "complete": truncated == 0,
            "last_month": horizon.calendar_month(valuation, latest),
        }
    issues = []
    if type(factory).runoff_issues is not ProductFactory.runoff_issues:
        for issue in factory.runoff_issues(points, months):
            if issue.code == "unclassified":
                issue = replace(issue, code="horizon.truncated")
            if steps is not None and issue.code == "horizon.truncated":
                issue = horizon.dated(issue, steps, valuation)
            issues.append(issue)
    elif steps is not None:
        issues = horizon.horizon_findings(
            factory.code,
            points,
            steps,
            months,
            made_from=factory.made_from,
            required=factory.made_from in horizon.REQUIRED,
            valuation_date=valuation,
        )
    if _COMPLETE_RUNOFF.get():
        issues = [
            replace(
                issue,
                severity="error",
                message=issue.message + GOVERNED_RUNOFF,
                template=issue.template + GOVERNED_RUNOFF if issue.template is not None else None,
            )
            if issue.severity == "warning"
            else issue
            for issue in issues
        ]
    _raise_errors(issues, report, factory)


def check_decrements(report: CheckReport, parameters: Mapping[str, Any]) -> None:
    """Final decrement probabilities of every product for one projection's run parameters
    (the base's, a case's or a stress's), before that projection."""
    from avk.products.horizon import expense_year_findings

    for child in (report.products or {report.config.products_to_run[0]: report}).values():
        assert child.points is not None
        months = child.config.projection_term * 12
        factory = run_factory(child.config)
        frame = child.points.frame
        issues = factory.decrement_issues(child.contexts, frame, parameters, months)
        issues += expense_year_findings(factory.code, frame, child.contexts, months)
        before = len(child.findings)
        _raise_errors(issues, child, factory)
        if child is not report:
            report.findings.extend(child.findings[before:])


class _Spool:
    """Prepared batches of a streamed book on disk, read back as one memory-mapped frame."""

    def __init__(self) -> None:
        self.fields: tuple[str, ...] = ()
        self._schema: Any = None
        self._file = policy_spool()
        self._writer: Any = None

    def write(self, points: ModelPoints[pl.DataFrame]) -> None:
        import pyarrow.ipc as ipc  # type: ignore[import-untyped]

        if self._schema is None:
            self.fields = points.fields
            self._schema = points.frame.schema
            # Status is a numeric model field with NaN for missing values. Other raw columns
            # retain the Parquet file's own fixed schema; the adapters declare the remaining
            # derived column types.
            if "Policy_Status" in self._schema:
                self._schema["Policy_Status"] = pl.Float64()
        table = points.frame.cast(self._schema).to_arrow(compat_level=pl.CompatLevel.newest())
        if self._writer is None:
            self._writer = ipc.new_file(self._file, table.schema)
        self._writer.write_table(table)

    def close(self) -> None:
        """Release the file, which deletes it unless `read` has mapped it."""
        try:
            if self._writer is not None:
                self._writer.close()
        finally:
            self._writer = None
            self._file.close()

    def read(self, report: CheckReport) -> ModelPoints[pl.DataFrame]:
        import pyarrow as pa
        import pyarrow.ipc as ipc

        report.streamed_policies = True
        # Own the mapping so clean pages can be discarded after each physical batch.
        # Arrow view types and no rechunking retain zero-copy prepared columns.
        self._writer.close()
        self._writer = None
        mapping = map_spool(self._file)
        report.prepared_mapping = mapping
        with ipc.open_file(pa.BufferReader(mapping)) as reader:
            frame = pl.from_arrow(reader.read_all(), rechunk=False)
        assert isinstance(frame, pl.DataFrame)
        report.release_prepared_pages()
        return ModelPoints(frame, self.fields)


def _unrequested(
    factory: ProductFactory, raw: pl.DataFrame, cfg: RunConfig, table: str
) -> Finding | None:
    """Rows of a product the run does not ask for."""
    message = f"{table}: product code not in Products_to_run"
    accepted = ", ".join(cfg.products_to_run)
    action = "Add the product to Products_to_run, or remove its rows"
    try:
        codes = factory.model_point_adapter({}).product_codes(raw)
        mask = codes.is_null() | ~codes.is_in(cfg.products_to_run)
    except pl.exceptions.PolarsError:
        return Finding(
            "error",
            message,
            "product.not_requested",
            table=table,
            action=action,
            stage=Stage.ROW,
        )
    if not mask.any():
        return None
    column = next((name for name in ("Product_Code", "Product Code") if name in raw.columns), None)
    return row_finding(
        "error",
        "product.not_requested",
        message,
        raw,
        mask,
        table=table,
        column=column,
        accepted=accepted,
        action=action,
        identifier=factory.validator().identifier,
    )


def _prepare(
    factory: ProductFactory,
    inputs: ResolvedInputs,
    cfg: RunConfig,
    report: CheckReport,
    raw: pl.DataFrame | None = None,
    *,
    recognition: bool = False,
) -> ModelPoints[pl.DataFrame]:
    """Validate and prepare the whole book: one frame, or the batches of a Parquet file. Both
    are folded by the same rules, so the verdict depends on the rows alone."""
    table = factory.policy_table
    validator = factory.recognition_validator() if recognition else factory.validator()
    if cfg.run_type in ("USAnnuityReserves", "USGAAP"):
        from avk.products.us_annuity.validation import (
            FixedAnnuityPolicyValidator,
            IncomeAnnuityPolicyValidator,
        )

        if isinstance(validator, (FixedAnnuityPolicyValidator, IncomeAnnuityPolicyValidator)):
            validator.allow_vm22 = True
    companions: dict[str, pl.DataFrame] | None = None
    batches: Iterable[pl.DataFrame]
    spool = None
    if recognition:
        raw = inputs.read(table) if raw is None else raw
        raw, snapshot = factory.recognition_tables(
            raw, _companions(factory, inputs, report), cfg.valuation_date
        )
        companions = dict(snapshot)
        batches = (raw,)
    elif raw is None and inputs.location(table).source == "parquet":
        spool = _Spool()
        batches = inputs.policy_batches(table, cfg.batch_size)
    else:
        batches = (inputs.read(table) if raw is None else raw,)

    book = BookFindings(table)
    unrequested = BookFindings(table)
    duplicates = validator.duplicate_template()
    identifiers = UniqueIdentifierRule(
        validator.identifier, duplicates or f"{table}: duplicate value(s) in identifier column"
    )
    # Verdicts of the book rules stand only once every row rule has passed.
    rules = validator.book_rules()
    written = [DayMonthRule(name) for name in validator.day_first_dates]
    # The validator of an extension may leave duplicates to itself, in a book read whole.
    own_duplicates = duplicates is None and spool is None
    indexed = 0
    adapter = None
    points = None
    try:
        for rows in batches:
            first_row = book.rows + 1
            book.rows += rows.height
            unrequested.rows = book.rows
            with batch_scope():
                issues = [
                    _near_missing(item, rows)
                    for item in validator.validate_at(rows, cfg.valuation_date)
                    if own_duplicates or item.code != "policy.duplicate_id"
                ]
            passed = book.add(issues, first_row=first_row)
            for order in written:
                order.observe(rows, first_row)
            named = validator.identifier in rows.columns
            if named:
                identifiers.observe(rows, first_row)
                indexed += rows.height
            stray = _unrequested(factory, rows, cfg, table)
            if stray is not None:
                unrequested.add([stray], first_row=first_row)
            if not passed or stray is not None:
                continue
            for rule in rules:
                rule.observe(rows, first_row)
            if book.refusal is not None:
                continue
            stage = int(Stage.COMPANION)
            try:
                if adapter is None:
                    if companions is None:
                        companions = _companions(factory, inputs, report)
                    tables = MappingProxyType(dict(report.tables))
                    adapter = (
                        factory.companion_adapter(tables, MappingProxyType(companions))
                        if companions
                        else factory.model_point_adapter(tables)
                    )
                if companions:
                    linked = validator.validate_companions(rows, companions, cfg.valuation_date)
                    if not book.add(linked, first_row=first_row, stage=stage):
                        continue
                stage = int(Stage.BASIS)
                prepared = adapter.prepare(rows, cfg)
            except pl.exceptions.PolarsError as exc:
                # Other polars messages quote cell values, which a finding must not show.
                known = isinstance(exc, pl.exceptions.ColumnNotFoundError)
                detail = str(exc) if known else type(exc).__name__
                logging.getLogger(__name__).debug("%s: preparation failed", table, exc_info=exc)
                failure = InputError(f"{table}: cannot prepare model points: {detail}")
                book.refuse(failure, first_row=first_row, stage=stage)
                continue
            except AvkError as exc:
                book.refuse(exc, first_row=first_row, stage=stage)
                continue
            if not named:
                numbers = prepared.frame["Policy_Number"].rename(validator.identifier)
                identifiers.observe(numbers.to_frame(), first_row)
                indexed += rows.height
            if spool is None:
                points = prepared
            elif not book.failed:
                spool.write(prepared)
        if book.rows == 0 and not book.failed:
            raise _policy_error(factory, inputs, "policy.empty", f"{table}: has no policies")
        if not own_duplicates:
            book.add(identifiers.issues(), first_row=1)
        for order in written:
            book.add(order.issues(), first_row=1)
        # These rules saw every row only if no earlier rule kept a batch from them.
        if not unrequested.failed and book.clean(Stage.BOOK):
            book.add(book_issues(rules), first_row=1, stage=Stage.BOOK)
            if companions and indexed == book.rows:
                orphans = validator.companion_orphans(identifiers.contains, companions)
                book.add(orphans, first_row=1, stage=Stage.COMPANION)
        heights = {name: frame.height for name, frame in (companions or {}).items()}
        _raise_errors(book.verdict(heights, unrequested.verdict()), report, factory)
        if book.refusal is not None:
            raise book.refusal
        if spool is not None:
            return spool.read(report)
    finally:
        identifiers.close()
        if spool is not None:
            spool.close()
    assert points is not None
    return points


def _near_missing(finding: Finding, frame: pl.DataFrame) -> Finding:
    """Point at a column that differs from a missing one only in case, spaces or underscores."""
    if finding.code != "policy.missing_column" or finding.column is None:
        return finding
    near = near_names(finding.column.split(", "), frame.columns)
    if not near:
        return finding
    hint = f"Found {', '.join(repr(name) for name in near)}; the name must match exactly"
    return replace(finding, action=f"{finding.action}. {hint}" if finding.action else hint)


def _check_single(
    config: str | Path | RunConfig,
    *,
    root: str | Path | None = None,
    dump_inputs: str | Path | None = None,
    inputs: ResolvedInputs | None = None,
    raw: pl.DataFrame | None = None,
    defer_dumps: bool = False,
    shared: CheckReport | None = None,
    recognition: bool = False,
    origin: _Origin | None = None,
) -> CheckReport:
    cfg = config if isinstance(config, RunConfig) else load_run_config(config)
    base_root = Path(root or cfg.root_folder or Path.cwd()).resolve()
    factory = run_factory(cfg)
    inputs = _resolve_inputs(cfg, base_root) if inputs is None else inputs
    report = CheckReport(cfg, inputs, recognition_snapshot=recognition, origin=origin or _Origin())
    with _carry_findings(report, factory):
        _prepare_single(report, factory, base_root, dump_inputs, raw, defer_dumps, shared)
    return report


def _prepare_single(
    report: CheckReport,
    factory: ProductFactory,
    base_root: Path,
    dump_inputs: str | Path | None,
    raw: pl.DataFrame | None,
    defer_dumps: bool,
    shared: CheckReport | None,
) -> None:
    cfg, inputs = report.config, report.inputs
    diagnostics = factory.diagnostics()
    months = cfg.projection_term * 12

    # The formulas are checked first: a definition error is reported with its file and line
    # before anything reads the definition's bindings or any input.
    ir = product_ir(factory.definition())
    spec = factory.assumption_spec()
    if shared is not None:
        for name, assumption in shared.assumptions.items():
            logical = spec.tables[name].logical_name
            if (
                logical in inputs.fingerprints
                and inputs.fingerprints[logical] == shared.inputs.fingerprints.get(logical)
                and (
                    not isinstance(assumption, InterestCurveAssumption)
                    or cfg.valuation_date == shared.config.valuation_date
                )
            ):
                spec.cache[name] = assumption
    # Strict parameters first retains the existing failure order and diagnostics.
    spec.scenario_variables = _scenario_variables(cfg, spec)
    parameters = spec.load_parameters(inputs)
    # The input gate validates everything the definition declares (bound); each basis
    # context then holds exactly what that basis's formulas reach (the IR's manifest).
    declared = bound(ir)
    _check_declarations(factory.code, spec, declared)
    assumptions = load_declared(spec, inputs, cfg)
    report.assumptions = assumptions
    if cfg.us_7702 and cfg.products_to_run == ("US_UNIVERSAL_LIFE",):
        report.notes.append(cfg.us_7702.note)
    for name in sorted(declared.params):
        parameters.require(name)
    # The generator reads the interest curves its scenario variables name; schedule curves are
    # read by formulas instead.
    curves = _scenario_curves(spec, assumptions)
    for basis in ir.bases:
        context = build_context(spec, ir.manifest[basis], basis, inputs, cfg)
        old = shared.contexts[basis] if shared is not None else None
        report.contexts[basis] = (
            old
            if old is not None
            and old.valuation_date == cfg.valuation_date
            and old.params == context.params
            and old.source_hashes == context.source_hashes
            and all(old.tables[name] is item for name, item in context.tables.items())
            and all(old.curves[name] is item for name, item in context.curves.items())
            else context
        )
    reached = {name for context in report.contexts.values() for name in context.params}
    held = {name: parameters.require(name) for name in set(declared.params) - reached}
    _raise_errors(_unread_settings(factory, held), report, factory)
    report.tables.update({name: item.table for name, item in assumptions.items()})
    report.tables["product_parameters"] = (
        shared.tables["product_parameters"]
        if shared is not None
        and inputs.fingerprints["product_parameters"]
        == shared.inputs.fingerprints["product_parameters"]
        else ProductParameters.load_table(inputs, spec.settings_of(inputs), months)
    )

    report.points = _prepare(
        factory, inputs, cfg, report, raw, recognition=report.recognition_snapshot
    )
    _check_runoff(factory, report)

    location = cfg.inputs.scenarios if cfg.inputs else None
    if location is None and cfg.us_annuity_reserves is None:
        report.notes.append(
            "No scenarios in the run file (Inputs.Scenarios): one path follows the interest curve"
        )
    run_folder = cfg._path.parent if cfg._path else base_root
    generator = generators.generator_for(location, spec.scenario_variables, base=run_folder)
    report.scenarios = (
        shared.scenarios
        if shared is not None
        and shared.scenarios is not None
        and cfg.valuation_date == shared.config.valuation_date
        and cfg.fiscal_start_month == shared.config.fiscal_start_month
        and all(shared.assumptions[name] is curve for name, curve in curves.items())
        else generator.generate_deferred(curves, months)
    )
    if cfg.scenario_summary is not None and len(report.scenarios.ids) < 2:
        raise ConfigError("Scenario_Summary requires multiple scenario paths")

    if dump_inputs is not None:
        report.dumps = diagnostics.assumption_dumps(assumptions, parameters, inputs, cfg)
        for name in report.points.fields:
            report.dumps[f"inforce__{name}"] = pl.DataFrame(
                {
                    "Policy_Number": report.points.frame["Policy_Number"],
                    name: report.points.frame[name],
                }
            )
        report.dumps["prepared_policies"] = report.points.frame
        report.dumps["scenarios"] = pl.DataFrame(
            {name: values[0] for name, values in report.scenarios.variables.items()}
        )
        report.dumps.update(
            diagnostics.preparation_dumps(report.points, report.scenarios, cfg, cfg.batch_size)
        )
    for note in report.notes:
        logging.getLogger(__name__).info(note)
    if dump_inputs is not None and not defer_dumps:
        _write_dumps(report, Path(dump_inputs), base_root, parameters)


def _check_base(
    config: str | Path | RunConfig,
    *,
    root: str | Path | None = None,
    dump_inputs: str | Path | None = None,
    inputs: ResolvedInputs | None = None,
    shared: CheckReport | None = None,
) -> CheckReport:
    """Validate all requested product groups before any projection."""
    cfg = config if isinstance(config, RunConfig) else load_run_config(config)
    base_root = Path(root or cfg.root_folder or Path.cwd()).resolve()
    if len(cfg.products_to_run) == 1:
        return _check_single(cfg, root=root, dump_inputs=dump_inputs, inputs=inputs, shared=shared)
    inputs = _resolve_inputs(cfg, base_root) if inputs is None else inputs
    registry = ProductRegistry.default()
    factories = [registry.for_code(code) for code in cfg.products_to_run]
    collected: dict[str, list[pl.DataFrame]] = {code: [] for code in cfg.products_to_run}
    origins: dict[str, list[tuple[str | None, pl.Series]]] = {code: [] for code in collected}
    seen: set[tuple[str, str | None]] = set()
    for factory in factories:
        location = inputs.location(factory.policy_table)
        key = (location.source, location.path)
        if key in seen:
            continue
        seen.add(key)
        raw = inputs.read(factory.policy_table)
        adapter = factory.model_point_adapter({})
        try:
            codes = adapter.product_codes(raw)
        except pl.exceptions.PolarsError as exc:
            message = (
                f"{factory.policy_table}: product code not in Products_to_run; "
                f"cannot derive product code: {exc}"
            )
            raise _policy_error(factory, inputs, "product.not_requested", message) from exc
        stray = _unrequested(factory, raw, cfg, factory.policy_table)
        if stray is not None:
            raise InputError(stray.message, findings=[_finding_context(stray, factory, inputs)])
        points = ModelPoints(raw.with_columns(codes.alias("Product_Code")), ())
        for code in group_by_code(points):
            # Keep original labels so validation can check that the option matches the product.
            collected[code].append(raw.filter(codes == code))
            origins[code].append((location.path, (codes == code).arg_true() + 1))
    report = CheckReport(cfg, inputs)
    with _carry_findings(report):
        for factory in factories:
            frames = collected[factory.code]
            if not frames:
                message = f"{factory.code}: has no policies"
                raise _policy_error(factory, inputs, "policy.empty", message)
            # Optional product labels can be omitted per source. Fill only absent columns
            # with the adapter-derived code; validation rejects wrong or null labels.
            labels = {"Product Code", "Product_Code"} & set().union(
                *(frame.columns for frame in frames)
            )
            aligned = [
                frame.with_columns(
                    pl.lit(factory.code).alias(name) for name in labels - set(frame.columns)
                )
                for frame in frames
            ]
            try:
                raw = pl.concat(aligned, how="diagonal_relaxed")
            except pl.exceptions.PolarsError as exc:
                raise InputError(f"{factory.code}: incompatible policy sources: {exc}") from exc
            child = _check_single(
                cfg.model_copy(update={"products_to_run": (factory.code,)}),
                root=base_root,
                dump_inputs=Path(dump_inputs) / factory.code if dump_inputs is not None else None,
                inputs=inputs,
                raw=raw,
                origin=_Origin(tuple(origins[factory.code])),
                defer_dumps=True,
                shared=shared.products.get(factory.code) if shared is not None else None,
            )
            report.products[factory.code] = child
            report.notes.extend(child.notes)
            report.findings.extend(child.findings)
        if dump_inputs is not None:
            for factory in factories:
                child = report.products[factory.code]
                parameters = factory.assumption_spec().load_parameters(inputs)
                _write_dumps(child, Path(dump_inputs) / factory.code, base_root, parameters)
    return report


def check(
    config: str | Path | RunConfig,
    *,
    root: str | Path | None = None,
    dump_inputs: str | Path | None = None,
) -> CheckReport:
    """The same complete input gate for ordinary runs and every independent case."""
    from avk.runs.capabilities import require_support
    from avk.runs.cases import load_cases
    from avk.runs.ifrs17_rollforward_settings import configure_rollforward
    from avk.runs.scope import require_one_currency
    from avk.runs.stresses import load_stresses

    cfg = _gate_config(config)
    if cfg.run_type == "SolvencyII":
        from avk.runs.solvency_ii import check_inputs

        base = Path(root or cfg.root_folder or Path.cwd()).resolve()
        return check_inputs(cfg, base, dump_inputs)[0]
    require_support(cfg)
    cfg, rollforward_logical = configure_rollforward(cfg)
    base_root = Path(root or cfg.root_folder or Path.cwd()).resolve()
    cfg, stresses = load_stresses(cfg, base_root)
    cases = load_cases(cfg, base_root)
    report = _check_base(cfg, root=base_root, dump_inputs=dump_inputs)
    with _carry_findings(report):
        _check_analyses(report, base_root, dump_inputs, cases, stresses, rollforward_logical)
        require_one_currency(report)
        checked(report)
    return report


def _check_analyses(
    report: CheckReport,
    base_root: Path,
    dump_inputs: str | Path | None,
    cases: tuple["Case", ...],
    stresses: tuple["Stress", ...],
    rollforward_logical: str | None,
) -> None:
    from avk.runs.cases import case_parameters, case_report
    from avk.runs.overrides import resolve_overrides

    cfg = report.config
    months = cfg.projection_term * 12
    check_decrements(report, case_parameters(None, months, dynamic_lapse=cfg.dynamic_lapse))
    report.cases = cases
    report.stresses = stresses
    products = report.products or {cfg.products_to_run[0]: report}
    if cfg.run_type in {"IFRS17", "StressCapital", "TechnicalProvisions"} and any(
        child.scenarios is not None and len(child.scenarios.ids) > 1 for child in products.values()
    ):
        raise ConfigError(f"{cfg.run_type} requires a single scenario path")
    if cfg.run_type == "IFRS17":
        from avk.runs.ifrs17 import _capital_report
        from avk.runs.ifrs17_settings import measurement_settings

        for child in products.values():
            child.measurement = measurement_settings(child)
            before = len(child.findings)
            try:
                child._ifrs_capital = _capital_report(child, base_root, scope=cfg.products_to_run)
            finally:
                if child is not report:
                    report.findings.extend(child.findings[before:])
    elif cfg.ifrs17 is not None:
        raise ConfigError("IFRS17 settings require Run_Type IFRS17")
    if stresses:
        from avk.runs.capital_settings import capital_settings, discount_curve

        assert isinstance(cfg.stress_set, dict)
        report.capital_settings = capital_settings(
            cfg.stress_set,
            tuple(s.risk for s in stresses),
            cfg._path.parent if cfg._path else base_root,
        )
        if report.capital_settings is not None:
            shared_rates = None
            for child in products.values():
                assert child.scenarios is not None
                curve = report.capital_settings.curve
                rates = discount_curve(child, curve)
                if not np.isfinite(rates).all() or (rates <= -1).any():
                    raise ConfigError("Settings.Discount_Curve must be finite and exceed -1")
                if shared_rates is not None and not np.array_equal(rates, shared_rates):
                    raise ConfigError(
                        "Combined portfolio needs identical Discount_Curve rates for every product"
                    )
                shared_rates = rates
    if cfg.run_type == "TechnicalProvisions":
        from avk.runs.technical_provisions import check_provisions

        check_provisions(report)
    if cfg.run_type == "USAnnuityReserves":
        from avk.runs.us_annuity_reserves import check_annuity_reserves

        check_annuity_reserves(report, base_root)
    if cfg.run_type == "USGAAP":
        from avk.runs.us_gaap_inputs import check_gaap

        report.gaap_groups = check_gaap(report, base_root)
    if cfg.run_type == "USReserves":
        from avk.runs.us_reserves import check_reserves

        check_reserves(report, base_root)
    if cfg.cases is None:
        return
    if any(
        child.scenarios is None
        or child.scenarios.measure != "deterministic"
        or len(child.scenarios.ids) != 1
        for child in products.values()
    ):
        raise ConfigError(
            "Cases require a deterministic valuation; "
            "supplied scenarios need a defined impact reduction"
        )
    for case in cases:
        try:
            if case.overrides:
                config, inputs = resolve_overrides(report, case.overrides, base_root)
                destination = Path(dump_inputs) / case.name if dump_inputs is not None else None
                resolved = _check_base(
                    config,
                    root=base_root,
                    dump_inputs=destination,
                    inputs=inputs,
                    shared=report,
                )
            else:
                resolved = report
            if resolved.products:
                prepared = replace(
                    resolved,
                    products={
                        code: _case_copy(case_report(child, case))
                        for code, child in resolved.products.items()
                    },
                    notes=list(resolved.notes),
                    findings=list(resolved.findings),
                    cases=(),
                    case_reports={},
                )
            else:
                prepared = _case_copy(case_report(resolved, case))
            with _carry_findings(prepared):
                check_decrements(prepared, case_parameters(case, months))
                if cfg.run_type == "IFRS17":
                    for child in (prepared.products or {cfg.products_to_run[0]: prepared}).values():
                        child.measurement = measurement_settings(child)
                        before = len(child.findings)
                        try:
                            child._ifrs_capital = _capital_report(
                                child, base_root, case, cfg.products_to_run
                            )
                        finally:
                            if child is not prepared:
                                prepared.findings.extend(child.findings[before:])
            for child in (prepared, *prepared.products.values()):
                child.findings[:] = [replace(item, case=case.name) for item in child.findings]
            report.case_reports[case.name] = prepared
        except AvkError as exc:
            raise ConfigError(
                f"{case.name}: {exc}",
                findings=[replace(item, case=case.name) for item in findings_of(exc)],
            ) from exc
    if stresses:
        base_products = report.products or {cfg.products_to_run[0]: report}
        for case in cases:
            resolved = report.case_reports[case.name]
            children = resolved.products or {cfg.products_to_run[0]: resolved}
            for code, child in children.items():
                base = base_products[code]
                assert child.points is not None and base.points is not None
                if not child.points.frame["Policy_Number"].equals(
                    base.points.frame["Policy_Number"]
                ):
                    raise ConfigError(
                        f"{case.name}: stress cases require the same ordered policy IDs"
                    )
    if rollforward_logical is not None:
        from avk.runs.ifrs17_rollforward_settings import check_rollforward

        report.rollforward_balances = check_rollforward(report, rollforward_logical)


def _case_copy(report: CheckReport) -> CheckReport:
    return replace(
        report, notes=list(report.notes), findings=list(report.findings), cases=(), case_reports={}
    )


def _write_dumps(
    report: CheckReport, destination: Path, base_root: Path, parameters: ProductParameters
) -> None:
    cfg, inputs, scenarios = report.config, report.inputs, report.scenarios
    assert scenarios is not None
    try:
        destination.mkdir(parents=True, exist_ok=True)
        for name, frame in report.dumps.items():
            frame.write_parquet(destination / f"{name}.parquet")
        for name, loaded in report.tables.items():
            pl.DataFrame(loaded.values).write_parquet(
                destination / f"table__{name.replace('/', '__')}.parquet"
            )
        for basis, context in report.contexts.items():
            pl.DataFrame(
                {"parameter": list(context.params), "value": list(context.params.values())},
                schema={"parameter": pl.String, "value": pl.Float64},  # typed even when empty
            ).write_parquet(destination / f"context__{basis}__params.parquet")
            for name, assumption in {**context.tables, **context.curves}.items():
                pl.DataFrame(assumption.table.values).write_parquet(
                    destination / f"context__{basis}__{name.replace('/', '__')}.parquet"
                )
        record: dict[str, Any] = {
            "configuration": cfg.model_dump(mode="json", by_alias=True),
            "resolved_root": str(base_root),
            "output_path": str((base_root / cfg.output_path).resolve()),
            "notes": report.notes,
            "parameters": dict(parameters.variables),
            "contexts": {
                basis: {
                    "tables": sorted(ctx.tables),
                    "curves": sorted(ctx.curves),
                    "params": dict(ctx.params),
                    "fields": sorted(ctx.manifest.fields),
                    "scen_vars": sorted(ctx.manifest.scen_vars),
                    "source_hashes": dict(ctx.source_hashes),
                }
                for basis, ctx in report.contexts.items()
            },
            "scenarios": {
                "ids": scenarios.ids,
                "weights": scenarios.weights.tolist(),
                "measure": scenarios.measure,
                "provenance": dict(scenarios.provenance),
            },
            "read_log": inputs.read_log,
            "inputs": {
                name: {
                    **inputs.location(name).model_dump(mode="json", by_alias=True),
                    "sha256": digest,
                }
                for name, digest in inputs.fingerprints.items()
            },
        }
        (destination / "config.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8"
        )
    except OSError as exc:
        raise OutputError(f"Cannot write input dump to {destination}: {exc}") from exc


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    message: str
    findings: tuple[Finding, ...] = ()


@dataclass(frozen=True)
class Diagnosis:
    """The verdict of the input gate as data."""

    ok: bool
    findings: tuple[Finding, ...]
    summaries: tuple[str, ...] = ()
    error: str | None = None

    def to_dict(self, *, reveal: bool = False) -> dict[str, Any]:
        counts = dict.fromkeys(("error", "warning", "info"), 0)
        for item in self.findings:
            counts[item.severity] += 1
        return {
            "schema_version": 1,
            "ok": self.ok,
            "error": self.error,
            "counts": counts,
            "summaries": list(self.summaries),
            "findings": [item.to_dict(reveal=reveal) for item in self.findings],
        }


def _report_findings(
    report: CheckReport, *, case: str | None = None, explained_by: tuple[Finding, ...] = ()
) -> Iterator[Finding]:
    """The report's findings, then its notes that no finding explains, then whatever its
    cases add: a case repeats nothing the base run already says."""
    yield from report.findings
    explained = {item.message for item in (*report.findings, *explained_by)}
    for note in report.notes:
        if note not in explained:
            yield Finding("info", note, "note", case=case)
    for child in report.products.values():
        for note in child.notes:
            if note not in explained and note not in report.notes:
                yield Finding(
                    "info", note, "note", product=child.config.products_to_run[0], case=case
                )
    if report.case_reports:
        base = {*report.findings, *_report_findings(replace(report, case_reports={}))}
        for name, prepared in report.case_reports.items():
            for item in _report_findings(prepared, case=name):
                if replace(item, case=None) not in base:
                    yield item


_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def _ordered(findings: Iterable[Finding]) -> tuple[Finding, ...]:
    return tuple(sorted(findings, key=lambda item: _SEVERITY_ORDER[item.severity]))


def _diagnose(
    config: str | Path | RunConfig,
    *,
    root: str | Path | None = None,
    locations: InputSpec | dict[str, Any] | None = None,
    dump_inputs: str | Path | None = None,
) -> tuple[Diagnosis, CheckReport | None, str | None]:
    """Keep the gate's legacy note list and exception text for preflight."""
    try:
        cfg = _gate_config(config)
        if locations is not None:
            inputs = (
                locations
                if isinstance(locations, InputSpec)
                else InputSpec.model_validate(locations)
            )
            cfg = cfg.model_copy(update={"inputs": inputs})
        report = check(cfg, root=root, dump_inputs=dump_inputs)
    except (AvkError, ValueError) as exc:
        findings = _ordered(findings_of(exc))
        return Diagnosis(False, findings, error=type(exc).__name__), None, str(exc)
    return Diagnosis(True, report.all_findings, report.product_summaries), report, None


def diagnose(
    config: str | Path | RunConfig,
    *,
    root: str | Path | None = None,
    locations: InputSpec | dict[str, Any] | None = None,
    dump_inputs: str | Path | None = None,
) -> Diagnosis:
    """Run the input gate of `check` and return its findings, whether it passes or not."""
    result, _, _ = _diagnose(config, root=root, locations=locations, dump_inputs=dump_inputs)
    return result


def preflight(
    config: str | Path | RunConfig, locations: InputSpec | dict[str, Any] | None = None
) -> list[Check]:
    """Run the same gate as check, returning presentation-ready checks rather than exiting."""
    result, report, message = _diagnose(config, locations=locations)
    if not result.ok:
        assert message is not None
        return [Check("inputs", False, message, result.findings)]
    assert report is not None
    by_message = {item.message: item for item in reversed(result.findings) if item.case is None}
    return [
        Check("inputs", True, "Input preparation passed"),
        *[Check("product", True, text) for text in result.summaries],
        *[Check("note", True, note, (by_message[note],)) for note in report.notes],
    ]
