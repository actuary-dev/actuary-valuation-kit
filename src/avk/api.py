"""Public library entry points; may use orchestration and runtime, never the UI."""

from collections.abc import Sequence
from importlib.metadata import version as distribution_version
from pathlib import Path
from typing import Any

from avk.demo.generate import PRODUCTS as DEMO_PRODUCTS
from avk.demo.generate import generate as _generate_demo
from avk.products.participating.scenario_report import par_supportability as par_supportability
from avk.replication import Replica as Replica
from avk.replication import VerifyReport as VerifyReport
from avk.replication import replicate as replicate
from avk.replication import verify_excel as verify_excel
from avk.runs.check import Check as Check
from avk.runs.check import CheckReport as CheckReport
from avk.runs.check import check as check
from avk.runs.check import preflight as preflight
from avk.runs.compile import KernelInfo as KernelInfo
from avk.runs.compile import compile_products
from avk.runs.config import RunConfig as RunConfig
from avk.runs.config import load_run_config as load_run_config
from avk.runs.context import RunResult as RunResult
from avk.runs.par_calibration import par_calibrate as par_calibrate
from avk.runs.par_sensitivities import par_sensitivities as par_sensitivities
from avk.runs.registry import run as run_config
from avk.runs.scenario_statistics import tvog as tvog
from avk.runs.scenario_statistics import ul_tvog as ul_tvog
from avk.runs.ul_compliance import AdditionsReport as AdditionsReport
from avk.runs.ul_compliance import ComplianceReport as ComplianceReport
from avk.runs.ul_compliance import Illustration as Illustration
from avk.runs.ul_compliance import ul_compliance as ul_compliance
from avk.runs.ul_compliance import ul_illustration as ul_illustration
from avk.runs.ul_compliance import ul_residual_additions as ul_residual_additions
from avk.runs.workbench import FieldInfo as FieldInfo
from avk.runs.workbench import InputInfo as InputInfo
from avk.runs.workbench import OutputColumn as OutputColumn
from avk.runs.workbench import ProductInfo as ProductInfo
from avk.runs.workbench import RunDescription as RunDescription
from avk.runs.workbench import TableInfo as TableInfo
from avk.runs.workbench import catalog as catalog
from avk.runs.workbench import describe_run as describe_run
from avk.runs.workbench import read_input as read_input
from avk.runtime.errors import AvkError as AvkError
from avk.runtime.errors import ConfigError as ConfigError
from avk.runtime.errors import FormulaError as FormulaError
from avk.runtime.errors import InputError as InputError
from avk.runtime.errors import KernelError as KernelError
from avk.runtime.errors import OutputError as OutputError


def version() -> str:
    """Return the installed version, single-sourced in pyproject.toml."""
    return distribution_version("actuary-valuation-kit")


def compile(
    codes: Sequence[str] = (),
    *,
    device: str = "cpu",
    explain: bool = False,
    listing: bool = False,
) -> list[KernelInfo]:
    """Each product (every registered code when `codes` is empty; a code may also be a path to
    a product source file): with `explain`, checked, scheduled and described; with `listing`,
    also emitted and identified without compiling; otherwise built through the disk cache in
    `AVK_CACHE_DIR`, reporting each identity and `cache_hit`."""
    return compile_products(codes, device=device, explain=explain, listing=listing)


def run(
    config: str | Path | RunConfig,
    *,
    root: str | Path | None = None,
    progress: Any = None,
    diagnostics: str | Path | None = None,
    output: str | Path | None = None,
    write_policy_capital: bool = False,
) -> RunResult:
    """Validate, project and write one run. `diagnostics` names a folder for every column of
    every policy-month and the input dumps (a development aid for small books).
    output replaces the configured output folder, including for failed settings validation.
    write_policy_capital exports the supported product's scoped StressCapital feed."""
    return run_config(
        config,
        root=root,
        progress=progress,
        diagnostics=diagnostics,
        output=output,
        write_policy_capital=write_policy_capital,
    )


def demo_products() -> tuple[str, ...]:
    """Product codes the invented demonstration books cover."""
    return (*DEMO_PRODUCTS, "UNIT_LINKED", "PARTICIPATING")


def generate_demo(
    folder: str | Path, product: str, count: int, seed: int = 209, *, features: bool = False
) -> Path:
    """Write an invented demonstration book (inputs and run files) into `folder` and
    return its valuation run file."""
    return _generate_demo(Path(folder), product, count, seed, features=features)
