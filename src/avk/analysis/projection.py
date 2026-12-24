"""Project one product of a run file again, a range of policies at a time.

`product_cases` validates a run file once, through the same gate as a run, and returns each
product under the base or one named case, with its compiled kernel and resolved run
parameters. `ProductCase.project` lowers and projects one range of policies for any output
request. Ranges start on a logical block (1,024 policies), so totals continued from range to
range equal the run's own bit for bit.
"""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.lowering import lower
from avk.model.data import ModelPoints
from avk.model.emit.common import BLOCK
from avk.model.executor import OutputRequest, Projection, project
from avk.model.kernel import Kernel
from avk.products.registry import ProductFactory
from avk.runs.batching import batch_size
from avk.runs.cases import Case, case_parameters, case_report
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.compile import product_kernel
from avk.runs.config import RunConfig
from avk.runs.valuation import BASE, kernel_label, valuation_run_parameters
from avk.runtime.errors import ConfigError

Array = npt.NDArray[np.float64]


@dataclass(frozen=True)
class ProductCase:
    """One product of a validated run file under the base or one case."""

    case: str
    factory: ProductFactory
    report: CheckReport
    kernel: Kernel
    parameters: Mapping[str, float | Array]

    @property
    def code(self) -> str:
        return self.factory.code

    @property
    def config(self) -> RunConfig:
        return self.report.config

    @property
    def points(self) -> ModelPoints[pl.DataFrame]:
        assert self.report.points is not None
        return self.report.points

    @property
    def policies(self) -> int:
        return self.points.frame.height

    @property
    def months(self) -> int:
        return self.config.projection_term * 12

    def numbers(self, start: int, stop: int) -> pl.Series:
        """The policy numbers of a range, as text."""
        return self.points.frame["Policy_Number"].slice(start, stop - start).cast(pl.String)

    def label(self, column: str, basis: str | None) -> str:
        """The kernel column holding `column` on `basis`."""
        return kernel_label(self.kernel, column, basis)

    def ranges(self, largest: int | None = None) -> Iterator[tuple[int, int]]:
        """Consecutive policy ranges in book order, each starting on a block boundary and
        holding at most `largest` policies (default: the run's `Batch_Size`), rounded down to
        whole blocks and never below one."""
        size = max(BLOCK, (largest or batch_size(self.config)) // BLOCK * BLOCK)
        for start in range(0, self.policies, size):
            yield start, min(self.policies, start + size)

    def project(
        self, start: int, stop: int, request: OutputRequest, *, aggregate: Array | None = None
    ) -> Projection:
        """Project the policies `[start, stop)`; `aggregate` continues a total in place."""
        if start % BLOCK:
            raise ValueError("a policy range starts on a block boundary")
        assert self.report.scenarios is not None
        points = ModelPoints(self.points.frame.slice(start, stop - start), self.points.fields)
        inputs = lower(
            self.report.contexts, points, self.report.scenarios, self.kernel, self.parameters
        )
        result = project(self.kernel, inputs, request, aggregate=aggregate)
        self.report.release_prepared_pages()
        return result


def product_cases(
    config: str | Path | RunConfig,
    *,
    case: str | None = None,
    root: str | Path | None = None,
    purpose: str = "This analysis",
) -> dict[str, tuple[ProductCase, ...]]:
    """Each product of a single-path Valuation run file: the base and, when `case` names one,
    that case, sharing one kernel. `purpose` leads the error messages."""
    report = _checked(config, root, purpose)
    if case is None:
        return _sides(report, (), purpose)
    named = {item.name: item for item in report.cases}
    if case not in named:
        raise ConfigError(f"{purpose}: no case {case!r} in the run file; it has {list(named)}")
    overrides = named[case].overrides
    for child in report.products.values() if report.products else (report,):
        factory = run_factory(child.config)
        policy_tables = {
            factory.policy_table,
            *factory.companion_tables,
            *factory.optional_companion_tables,
        }
        if overrides.get("Policy_Data") or policy_tables.intersection(overrides.get("Tables", {})):
            raise ConfigError(
                f"{purpose}: case {case!r} replaces policy data; compare two runs instead"
            )
    return _sides(report, (case,), purpose)


def every_case(
    config: str | Path | RunConfig, *, root: str | Path | None = None, purpose: str
) -> dict[str, tuple[ProductCase, ...]]:
    """As `product_cases`, with every case of the run file after the base."""
    report = _checked(config, root, purpose)
    return _sides(report, [item.name for item in report.cases], purpose)


def _checked(config: str | Path | RunConfig, root: str | Path | None, purpose: str) -> CheckReport:
    report = check(config, root=root)
    if report.config.run_type not in ("Valuation", "Sensitivities"):
        raise ConfigError(f"{purpose} needs a Valuation or Sensitivities run file")
    return report


def _sides(
    report: CheckReport, names: Sequence[str], purpose: str
) -> dict[str, tuple[ProductCase, ...]]:
    named = {item.name: item for item in report.cases}
    result = {}
    for code, base in base_product_cases(report, purpose=purpose).items():
        sides = [base]
        for name in names:
            changed = report.case_reports[name]
            inputs = changed.products[code] if changed.products else changed
            sides.append(project_case(base, named[name], inputs=inputs))
        result[code] = tuple(sides)
    return result


def base_product_cases(report: CheckReport, *, purpose: str) -> dict[str, ProductCase]:
    """Compile the base side for each product in a checked single-path run."""
    products = report.products or {report.config.products_to_run[0]: report}
    result = {}
    for code, base in products.items():
        assert base.scenarios is not None
        if len(base.scenarios.ids) > 1:
            raise ConfigError(
                f"{purpose} needs a single economic path: {code} has "
                f"{len(base.scenarios.ids)}, and a policy's value differs by path"
            )
        factory = run_factory(base.config)
        kernel = product_kernel(factory.definition(), device=base.config.device)
        result[code] = ProductCase(
            BASE, factory, base, kernel, valuation_run_parameters(base.config)
        )
    return result


def project_case(
    base: ProductCase, case: Case, *, inputs: CheckReport | None = None
) -> ProductCase:
    """Build a case side, using checked inputs when the case has resolved overrides."""
    if inputs is None:
        if case.overrides:
            raise ConfigError(f"{case.name}: case overrides require resolved inputs")
        inputs = case_report(base.report, case)
    shocks = case_parameters(
        case, inputs.config.projection_term * 12, dynamic_lapse=inputs.config.dynamic_lapse
    )
    return ProductCase(
        case.name,
        base.factory,
        inputs,
        base.kernel,
        valuation_run_parameters(inputs.config, shocks),
    )


def output_folder(
    report: CheckReport, output: str | Path | None, name: str, root: str | Path | None
) -> Path:
    """`output`, else the folder `name` under the run's own output folder."""
    if output is not None:
        return Path(output).resolve()
    base = Path(root or report.config.root_folder or Path.cwd()).resolve()
    return (base / report.config.output_path / name).resolve()
