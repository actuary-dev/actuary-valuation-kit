"""Monthly projections shared by VM-20, VM-22 and US GAAP."""

from dataclasses import replace
from typing import NamedTuple

import numpy as np
import polars as pl

from avk.assumptions.context import AssumptionContext
from avk.assumptions.lowering import lower
from avk.model.data import ScenarioSet
from avk.model.executor import OutputRequest, Projection, project
from avk.model.kernel import Kernel
from avk.runs.check import CheckReport
from avk.runs.compile import product_kernel, read_columns
from avk.runs.stages import projected, stage
from avk.runs.us_reserve_math import Array
from avk.runs.valuation import kernel_label, valuation_run_parameters


class KernelChoice(NamedTuple):
    definition: type
    device: str
    outputs: frozenset[tuple[str, str | None]]

    def load(self) -> Kernel:
        return product_kernel(self.definition, device=self.device, outputs=self.outputs)


def reserve_kernel(
    definition: type, device: str, *wanted: str, basis: str = "reserving"
) -> KernelChoice:
    columns = read_columns(definition, ((name, basis) for name in wanted))
    return KernelChoice(definition, device, columns)


def projection(
    report: CheckReport,
    kernel: Kernel,
    frame: pl.DataFrame,
    count: int,
    aggregates: tuple[str, ...],
    *,
    roi: Array | None = None,
    discount: Array | None = None,
    contexts: dict[str, AssumptionContext] | None = None,
    slices: tuple[str, ...] = (),
    basis: str = "reserving",
) -> Projection:
    """Supply monthly returns and discount growth factors starting in month one."""
    cfg = report.config
    months = cfg.projection_term * 12
    variables = {name: np.zeros((count, months)) for name in kernel.layout.scen_vars}
    if roi is not None:
        variables["roi"][:, 1:] = roi[:, : months - 1]
    if discount is not None:
        variables["vroi"][:, 1:] = discount[:, : months - 1] - 1
    scenarios = ScenarioSet(
        variables, tuple(map(str, range(count))), np.full(count, 1 / count), "real_world", {}
    )
    assert report.points is not None
    points = replace(report.points, frame=frame)
    with stage("lowering"):
        inputs = lower(
            contexts or report.contexts, points, scenarios, kernel, valuation_run_parameters(cfg)
        )

    def label(name: str) -> str:
        return kernel_label(kernel, name, basis)

    request = OutputRequest(
        aggregate=() if slices else tuple(map(label, aggregates)),
        slices=tuple((label(name), 0) for name in slices),
        batch_size=cfg.batch_size,
    )
    with stage("projection"):
        projected(kernel.identity, frame.height)
        return project(kernel, inputs, request)


def whole_years(data: Array) -> Array:
    """Drop step zero and pad the final year after runoff has been checked."""
    return np.pad(data[:, :, 1:], ((0, 0), (0, 0), (0, 1)))
