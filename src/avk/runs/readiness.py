"""The kernels one run file will use, and whether this computer already holds them compiled.

Run types read different columns, so they compile different kernels of one product: building
every registered product does not prepare an IFRS 17 or a capital run. `run_kernels` lists a
run file's own kernels, or builds them ahead of time. It reads no policies or assumptions.
"""

from dataclasses import replace
from pathlib import Path

from avk.products.registry import ProductFactory
from avk.runs.check import run_factory
from avk.runs.compile import Depth, KernelInfo, kernel_info, product_ir, read_columns
from avk.runs.config import RunConfig, load_run_config
from avk.runtime.errors import ConfigError


def _outputs(
    config: RunConfig, factory: ProductFactory, diagnostics: bool
) -> frozenset[tuple[str, str | None]] | None:
    """The columns the run type restricts its kernel to, or None for the whole kernel."""
    run_type = config.run_type
    if run_type in ("Valuation", "Sensitivities", "USReserves"):
        return None
    if run_type == "StressCapital":
        if diagnostics:
            return None
        return read_columns(factory.definition(), factory.capital_sources().values())
    if run_type == "IFRS17":
        from avk.runs.ifrs17 import measurement_outputs

        whole = diagnostics or bool(config.output_seriatim_cf_flag)
        return None if whole else measurement_outputs(factory)
    if run_type == "TechnicalProvisions":
        from avk.runs.ifrs17 import _measurement_sources
        from avk.runs.technical_provisions import BE_PORTS

        definition = factory.definition()
        computed = [q.key for q in product_ir(definition).quantities if q.kind != "binding"]
        sources = _measurement_sources(factory, computed)
        wanted = (*factory.capital_sources().values(), *(sources[port] for port in BE_PORTS))
        return read_columns(definition, wanted)
    raise ConfigError(f"Run type {run_type} does not say which kernels it uses")


def run_kernels(
    config: str | Path | RunConfig,
    *,
    build: bool = False,
    diagnostics: bool = False,
    root: str | Path | None = None,
) -> list[KernelInfo]:
    """Each product's kernel for this run file, in the run's order.

    Listed, `compiled` says whether the run would load it rather than compile it. With
    `build`, each is compiled now unless it already is, so the run itself only loads it.
    `diagnostics` asks for a run with a diagnostics folder, which may use a wider kernel.
    """
    settings = config if isinstance(config, RunConfig) else load_run_config(config)
    if settings.run_type == "USGAAP":
        from avk.runs.capabilities import require_support

        require_support(settings)
    depth: Depth = "build" if build else "list"
    found = []
    outputs: frozenset[tuple[str, str | None]] | None
    for code in settings.products_to_run:
        factory = run_factory(settings.model_copy(update={"products_to_run": (code,)}))
        if settings.run_type == "USAnnuityReserves":
            from avk.runs.us_annuity_reserves import reserve_kernels

            # Two for each product. The run record names the second.
            for definition, device, columns in reserve_kernels(factory, settings.device):
                found.append(kernel_info(definition, device, depth, columns))
            continue
        if settings.run_type == "USGAAP":
            from avk.runs.us_gaap import gaap_kernel

            definition, device, columns = gaap_kernel(factory, settings.device)
            found.append(kernel_info(definition, device, depth, columns))
            continue
        if settings.solvency_ii is not None:
            from avk.runs.solvency_ii import kernel_spec

            definition, outputs = kernel_spec(
                factory, capital=settings.solvency_ii.capital is not None
            )
        else:
            definition = factory.definition()
            outputs = _outputs(settings, factory, diagnostics)
        found.append(kernel_info(definition, settings.device, depth, outputs))
    if settings.solvency_ii is not None:
        from avk.runs.solvency_ii import opening_config

        opening = opening_config(settings, Path(root or settings.root_folder or Path.cwd()))
        if opening is not None:
            found.extend(
                replace(info, code=f"Opening_Run/{info.code}")
                for info in run_kernels(opening, build=build, diagnostics=diagnostics)
            )
    return found
