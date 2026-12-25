"""Illustrative technical provisions: best estimate, reinsurance recoverables and a
cost-of-capital risk margin from projected capital, by declared group.

This run is an illustration on the shared measurement components, not a named
jurisdictional basis. It values the IFRS 17 measurement cashflows of the general-measurement
products at one current curve, projects each group's insurance-risk capital at every future
month from the stress set, and charges the cost of holding that capital. Every future
capital amount is projected; none is supplied. Market and counterparty risks are not
included. See docs/technical-provisions.md.
"""

import time
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.inputs.validation import Stage, row_finding
from avk.model.emit.common import BLOCK
from avk.model.kernel import Kernel
from avk.model.measures.stress import Array
from avk.model.measures.technical_provisions import (
    allocate,
    best_estimate,
    projected_capital,
    risk_margin,
)
from avk.outputs.names import with_column_names
from avk.outputs.sinks import CsvSink
from avk.products.registry import ProductFactory
from avk.runs.capital_settings import CapitalSettings, discount_curve
from avk.runs.cases import case_parameters
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.compile import product_ir, product_kernel
from avk.runs.context import RunContext, RunResult
from avk.runs.estimates import record_workload
from avk.runs.ifrs17 import _measurement_sources
from avk.runs.measurement import Declaration, declare, risk_capital
from avk.runs.registry import RunType
from avk.runs.stages import clocked, stage
from avk.runs.stress_capital import _blocks_per_call, _columns, _grids, _lower_batch
from avk.runs.valuation import kernel_label as _label
from avk.runtime.errors import ConfigError, Finding, OutputError

FRAMEWORK = "Technical provisions (illustrative)"
# General-measurement products whose IFRS 17 measurement cashflows the run values.
ELIGIBLE = (
    "TERM",
    "CREDIT_LIFE",
    "ACCIDENTAL_DEATH_RIDER",
    "DISABILITY_RIDER",
    "CRITICAL_ILLNESS_RIDER",
)
BE_PORTS = (
    "premiums",
    "claims",
    "acquisition",
    "maintenance",
    "claim_expense",
    "ri_premiums",
    "ri_recoveries",
)
ITEMS = (
    "gross_best_estimate",
    "reinsurance_recoverables",
    "risk_margin",
    "technical_provisions",
    "net_technical_provisions",
)
REQUIRED = {"Basis_Version", "Currency", "Current_Curve"}
OPTIONAL = {"Group_Field", "Capital_Pooling"}
POOLING = ("group", "pooled")
ALL, TOTAL, POOLED = "All", "Total", "Pooled"


@dataclass(frozen=True)
class ProvisionSettings:
    basis_version: str
    currency: str
    curve: str
    group_field: str | None
    pooling: str


def _refuse(findings: list[Finding]) -> ConfigError:
    return ConfigError("\n".join(item.message for item in findings), findings=findings)


def _setting(message: str, name: str, accepted: str, action: str) -> Finding:
    return Finding(
        "error",
        message,
        "provisions.settings",
        table="run file",
        column=name,
        accepted=accepted,
        action=action,
    )


def provision_settings(raw: Any) -> ProvisionSettings:
    """The run file's `Technical_Provisions` block; every wrong setting is reported at once."""
    keys = raw.keys() if isinstance(raw, dict) else set()
    missing, unknown = sorted(REQUIRED - keys), sorted(map(str, keys - REQUIRED - OPTIONAL))
    if missing or unknown:
        steps = [f"Add {', '.join(missing)}"] if missing else []
        steps += [f"Remove {', '.join(unknown)}"] if unknown else []
        raise _refuse(
            [
                _setting(
                    f"Technical_Provisions requires {sorted(REQUIRED)} and optionally "
                    f"{sorted(OPTIONAL)}",
                    "Technical_Provisions",
                    f"{', '.join(sorted(REQUIRED))}, optionally {', '.join(sorted(OPTIONAL))}",
                    ". ".join(steps),
                )
            ]
        )
    wrong = []
    for key in (*sorted(REQUIRED), *sorted(OPTIONAL & keys)):
        if not isinstance(raw[key], str) or not raw[key].strip():
            wrong.append(
                _setting(
                    f"Technical_Provisions.{key} must be nonempty text",
                    f"Technical_Provisions.{key}",
                    "nonempty text",
                    f"Give {key} a value, or remove it if it is optional",
                )
            )
        elif key == "Capital_Pooling" and raw[key] not in POOLING:
            wrong.append(
                _setting(
                    "Technical_Provisions.Capital_Pooling must be group or pooled",
                    "Technical_Provisions.Capital_Pooling",
                    "group or pooled",
                    "Use group for a margin per group, or pooled to diversify across groups",
                )
            )
    if wrong:
        raise _refuse(wrong)
    return ProvisionSettings(
        raw["Basis_Version"],
        raw["Currency"],
        raw["Current_Curve"],
        raw.get("Group_Field"),
        raw.get("Capital_Pooling", "group"),
    )


def check_provisions(report: CheckReport) -> ProvisionSettings:
    """Everything the run file or the policies can get wrong, before any projection."""
    settings = provision_settings(report.config.technical_provisions)
    products = report.products or {report.config.products_to_run[0]: report}
    refused = [
        Finding(
            "error",
            f"{FRAMEWORK} does not measure {code}; eligible products: {', '.join(ELIGIBLE)}",
            "capability.unsupported",
            product=code,
            accepted=", ".join(ELIGIBLE),
            action=f"Remove {code} from the run",
        )
        for code in products
        if code not in ELIGIBLE
    ]
    if refused:
        codes = ", ".join(str(item.product) for item in refused)
        raise ConfigError(
            f"{FRAMEWORK} does not measure {codes}; eligible products: {', '.join(ELIGIBLE)}",
            findings=refused,
        )
    capital = report.capital_settings
    problem = None
    if capital is None:
        problem = (
            "TechnicalProvisions requires Stress_Set Correlation and Settings",
            "Stress_Set",
            "a stress set with Correlation and Settings",
            "Add both blocks to the stress set",
        )
    elif capital.modules:
        problem = (
            "TechnicalProvisions does not support stress modules",
            "Stress_Set",
            "risks without Module and Module_Rule",
            "Remove the modules from the stress set",
        )
    elif capital.curve != settings.curve:
        problem = (
            "Stress_Set Settings.Discount_Curve must equal Technical_Provisions.Current_Curve",
            "Technical_Provisions.Current_Curve",
            capital.curve,
            "Name the same curve in both places",
        )
    if problem is not None:
        raise _refuse([_setting(*problem)])
    for code, child in products.items():
        factory = run_factory(child.config)
        if factory.measurement_model != "GMM" or factory.measurement_keys():
            raise ConfigError(f"{FRAMEWORK} does not measure {code}")
    groups = [item for child in products.values() for item in _group_findings(child, settings)]
    if groups:
        raise _refuse(groups)
    return settings


def _group_findings(child: CheckReport, settings: ProvisionSettings) -> list[Finding]:
    """Why `Group_Field` cannot split this product's policies; none when it can."""
    name = settings.group_field
    if name is None:
        return []
    assert child.points is not None
    frame, code = child.points.frame, child.config.products_to_run[0]
    if name not in frame.columns:
        text = [
            column
            for column, dtype in frame.schema.items()
            if dtype == pl.String
            and column not in ("Policy_Number", "Policy Number", "Policy ID", "Product_Code")
        ]
        available = ", ".join(text[:10]) or "none"
        message = f"Technical_Provisions.Group_Field: no policy column {name}"
        found = _setting(
            message,
            "Technical_Provisions.Group_Field",
            "a column of the policy table",
            f"Name a policy column (text columns of {code}: {available}) or remove Group_Field",
        )
        return [replace(found, code="provisions.group", product=code)]
    column = frame[name].cast(pl.String)
    blank = column.is_null() | (column.str.strip_chars() == "").fill_null(True)
    if not blank.any():
        return []
    return [
        row_finding(
            "error",
            "provisions.group",
            "Technical_Provisions: every policy needs a group",
            frame,
            blank,
            table=run_factory(child.config).policy_table,
            column=name,
            accepted="a nonblank group name",
            action=f"Fill {name} for every policy, or group by another column",
            stage=Stage.BASIS,
            identifier="Policy_Number",
            product=code,
        )
    ]


def _group_labels(child: CheckReport, code: str, name: str | None) -> npt.NDArray[Any]:
    """Each policy's group, checked by `check_provisions`; the product without a field."""
    assert child.points is not None
    if name is None:
        return np.full(child.points.frame.height, code, dtype=object)
    return child.points.frame[name].cast(pl.String).to_numpy()


@dataclass
class _Group:
    """One group's projected requirements and valuation-date best estimates."""

    product: str
    name: str
    risks: dict[str, Array]
    premiums: Array
    bel: Array
    gross: float = 0.0
    recoverables: float = 0.0
    policies: int = 0
    capital: dict[str, Array] = field(default_factory=dict)


def _kernel(factory: ProductFactory, device: str) -> Kernel:
    """The product's kernel restricted to the capital sources and best-estimate cashflows,
    which agree bit for bit with the whole kernel's columns."""
    definition = factory.definition()
    computed = {q.key for q in product_ir(definition).quantities if q.kind != "binding"}
    sources = _measurement_sources(factory, computed)
    wanted = [*factory.capital_sources().values(), *(sources[port] for port in BE_PORTS)]
    roots = set()
    for column, basis in wanted:
        for key in ((column, basis), (column, None)):
            if key in computed:
                roots.add(key)
                break
    return product_kernel(definition, device=device, outputs=roots)


class TechnicalProvisions(RunType):
    name = "TechnicalProvisions"
    # The stress-capital run parameters: the projected capital is the stress-capital run's.
    parameters = MappingProxyType({"mask_step0_reserve": 0.0})

    def execute(self, ctx: RunContext) -> RunResult:
        try:
            with clocked() as clock:
                result = self._execute(ctx)
            return replace(result, timings={**result.timings, **clock.timings()})
        except OSError as exc:
            raise OutputError(f"Cannot write technical provisions: {exc}") from exc

    def _execute(self, ctx: RunContext) -> RunResult:
        begun = time.perf_counter()
        provision_settings(ctx.config.technical_provisions)  # before any input is read
        with stage("validation"):
            report = check(ctx.config, root=ctx.root, dump_inputs=ctx.diagnostics)
            settings = check_provisions(report)
        record_workload(report)
        products = report.products or {ctx.config.products_to_run[0]: report}
        first = next(iter(products.values()))
        assert first.scenarios is not None
        declare(
            Declaration(
                FRAMEWORK,
                ELIGIBLE,
                ("Product", settings.group_field or "Product"),
                settings.currency,
                ctx.config.valuation_date,
                first.scenarios.ids,
                settings.basis_version,
            ),
            products,
        )
        capital = report.capital_settings
        assert capital is not None  # `check_provisions`
        rates = discount_curve(first, settings.curve)
        groups: dict[tuple[str, str], _Group] = {}
        kernels = {}
        for code, child in products.items():
            kernels[code] = _kernel(run_factory(child.config), child.config.device)
            self._product(report, child, code, kernels[code], settings, capital, rates, groups)
        with stage("measurement"):
            tables = self._tables(ctx, settings, capital, rates, groups)
        with stage("writing"):
            sink = CsvSink(ctx.output)
            files = tuple(sink.write_table(stem, frame) for stem, frame in tables.items())
        return RunResult(
            self.name,
            files,
            {code: kernel.identity for code, kernel in kernels.items()},
            {"total": time.perf_counter() - begun},
            tuple(report.notes),
            ctx.diagnostics,
            cache_hits={code: kernel.cache_hit for code, kernel in kernels.items()},
        )

    def _product(
        self,
        report: CheckReport,
        child: CheckReport,
        code: str,
        kernel: Kernel,
        settings: ProvisionSettings,
        capital: CapitalSettings,
        rates: Array,
        groups: dict[tuple[str, str], _Group],
    ) -> None:
        assert child.points is not None and child.scenarios is not None
        months, policies = child.config.projection_term * 12, child.points.frame.height
        factory = run_factory(child.config)
        sources = _measurement_sources(factory, kernel.layout.keys)
        names = {
            **_columns(kernel, factory, True),
            **{f"be:{port}": _label(kernel, *sources[port]) for port in BE_PORTS},
        }
        labels = _group_labels(child, code, settings.group_field)
        base_parameters = {**self.parameters, **case_parameters(None, months)}
        revaluations = {}
        for stress, case in zip(report.stresses, report.cases, strict=True):
            if stress.method == "revaluation":
                stressed = report.case_reports[case.name]
                stressed = stressed.products[code] if stressed.products else stressed
                revaluations[case.name] = (
                    stressed,
                    {**self.parameters, **case_parameters(case, months)},
                )
        chunk = BLOCK * _blocks_per_call(len(names) + len(revaluations), months)
        start = stop = 0
        chunk_grid: dict[str, Array] = {}
        chunk_shocked: dict[str, Array] = {}
        for lo in range(0, policies, BLOCK):
            hi = min(lo + BLOCK, policies)
            if lo >= stop:
                start, stop = lo, min(lo + chunk, policies)
                chunk_grid = _grids(
                    kernel,
                    _lower_batch(child, kernel, base_parameters, start, stop),
                    names,
                    batch_size=child.config.batch_size,
                )
                chunk_shocked = {
                    name: _grids(
                        kernel,
                        _lower_batch(stressed, kernel, parameters, start, stop),
                        {"bel_pp": names["bel_pp"]},
                        batch_size=child.config.batch_size,
                    )["bel_pp"]
                    for name, (stressed, parameters) in revaluations.items()
                }
            rows = slice(lo - start, hi - start)
            grid = {name: values[rows] for name, values in chunk_grid.items()}
            with stage("measurement"):
                inforce = grid["lives_end"]
                if factory.made_from.endswith("_RIDER"):
                    inforce = inforce + grid["maturities"] + grid.get("claim_stock", 0.0)
                risks = risk_capital(
                    report.stresses,
                    report.cases,
                    grid,
                    grid["bel_pp"],
                    inforce,
                    {name: chunk_shocked[name][rows] for name in revaluations},
                )
                be = best_estimate({port: grid[f"be:{port}"] for port in BE_PORTS}, rates)
                bel = -grid["bel"] if factory.capital_bel_sign == -1 else grid["bel"]
                block = labels[lo:hi]
                # Groups accumulate in first-seen order, one logical block at a time.
                for value in dict.fromkeys(block.tolist()):
                    mask = block == value
                    group = groups.setdefault(
                        (code, value),
                        _Group(
                            code,
                            value,
                            {label: np.zeros(months) for label in capital.labels},
                            np.zeros(months),
                            np.zeros(months),
                        ),
                    )
                    for label in capital.labels:
                        group.risks[label] = group.risks[label] + np.nansum(
                            risks[label][mask], axis=0
                        )
                    group.premiums = group.premiums + np.nansum(
                        grid["premium_income"][mask], axis=0
                    )
                    group.bel = group.bel + np.nansum(bel[mask], axis=0)
                    group.gross += float(np.sum(be["gross_best_estimate"][mask, 0]))
                    group.recoverables += float(np.sum(be["reinsurance_recoverables"][mask, 0]))
                    group.policies += int(mask.sum())

    @staticmethod
    def _tables(
        ctx: RunContext,
        settings: ProvisionSettings,
        capital: CapitalSettings,
        rates: Array,
        groups: dict[tuple[str, str], _Group],
    ) -> dict[str, pl.DataFrame]:
        months = len(rates)

        def measure(risks: dict[str, Array], premiums: Array, bel: Array) -> dict[str, Array]:
            values = projected_capital(
                np.stack([risks[label] for label in capital.labels], axis=-1),
                capital.correlation,
                capital.floor,
                premiums,
                bel,
                capital.premium_charge,
                capital.bel_charge,
            )
            values.update(risk_margin(values["total"], rates, capital.rate, capital.loading))
            return values

        ordered = list(groups.values())
        for group in ordered:
            group.capital = measure(group.risks, group.premiums, group.bel)
        pooled_risks = {
            label: np.sum([g.risks[label] for g in ordered], axis=0) for label in capital.labels
        }
        pooled = measure(
            pooled_risks,
            np.sum([g.premiums for g in ordered], axis=0),
            np.sum([g.bel for g in ordered], axis=0),
        )
        standalone = np.array([g.capital["risk_margin"][0] for g in ordered])
        allocated = allocate(float(pooled["risk_margin"][0]), standalone)
        margins = standalone if settings.pooling == "group" else allocated
        header = {
            "Basis_Version": settings.basis_version,
            "Currency": settings.currency,
            "As_Of": ctx.config.valuation_date.isoformat(),
            "Capital_Pooling": settings.pooling,
        }
        rows: list[dict[str, Any]] = []
        for (product, name, policies, gross, recoverables), margin in zip(
            (
                *((g.product, g.name, g.policies, g.gross, g.recoverables) for g in ordered),
                (
                    ALL,
                    TOTAL,
                    sum(g.policies for g in ordered),
                    sum(g.gross for g in ordered),
                    sum(g.recoverables for g in ordered),
                ),
            ),
            (*margins.tolist(), float(margins.sum())),
            strict=True,
        ):
            provisions = gross + margin
            amounts = (gross, recoverables, margin, provisions, provisions - recoverables)
            rows.extend(
                {
                    **header,
                    "Product": product,
                    "Group": name,
                    "Policies": policies,
                    "Item": item,
                    "Amount": amount,
                }
                for item, amount in zip(ITEMS, amounts, strict=True)
            )
        capital_frames = []
        for product, name, risks, values in (
            *((g.product, g.name, g.risks, g.capital) for g in ordered),
            (ALL, POOLED, pooled_risks, pooled),
        ):
            capital_frames.append(
                pl.DataFrame(
                    {
                        "Product": [product] * months,
                        "Group": [name] * months,
                        "Projection_Step": np.arange(months),
                        "Capital_Source": ["projected"] * months,
                        **{f"capital_{label}": risks[label] for label in capital.labels},
                        **values,
                    }
                )
            )
        diversification = pl.DataFrame(
            {
                "Product": [*(g.product for g in ordered), ALL],
                "Group": [*(g.name for g in ordered), TOTAL],
                "standalone_risk_margin": [*standalone.tolist(), float(standalone.sum())],
                "pooled_risk_margin": [*allocated.tolist(), float(pooled["risk_margin"][0])],
            }
        ).with_columns(
            (pl.col("standalone_risk_margin") - pl.col("pooled_risk_margin")).alias(
                "diversification_benefit"
            )
        )
        return {
            name: with_column_names(frame)
            for name, frame in (
                ("technical_provisions", pl.DataFrame(rows)),
                ("technical_provisions_capital", pl.concat(capital_frames)),
                ("technical_provisions_diversification", diversification),
            )
        }
