"""Cost estimates for on-demand runs (plan section 6.1, `estimate_cost`).

Per product, a run takes

    t = a + b * policies + c * policies * months * paths * (1 + cases)

seconds warm, plus `process_seconds` to start the worker process (it imports the engine), plus
`cold_seconds` when the product's kernel identity is not warm (`jobs.warmup`). The seeds come
from the measurements in plan section 2.4 (4 vCPU, warm kernel cache):

- UNIT_LINKED: 200 policies 2.5 s, 10,000 policies 15.1 s, 372 months. With b = 0,
  c = (15.1 - 2.5) / (9,800 x 372) = 3.456e-6 and a = 2.5 - c x 200 x 372 = 2.243;
  cold 296 s against 2.5 s warm, so cold_seconds = 294.
- TERM: 10,000 policies 1.5 s and 2.2 s with one case, 372 months, so
  c = 0.7 / (10,000 x 372) = 1.882e-7 and a = 1.5 - 0.7 = 0.8; cold 19.3 s, so 17.8.
- Other products: TERM's coefficients doubled, cold 30 s (no measurement in section 2.4).

`refit` replaces the seeds of a product by a least-squares fit on completed runs once at least
`MIN_OBSERVATIONS` are recorded; the basis string names the coefficients and where they came
from.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np

from avk_agents.jobs.limits import RoleLimits, RunShape, classify
from avk_agents.schemas.engine import CostEstimate

PROCESS_SECONDS = 6.0  # worker process start and engine import, measured on the build laptop
MIN_OBSERVATIONS = 5


@dataclass(frozen=True)
class Coefficients:
    a: float
    b: float
    c: float
    cold_seconds: float
    source: str


SEEDS: dict[str, Coefficients] = {
    "UNIT_LINKED": Coefficients(2.243, 0.0, 3.456e-6, 294.0, "plan 2.4: UL 200 and 10k warm"),
    "TERM": Coefficients(0.8, 0.0, 1.882e-7, 17.8, "plan 2.4: TERM 10k warm, one case"),
}
DEFAULT = Coefficients(1.6, 0.0, 3.764e-7, 30.0, "TERM seed doubled (no measurement)")


@dataclass(frozen=True)
class Observation:
    product: str
    policies: int
    months: int
    paths: int
    cases: int
    seconds: float


class Estimator:
    def __init__(self, coefficients: dict[str, Coefficients] | None = None) -> None:
        self.coefficients = dict(SEEDS if coefficients is None else coefficients)

    def for_product(self, product: str) -> Coefficients:
        return self.coefficients.get(product, DEFAULT)

    def seconds(self, shape: RunShape, *, cold: bool) -> float:
        k = self.for_product(shape.product)
        work = shape.policies * shape.months * shape.paths * (1 + shape.cases)
        warm = k.a + k.b * shape.policies + k.c * work
        return PROCESS_SECONDS + warm + (k.cold_seconds if cold else 0.0)

    def estimate(
        self,
        shapes: Sequence[RunShape],
        limits: RoleLimits,
        *,
        cold_products: Iterable[str] = (),
        needs_reviewer: bool = False,
    ) -> CostEstimate:
        cold = set(cold_products)
        seconds = 0.0
        charged: set[str] = set()
        for shape in shapes:
            # A cold kernel compiles once per job, in its first run of the product.
            first = shape.product in cold and shape.product not in charged
            charged.add(shape.product)
            seconds += self.seconds(shape, cold=first)
        compute_class, approval = classify(
            list(shapes), limits, cold_compile_risk=bool(cold), needs_reviewer=needs_reviewer
        )
        products = sorted({s.product for s in shapes})
        basis = "; ".join(
            f"{p}: t = {self.for_product(p).a:.4g} + {self.for_product(p).b:.4g}*policies + "
            f"{self.for_product(p).c:.4g}*policies*months*paths*(1+cases) + "
            f"{PROCESS_SECONDS:g} s process"
            + (f" + {self.for_product(p).cold_seconds:g} s cold compile" if p in cold else "")
            + f" ({self.for_product(p).source})"
            for p in products
        )
        return CostEstimate(
            compute_class=compute_class,
            projections=sum(s.projections for s in shapes),
            policy_months=sum(s.policies * s.months * s.projections for s in shapes),
            estimated_seconds=round(seconds, 3),
            cold_compile_risk=bool(cold),
            requires_approval_by=approval,
            basis=basis,
        )

    def refit(self, observations: Iterable[Observation]) -> None:
        """Least-squares coefficients per product from completed runs (warm, process excluded)."""
        by_product: dict[str, list[Observation]] = {}
        for item in observations:
            by_product.setdefault(item.product, []).append(item)
        for product, items in by_product.items():
            if len(items) < MIN_OBSERVATIONS:
                continue
            design = np.array(
                [[1.0, o.policies, o.policies * o.months * o.paths * (1 + o.cases)] for o in items]
            )
            target = np.array([max(o.seconds - PROCESS_SECONDS, 0.0) for o in items])
            solution, *_ = np.linalg.lstsq(design, target, rcond=None)
            a, b, c = (max(float(v), 0.0) for v in solution)
            if not all(math.isfinite(v) for v in (a, b, c)):
                continue
            seed = self.for_product(product)
            self.coefficients[product] = Coefficients(
                a, b, c, seed.cold_seconds, f"refitted on {len(items)} completed runs"
            )
