"""Guardrails G-1 to G-11 for on-demand engine runs, configurable per role (plan section 6.1).

- G-1: policies per projection: `requester_policies` with requester approval, `max_policies`
  with reviewer approval; above that the run is refused (scheduled batch path only).
- G-2: projections per job, `(1 + cases) x paths`, at most `max_projections` deterministic;
  stochastic paths at most `max_paths`, with reviewer approval.
- G-3: `light` (at most `light_policies` and `light_projections`, template inputs only, warm
  kernel) needs no approval; `standard` needs the requester's; `heavy` a reviewer's.
- G-4: shock bounds, enforced by `schemas.engine.ShockSpec`; every case, ladder point and
  curve shock is built through it.
- G-5: only registered artefacts; a derived artefact's digest is approved with the job.
- G-6: the spec builder materialises only template blobs and artefact files; outputs go to the
  engine job store, then to the run store under the run id.
- G-7: `diagnostics` at most `diagnostics_policies`; `policy_month` at most
  `policy_month_policies`.
- G-8: soft budget = estimate x `soft_factor`; hard timeout = estimate x `hard_factor` +
  `cold_allowance_seconds`, then cancel and `timed_out`.
- G-9: at most `max_active_jobs_per_user` queued or running jobs per user; one engine run at a
  time on the machine (the engine lock).
- G-10: no uncached kernel identity in business hours unless `allow_cold_compile`
  (`jobs.warmup`).
- G-11: products and legal entities filtered by the principal; composite jobs inherit them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from avk_agents.config import Settings
from avk_agents.schemas.engine import CostEstimate
from avk_agents.schemas.experiments import RESOURCE_CAPS
from avk_agents.schemas.provenance import Frozen
from avk_agents.schemas.tools import Principal


class RoleLimits(Frozen):
    may_submit: bool = True
    may_approve: bool = False
    requester_policies: int = 20_000  # G-1
    max_policies: int = 100_000  # G-1
    max_projections: int = 26  # G-2
    max_paths: int = 1_000  # G-2
    light_policies: int = 1_000  # G-3
    light_projections: int = 2  # G-3
    diagnostics_policies: int = 500  # G-7
    policy_month_policies: int = 5_000  # G-7
    soft_factor: float = 2.0  # G-8
    hard_factor: float = 3.0  # G-8
    cold_allowance_seconds: float = 600.0  # G-8
    hard_timeout_seconds: float | None = None  # G-8 override (tests, operations)
    max_active_jobs_per_user: int = 2  # G-9
    allow_cold_compile: bool = False  # G-10 override


DEFAULT_LIMITS: dict[str, RoleLimits] = {
    "viewer": RoleLimits(may_submit=False),
    "requester": RoleLimits(),
    "reviewer": RoleLimits(may_approve=True),
    "admin": RoleLimits(may_approve=True, allow_cold_compile=True),
}


@dataclass(frozen=True)
class Limits:
    by_role: Mapping[str, RoleLimits] = field(default_factory=lambda: dict(DEFAULT_LIMITS))

    @classmethod
    def from_settings(cls, settings: Settings) -> Limits:
        """Apply resource caps while preserving approval rules (plan sections 6.1 and 14)."""
        return cls(
            {
                role: limits.model_copy(
                    update={
                        cap: value
                        for cap in RESOURCE_CAPS
                        if (value := settings.tuning_value(f"guardrail.{role}.{cap}")) is not None
                    }
                )
                for role, limits in DEFAULT_LIMITS.items()
            }
        )

    def for_role(self, role: str) -> RoleLimits:
        return self.by_role.get(role, DEFAULT_LIMITS["viewer"])

    def with_role(self, role: str, **changes: object) -> Limits:
        updated = dict(self.by_role)
        updated[role] = self.for_role(role).model_copy(update=changes)
        return Limits(updated)


@dataclass(frozen=True)
class RunShape:
    """What one materialised run asks the engine to do."""

    product: str
    policies: int
    months: int
    cases: int  # named cases besides Base
    paths: int = 1
    derived_inputs: bool = False  # artefacts, cohorts or parameter overrides
    output_detail: str = "seriatim"
    diagnostics: bool = False

    @property
    def projections(self) -> int:
        return (1 + self.cases) * self.paths


def shape_violations(shape: RunShape, limits: RoleLimits) -> list[str]:
    """G-1, G-2 and G-7 for one run."""
    found = []
    if shape.policies > limits.max_policies:
        found.append(
            f"G-1: {shape.policies} policies exceed the on-demand limit of {limits.max_policies}; "
            "larger blocks go to the scheduled batch path"
        )
    if shape.paths > 1 and shape.paths > limits.max_paths:
        found.append(f"G-2: {shape.paths} paths exceed {limits.max_paths}")
    if shape.paths == 1 and shape.projections > limits.max_projections:
        found.append(
            f"G-2: {shape.projections} projections exceed {limits.max_projections} per job"
        )
    if shape.diagnostics and shape.policies > limits.diagnostics_policies:
        found.append(f"G-7: diagnostics need at most {limits.diagnostics_policies} policies")
    if shape.output_detail == "policy_month" and shape.policies > limits.policy_month_policies:
        found.append(
            f"G-7: policy-month output needs at most {limits.policy_month_policies} policies"
        )
    return found


def job_violations(shapes: list[RunShape], limits: RoleLimits) -> list[str]:
    """G-1, G-2 and G-7 over the runs of one job (projections add up across runs)."""
    found = [v for shape in shapes for v in shape_violations(shape, limits)]
    projections = sum(shape.projections for shape in shapes if shape.paths == 1)
    if projections > limits.max_projections and not any(v.startswith("G-2") for v in found):
        found.append(f"G-2: {projections} projections exceed {limits.max_projections} per job")
    return sorted(set(found), key=found.index)


def entitlement_violations(principal: Principal, product: str) -> list[str]:
    """G-11 for the product."""
    if not principal.may_see(product):
        return [f"G-11: {principal.user_id} is not entitled to {product}"]
    return []


def classify(
    shapes: list[RunShape],
    limits: RoleLimits,
    *,
    cold_compile_risk: bool,
    needs_reviewer: bool = False,
) -> tuple[str, str]:
    """(compute class, approval required) for a job (G-3)."""
    policies = max((s.policies for s in shapes), default=0)
    projections = sum(s.projections for s in shapes)
    derived = any(s.derived_inputs for s in shapes)
    stochastic = any(s.paths > 1 for s in shapes)
    if (
        needs_reviewer
        or stochastic
        or policies > limits.requester_policies
        or cold_compile_risk
        or any(s.diagnostics or s.output_detail == "policy_month" for s in shapes)
    ):
        return "heavy", "reviewer"
    if (
        policies <= limits.light_policies
        and projections <= limits.light_projections
        and not derived
    ):
        return "light", "none"
    return "standard", "requester"


def timeouts(estimate: CostEstimate, limits: RoleLimits) -> tuple[float, float]:
    """(soft budget, hard timeout) in seconds (G-8)."""
    soft = estimate.estimated_seconds * limits.soft_factor
    if limits.hard_timeout_seconds is not None:
        return soft, limits.hard_timeout_seconds
    return soft, estimate.estimated_seconds * limits.hard_factor + limits.cold_allowance_seconds
