"""Run support without reading a book or compiling a kernel."""

from collections.abc import Sequence
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from avk.outputs.names import SOLVENCY_BALANCE, SOLVENCY_MOVEMENT, column_name, output_name
from avk.products.capabilities import RUN_MODES, require_supported, run_mode
from avk.products.participating import preparation as participating
from avk.products.registry import ProductFactory, ProductRegistry
from avk.products.unit_linked import preparation as unit_linked
from avk.products.us_universal_life.factory import TaxBenefitFactory
from avk.runs import us_gaap_settings as gaap
from avk.runs.build import build_identity
from avk.runs.check import output_factory
from avk.runs.compile import DEVICES, product_ir
from avk.runs.config import RUN_TYPES, RunConfig
from avk.runs.ifrs17 import GROUP_KEYS, PORTS
from avk.runs.ifrs17_rollforward_settings import BALANCES, KEYS, NB_PERIOD
from avk.runs.solvency_ii import NAME as S2
from avk.runs.solvency_ii import OUTPUTS as S2_OUTPUTS
from avk.runs.solvency_ii_cashflows import CASHFLOWS
from avk.runs.stress_capital import METRICS
from avk.runs.technical_provisions import ELIGIBLE, FRAMEWORK
from avk.runtime.errors import ConfigError, Finding

TP = "TechnicalProvisions"
US = "USReserves"
US_ANNUITY = "USAnnuityReserves"
ROLL = "IFRS17 roll-forward"
# compile.product_kernel refuses GPU before compilation.
DEVICE_ERRORS = {"gpu": "GPU execution is not available in this release"}
PREPARATION = {"UNIT_LINKED": unit_linked, "PARTICIPATING": participating}


@dataclass(frozen=True)
class Support:
    """Whether one combination is supported, and why not."""

    product: str
    run_type: str
    mode: str
    basis: str | None
    device: str
    output: str | None
    supported: bool
    reasons: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()


def _restrictions(factory: ProductFactory) -> list[str]:
    code = factory.made_from
    limits = ["No currency conversion is performed."]
    if factory.code in ELIGIBLE:
        limits.append("Technical provisions are illustrative.")
    if code == "TERM":
        limits.append("Every policy is projected as in force and premium-paying.")
    if code == "CREDIT_LIFE":
        limits.append("A mortality shock leaves the prescribed flat direct rate unchanged.")
    if code in ELIGIBLE or code in (
        "IMMEDIATE_ANNUITY",
        "DEFERRED_ANNUITY",
        "NONPAR_SAVINGS",
        "UNIVERSAL_LIFE",
        "US_UNIVERSAL_LIFE",
    ):
        limits.append("Entry age must meet table minima even for in-force policies.")
    if factory.capabilities and factory.capabilities.note:
        limits.append(factory.capabilities.note)
    return limits


def _conditions(factory: ProductFactory, mode: str, output: str | None) -> list[str]:
    code = factory.code
    conditions = ["The projection horizon must pass the product's runoff check."]
    if (
        not factory.capabilities
        and factory.code not in ELIGIBLE
        and factory.made_from not in PREPARATION
    ):
        conditions.append("the product declares no capabilities; its own checks apply")
    if mode == "Cases":
        conditions.append("Cases require one deterministic path and a Cases list or CSV.")

    if mode in ("IFRS17", ROLL, TP, S2, "StressCapital"):
        conditions.append("A single scenario path is required.")
    if mode in ("IFRS17", ROLL):
        conditions.append("Use deterministic curves and supply IFRS17 settings.")
    if mode == ROLL:
        conditions.append("Supply Opening and Opening_Balances without additional Cases.")
    if mode in ("StressCapital", TP):
        conditions.append("Supply Stress_Set without Cases.")
    if mode == TP:
        conditions.append("Provide capital settings and valid Technical_Provisions settings.")
    if mode == "USGAAP":
        conditions.append(
            "Supply US_GAAP settings without Cases or market risk benefits."
            if code in gaap.ACCOUNTS
            else "Supply US_GAAP settings and one deterministic path, without Cases."
        )
        if code == gaap.UL:
            conditions.append("Leave out US_7702. US GAAP cannot project the higher death benefit.")
        if output == gaap.MOVEMENT:
            conditions.append("Supply Opening_Folder and monthly Actuals.")
    if code == gaap.UL and output in ("TAX_FACTOR", "TAX_BENEFIT_RAISED"):
        conditions.append("Enable US_7702 for the minimum death benefit. Leave Aggregate_Only off.")
    if mode == US:
        conditions.append("Supply US_Reserves settings and one interest path, without Cases.")
    if mode == US_ANNUITY:
        conditions.append("Supply US_Annuity_Reserves settings, without Cases.")
    if mode == S2:
        conditions.append("Supply Solvency_II settings with a published curve.")
        if output in (SOLVENCY_BALANCE, SOLVENCY_MOVEMENT):
            conditions.append("Supply Capital and Balance_Sheet.")
        if output == "solvency_ii_paths":
            conditions.append(
                "Supply Guarantees and name the share class in Participating_Shares."
                if factory.made_from == "PARTICIPATING"
                else "Supply Guarantees with universal life, unit-linked or participating policies."
            )
        if output == SOLVENCY_MOVEMENT:
            conditions.append("Supply Opening_Run with an earlier SolvencyII run file.")
    if output == "LIABILITY_BASE":
        conditions.append("Supply stress capital modules.")
    if output in METRICS.values():
        conditions.append("Supply stress capital settings.")
    if output == "scenario_summary":
        conditions.append("Supply at least two scenarios.")
    if output in ("seriatim", "policy_month") and mode in ("Valuation", "Cases"):
        conditions.append("Leave Aggregate_Only off.")
    if output == "policy_month" or (mode == S2 and output in ("seriatim", "Policy_Number")):
        conditions.append("Set Output_seriatim_cf_flag to 1.")
    if output in ("policy_capital", "Nonfinancial_Capital", "Nonhedgeable_Capital"):
        conditions.append("Use one product with nonfinancial and nonhedgeable scopes.")
    return conditions


def _measurement_columns(factory: ProductFactory, mode: str) -> list[str]:
    """IFRS17 writes the measurement grids monthly and at time zero per policy."""
    grids = [
        "premiums",
        "claims",
        "acquisition",
        "maintenance",
        "claim_expense",
        "coverage_units",
        "ri_premiums",
        "ri_recoveries",
        "fulfilment_cashflow",
        "ri_cashflow",
        *(
            f"{key}_{rate}"
            for key in ("bel", "ra", "ri_bel", "ri_ra")
            for rate in ("current", "locked")
        ),
        *(
            f"pv_{key}"
            for key in (
                "claims",
                "premiums",
                "acquisition",
                "maintenance",
                "recoveries",
                "coverage_units",
            )
        ),
    ]
    ports = factory.measurement_keys() or PORTS.get(factory.measurement_model, {})
    grids.extend(k for k in ("claims_start", "csm_accretion_rate") if k in ports)
    if "underlying_items" in ports:
        grids.extend(("underlying_items", "entity_share", "variable_fee"))
    names = [
        *GROUP_KEYS,
        "policies",
        "coverage_units_total",
        *grids,
        *(output_name("IFRS17", k) for k in grids),
    ]
    # model.measures.ifrs17.recognition supplies these policy and group amounts.
    names.extend(
        (
            "recognition_bel",
            "recognition_ra",
            "recognition_fcf",
            "csm_at_recognition",
            "loss_component",
            "csm_interest",
            "ri_csm_at_recognition",
            "loss_recovery_component",
            "ri_csm_interest",
        )
    )
    if mode == ROLL:
        names.extend(
            (
                *KEYS,
                *NB_PERIOD,
                "provided_coverage_units",
                "future_coverage_units",
                "release_fraction",
                "released_outflows",
                "future_outflows",
                "loss_release_fraction",
            )
        )
        # model.measures.ifrs17_rollforward.save writes each balance at each stage.
        stages = (
            "opening",
            "new_business",
            "interest",
            "experience",
            "assumptions",
            "release",
            "closing",
        )
        names.extend(f"{balance}_{stage}" for stage in stages for balance in BALANCES)
    return names


def _outputs(factory: ProductFactory, run_type: str, mode: str) -> list[str]:
    code = factory.code
    if mode == TP:
        # TechnicalProvisions writes item names as rows.
        return [
            "aggregate",
            "Basis_Version",
            "Currency",
            "As_Of",
            "Capital_Pooling",
            "Product",
            "Group",
            "POLICIES",
            "Item",
            "AMOUNT",
            "Projection_Step",
            "Capital_Source",
            "UNDIVERSIFIED",
            "DIVERSIFIED",
            "COMBINED",
            "OPERATIONAL",
            "TOTAL",
            "COST_OF_CAPITAL",
            "RISK_MARGIN",
            "STANDALONE_RISK_MARGIN",
            "POOLED_RISK_MARGIN",
            "DIVERSIFICATION_BENEFIT",
        ]
    if mode == "USGAAP":
        snapshot = f"{code}_us_gaap_policies"
        if code in gaap.ACCOUNTS:
            names = [
                gaap.CLOSING,
                gaap.MOVEMENT,
                *gaap.KEY,
                "Date",
                "Policies",
                "Paths",
                *gaap.account_balances(code),
                "Note",
                "Balance",
                *gaap.STEPS,
                *gaap.ACCOUNT_STEPS,
                snapshot,
            ]
            if code == gaap.UL:
                names.extend(("AccE", "AccA", "PVE", "PVA", "Benefit_Ratio", "Margin_Included"))
            return names
        return [*gaap.OUTPUTS, snapshot]
    if mode == S2:
        return [*S2_OUTPUTS, SOLVENCY_BALANCE, SOLVENCY_MOVEMENT]
    if mode == "StressCapital":
        names = [
            "aggregate",
            "seriatim",
            "Projection_Step",
            "Policy_Number",
            "LIABILITY_BASE",
            *METRICS.values(),
        ]
        if factory.policy_capital_output:
            names.extend(("policy_capital", "Nonfinancial_Capital", "Nonhedgeable_Capital"))
        return names
    if run_type == "IFRS17":
        factory = output_factory(code, run_type)
    elif code == gaap.UL:
        # Include optional columns here. Only a run with US_7702 writes them.
        factory = TaxBenefitFactory(None, None)
    schema = factory.output_schema(run_type)
    names = ["aggregate", "policy_month"]
    if schema.seriatim or run_type == "IFRS17":
        names.append("seriatim")
    if mode == "Valuation":
        names.append("scenario_summary")
    if mode in (US, US_ANNUITY):
        names.extend(("Product", "Item", "Amount", "Note", "Minimum_Reserve"))
        names.extend(("Scenario", "Scenario_Reserve"))
    if mode == US_ANNUITY:
        names.append("Rule")
    if mode == "Cases":
        names.extend(("Product", "Case"))
        for metric in map(column_name, factory.case_impact_metrics):
            names.extend((metric, f"{metric}_CHANGE", f"{metric}_CHANGE_PCT"))
    if run_type == "IFRS17":
        names.extend(map(column_name, _measurement_columns(factory, mode)))
    names.extend(e[0] for e in (*schema.keys, *schema.entries))
    names.extend(e[0] for e in schema.seriatim)
    return list(dict.fromkeys(names))


def _bases(factory: ProductFactory, mode: str, bases: tuple[str, ...]) -> tuple[str, ...]:
    if mode == S2:
        return (CASHFLOWS[factory.made_from].basis,)
    if factory.capabilities:
        return factory.capabilities.modes.get(mode, ())
    if mode == "StressCapital":
        sources = factory.capital_sources()
    elif mode in (TP, "IFRS17", ROLL):
        sources = factory.measurement_keys() or PORTS.get(factory.measurement_model, {})
    else:
        return bases
    used = {basis for _, basis in sources.values()}
    return tuple(b for b in bases if b in used)


def _device_errors(device: str) -> list[str]:
    if device not in DEVICES:
        return [f"Unknown device {device}; use {', '.join(DEVICES)}"]
    return [DEVICE_ERRORS[device]] if device in DEVICE_ERRORS else []


def _check_mode(factory: ProductFactory, request: SimpleNamespace, mode: str) -> None:
    code = factory.code
    if mode == S2:
        # The run values the cashflows of a Valuation, which every product supports.
        if factory.made_from not in CASHFLOWS:
            raise ConfigError(
                f"{S2} does not know the cashflows of {code}; it values {', '.join(CASHFLOWS)} "
                "and products made from them"
            )
        return
    require_supported(code, factory.capabilities, request)
    if mode == TP and code not in ELIGIBLE:
        raise ConfigError(
            f"{FRAMEWORK} does not measure {code}; eligible products: {', '.join(ELIGIBLE)}"
        )
    if mode == "USGAAP" and code not in gaap.ELIGIBLE:
        raise ConfigError(
            f"USGAAP does not value {code}; use a built-in product: {', '.join(gaap.ELIGIBLE)}"
        )
    for named, wanted in (
        (US, "life product"),
        (US_ANNUITY, "annuity"),
        ("USGAAP", "level term, whole life, universal life, fixed or income annuity"),
    ):
        if mode == named and not (factory.capabilities and factory.capabilities.supports(named)):
            raise ConfigError(f"{named} does not value {code}: use a United States {wanted}")
    if factory.made_from in PREPARATION:
        PREPARATION[factory.made_from].require_run_type(request.run_type)
    if mode == "Cases":
        schema = factory.output_schema(request.run_type)
        labels = {name for name, _, _ in schema.entries}
        for metric in map(column_name, factory.case_impact_metrics):
            if metric not in labels:
                raise ConfigError(
                    f"{code} does not support Cases: its results have no impact measure {metric}; "
                    "run a separate Valuation with the changed input"
                )


def support(
    product: str,
    run_type: str = "Valuation",
    *,
    cases: bool = False,
    roll_forward: bool = False,
    basis: str | None = None,
    device: str = "cpu",
    output: str | None = None,
) -> Support:
    """Answer a run question before policy data are available."""
    return _answer(
        ProductRegistry.default(), product, run_type, cases, roll_forward, basis, device, output
    )


def _answer(
    registry: ProductRegistry,
    product: str,
    run_type: str,
    cases: bool,
    roll_forward: bool,
    basis: str | None = None,
    device: str = "cpu",
    output: str | None = None,
) -> Support:
    request = SimpleNamespace(
        run_type=run_type,
        cases=True if cases else None,
        ifrs17={"Roll_Forward": {}} if roll_forward else None,
    )
    mode = run_mode(request)
    reasons = []
    conditions = []
    if product not in registry.codes():
        reasons.append(f"Unknown product code: {product}; use {', '.join(registry.codes())}")
    if run_type not in RUN_TYPES:
        reasons.append(f"Run_Type must be one of {', '.join(RUN_TYPES)}")
    if not reasons:
        factory = registry.for_code(product)
        try:
            _check_mode(factory, request, mode)
        except ConfigError as exc:
            reasons.append(str(exc))
        if roll_forward and (run_type != "IFRS17" or cases):
            reasons.append("IFRS17 roll-forward requires IFRS17 without additional Cases")
        if cases and run_type in (S2, "USGAAP"):
            reasons.append(f"{run_type} cannot also supply Cases")
        if cases and run_type in ("StressCapital", TP):
            reasons.append(f"{run_type} needs Stress_Set and cannot also supply Cases")
        if not reasons and basis is not None:
            valid = _bases(factory, mode, product_ir(factory.definition()).bases)
            if basis not in valid:
                reasons.append(f"Unknown basis {basis} for {mode}; use {', '.join(valid)}")
        if not reasons and output is not None:
            outputs = _outputs(factory, run_type, mode)
            if output not in outputs and column_name(output) in outputs:
                output = column_name(output)
            if output not in outputs:
                reasons.append(f"Unknown output {output} for {mode}; use {', '.join(outputs)}")
        conditions = _conditions(factory, mode, output)
    reasons.extend(_device_errors(device))
    return Support(
        product,
        run_type,
        mode,
        basis,
        device,
        output,
        not reasons,
        tuple(reasons),
        tuple(conditions) if not reasons else (),
    )


def config_support(config: RunConfig) -> tuple[Support, ...]:
    """Report each product in run-file order."""
    registry = ProductRegistry.default()
    output = "seriatim"
    if config.run_type == "USGAAP":
        output = gaap.CLOSING
    elif config.run_type in (TP, S2) or (
        config.output_request and config.output_request.aggregate_only
    ):
        output = "aggregate"
    elif config.output_seriatim_cf_flag and config.run_type != "StressCapital":
        output = "policy_month"
    if config.scenario_summary is not None:
        output = "scenario_summary"
    return tuple(
        _answer(
            registry,
            code,
            config.run_type,
            cases=config.cases is not None,
            roll_forward=run_mode(config) == ROLL,
            device=config.device,
            output=output,
        )
        for code in config.products_to_run
    )


def require_support(config: RunConfig) -> None:
    findings = [
        Finding("error", "; ".join(a.reasons), "capability.unsupported", product=a.product)
        for a in config_support(config)
        if not a.supported
    ]
    if findings:
        raise ConfigError("; ".join(f.message for f in findings), findings=findings)


def _product(registry: ProductRegistry, code: str) -> dict[str, Any]:
    factory = registry.for_code(code)
    bases = product_ir(factory.definition()).bases
    modes = {}
    for mode in (*RUN_MODES, TP, US, S2, US_ANNUITY, "USGAAP"):
        run_type = {"Cases": "Valuation", ROLL: "IFRS17"}.get(mode, mode)
        answer = _answer(registry, code, run_type, cases=mode == "Cases", roll_forward=mode == ROLL)
        modes[mode] = dict(
            supported=answer.supported,
            bases=list(_bases(factory, mode, bases)) if answer.supported else [],
            reasons=list(answer.reasons),
            conditions=list(answer.conditions),
            outputs=_outputs(factory, run_type, mode) if answer.supported else [],
        )
    return dict(
        code=code,
        label=code.replace("_", " ").title(),
        measurement_model=factory.measurement_model,
        bases=list(bases),
        time_step="month",
        supported_shocks=sorted(factory.usable_shocks),
        policy_table=factory.policy_table,
        companion_tables=[*factory.companion_tables, *factory.optional_companion_tables],
        modes=modes,
        devices=_devices(),
        restrictions=_restrictions(factory),
    )


def _devices() -> dict[str, Any]:
    return {d: dict(supported=not _device_errors(d), reasons=_device_errors(d)) for d in DEVICES}


def capability_manifest(products: Sequence[str] = ()) -> dict[str, Any]:
    """Describe the installed products and engine build."""
    registry = ProductRegistry.default()
    return dict(
        schema_version=1,
        build=build_identity(),
        devices=_devices(),
        run_types=list(RUN_TYPES),
        products=[_product(registry, c) for c in products or registry.codes()],
    )
