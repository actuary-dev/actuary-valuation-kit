"""Composite jobs: the chained analysis of change and shock ladders (plan 6.1, 9.1 and 9.3).

**Chained AoC.** Input groups map to logical tables per product (`semantic/aoc_groups.yaml`).
Run S0 uses the opening data, date and assumptions; run Sk switches the groups of steps 1..k
to their closing versions; Sn is the closing official run. Every run is built on the closing
template, with the groups not yet switched taken from the opening template by
`swap_assumption_group` (and the opening valuation date while the data group is unswitched).
The movement of step k is V(Sk) - V(Sk-1) (`analytics.attribution.sequential`), which
telescopes exactly to closing - opening.

- Products with native cases: one Sensitivities run. Its Base is Sn; S0 .. S(n-1) are cases
  whose `Overrides` carry the opening valuation date, tables and policy data (the mechanism
  `configure_rollforward` uses).
- UNIT_LINKED (no Cases, gap G2): one Valuation run per step, each with its own
  `Inputs.Replace`. A step identical in computation to another run (S0 and the official
  opening, Sn and the official closing) has the same run id and runs once.

With `reproduce_official`, the job also holds the official opening and closing runs, and the
result carries the A6 verdicts: S0 against the official opening, Sn against the official
closing (`analytics.parity_bridge.reproduces`, every column under its parity class).

**Shock ladders.** Native cases: one Sensitivities run, Base plus one case per magnitude.
UNIT_LINKED: one Base Valuation plus one Valuation per magnitude with `interest_rates` replaced
by a `derive_shocked_curve` artefact; other UNIT_LINKED risks are refused, because their
engine semantics are run parameters, not tables (until engine enabler E1).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from avk_agents.catalog.templates import TemplateError, TemplateRecord
from avk_agents.schemas.engine import (
    AocRequest,
    RunSpec,
    ShockLadderRequest,
    ShockSpec,
)
from avk_agents.transforms.derive_shocked_curve import CurveShockError, derive_shocked_curve
from avk_agents.transforms.swap_assumption_group import swap_assumption_group

from .capabilities import aoc_config
from .spec_builder import Resolution, ResolvedCase, ResolvedInput, ResolvedRun, SpecBuilder


class CompositeError(ValueError):
    """A request this server refuses; `code` is the ToolError code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class PlannedRun:
    run: ResolvedRun
    role: str  # official_opening, official_closing, chain, step, ladder_base, ladder_point, run
    label: str
    parents: tuple[int, ...] = ()  # positions of parent runs in the plan
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Plan:
    kind: str
    runs: list[PlannedRun]
    request: dict[str, Any]
    unapproved_artefacts: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _resolve(builder: SpecBuilder, spec: RunSpec, plan: Plan, what: str) -> ResolvedRun:
    resolution: Resolution = builder.resolve(spec)
    if resolution.run is None:
        raise CompositeError(
            _code(resolution.violations), f"{what}: " + "; ".join(resolution.violations)
        )
    plan.unapproved_artefacts.extend(resolution.unapproved_artefacts)
    return resolution.run


def _code(violations: list[str]) -> str:
    joined = " ".join(violations)
    if "G-11" in joined:
        return "not_entitled"
    if "capability" in joined:
        return "capability"
    if "template" in joined or "unknown artefact" in joined:
        return "not_found"
    if "G-" in joined:
        return "guardrail"
    return "invalid_argument"


# Analysis of change ----------------------------------------------------------------------------


def _template(builder: SpecBuilder, template_id: str) -> TemplateRecord:
    try:
        return builder.templates.get(template_id)
    except TemplateError as error:
        raise CompositeError("not_found", str(error)) from None


def plan_aoc(builder: SpecBuilder, request: AocRequest) -> Plan:
    opening = _template(builder, request.opening_template_id)
    closing = _template(builder, request.closing_template_id)
    if len(opening.products) != 1 or opening.products != closing.products:
        raise CompositeError(
            "invalid_argument", "an AoC needs two single-product templates of the same product"
        )
    product = opening.products[0]
    config = aoc_config().products.get(product)
    if config is None:
        raise CompositeError("capability", f"no AoC input groups are defined for {product}")
    try:
        native = builder.capabilities.product(product).native_cases
    except KeyError:
        raise CompositeError("capability", f"no capabilities recorded for {product}") from None
    plan = Plan(kind="aoc", runs=[], request=request.model_dump(mode="json"))
    base = {"run_type": "Valuation", "product": product, "policy_filter": request.policy_filter}
    official_opening = _resolve(
        builder, RunSpec(template_id=opening.template_id, **base), plan, "official opening"
    )
    official_closing = _resolve(
        builder, RunSpec(template_id=closing.template_id, **base), plan, "official closing"
    )
    # Which groups actually differ between the two templates (as resolved).
    differing = []
    for group, tables in config.groups.items():
        moved = any(_digest(official_opening, t) != _digest(official_closing, t) for t in tables)
        if group == "valuation_date_and_policy_data":
            moved |= official_opening.valuation_date != official_closing.valuation_date
        if moved:
            differing.append(group)
    switched_anywhere = {g for step in request.steps for g in step.switch_to_closing}
    missing = [g for g in differing if g not in switched_anywhere]
    if missing:
        raise CompositeError(
            "invalid_argument",
            f"groups {missing} differ between the templates but no step switches them; "
            "the last run would not be the closing run",
        )
    grouped = {t for tables in config.groups.values() for t in tables}
    outside = sorted(
        name
        for name in set(official_opening.inputs) | set(official_closing.inputs)
        if name not in grouped
        and _digest(official_opening, name) != _digest(official_closing, name)
        and name in builder.readable(product)
    )
    if outside:
        raise CompositeError(
            "invalid_argument", f"inputs {outside} differ but belong to no AoC group"
        )
    if official_opening.settings != official_closing.settings:
        plan.notes.append("the templates' other settings differ; the chain uses the closing ones")
    if opening.template_lineage != closing.template_lineage:
        plan.notes.append(
            f"the templates belong to different lineages ({opening.template_lineage}, "
            f"{closing.template_lineage}); actuarial-data will not call the official runs "
            "comparable (A8)"
        )
    # The chain: S0 .. Sn.
    names = ["Opening", *(step.name for step in request.steps)]
    switched: list[tuple[str, ...]] = [()]
    for step in request.steps:
        switched.append(switched[-1] + tuple(step.switch_to_closing))
    states: list[tuple[date, dict[str, ResolvedInput]]] = []
    for k in range(len(names)):
        unswitched = [g for g in config.groups if g not in switched[k]]
        inputs: dict[str, ResolvedInput] = {}
        for group in unswitched:
            # Only tables whose opening version differs from the closing one are swapped.
            differs = {
                t: Path(official_opening.inputs[t].path)
                for t in config.groups[group]
                if t in official_opening.inputs
                and _digest(official_opening, t) != _digest(official_closing, t)
            }
            swapped = swap_assumption_group(
                builder.artefacts,
                differs,
                product=product,
                group=group,
                from_template=opening.template_id,
                policy_tables=frozenset(official_closing.policy_tables),
            )
            for name, ref in swapped.items():
                if ref.approval != "approved":
                    plan.unapproved_artefacts.append(ref.artefact_id)
                inputs[name] = builder.artefact_input(
                    ref, official_closing.inputs.get(name) or official_opening.inputs.get(name)
                )
        when = (
            official_opening.valuation_date
            if "valuation_date_and_policy_data" in unswitched
            else official_closing.valuation_date
        )
        states.append((when, inputs))
    plan.runs.append(PlannedRun(official_opening, "official_opening", "Official opening"))
    plan.runs.append(PlannedRun(official_closing, "official_closing", "Official closing"))
    n = len(names) - 1
    if native:
        cases = tuple(
            ResolvedCase(
                name=f"S{k}",
                valuation_date=states[k][0]
                if states[k][0] != official_closing.valuation_date
                else None,
                inputs=states[k][1],
            )
            for k in range(n)
        )
        chain = official_closing.model_copy(
            update={
                "run_type": "Sensitivities",
                "cases": cases,
                "derived": True,
                "artefacts": tuple(
                    sorted(
                        {
                            *official_closing.artefacts,
                            *(
                                i.origin.removeprefix("artefact:")
                                for c in cases
                                for i in c.inputs.values()
                            ),
                        }
                    )
                ),
            }
        )
        plan.runs.append(
            PlannedRun(
                chain,
                "chain",
                "AoC chain (Sensitivities)",
                parents=(0, 1),
                meta={
                    "steps": [
                        {
                            "index": k,
                            "name": names[k],
                            "case": f"S{k}" if k < n else "Base",
                            "switched": list(switched[k]),
                        }
                        for k in range(n + 1)
                    ]
                },
            )
        )
        plan.request["mechanism"] = "native_cases"
    else:
        for k in range(n + 1):
            when, inputs = states[k]
            run = official_closing.model_copy(
                update={
                    "valuation_date": when,
                    "inputs": {**official_closing.inputs, **inputs},
                    "derived": official_closing.derived or bool(inputs),
                    "artefacts": tuple(
                        sorted(
                            {
                                *official_closing.artefacts,
                                *(i.origin.removeprefix("artefact:") for i in inputs.values()),
                            }
                        )
                    ),
                }
            )
            plan.runs.append(
                PlannedRun(
                    run,
                    "step",
                    f"S{k} {names[k]}",
                    parents=(len(plan.runs) - 1,),
                    meta={
                        "step": {
                            "index": k,
                            "name": names[k],
                            "case": "Base",
                            "switched": list(switched[k]),
                        }
                    },
                )
            )
        plan.request["mechanism"] = "chained_valuations"
    plan.request["step_names"] = names
    return plan


def _digest(run: ResolvedRun, name: str) -> str | None:
    item = run.inputs.get(name)
    return item.sha256 if item is not None else None


# Shock ladders ---------------------------------------------------------------------------------


def case_name(risk: str, mode: str, magnitude: float) -> str:
    if mode == "additive":
        return f"{risk} {'up' if magnitude > 0 else 'down'} {abs(magnitude):g}"
    return f"{risk} x{magnitude:g}"


def ladder_shock(request: ShockLadderRequest, magnitude: float) -> ShockSpec:
    try:
        if request.mode == "additive":
            return ShockSpec(risk=request.risk, additive=magnitude)
        return ShockSpec(risk=request.risk, multiplicative=magnitude)
    except ValueError as error:
        raise CompositeError("guardrail", f"G-4: {error}") from None


def plan_ladder(builder: SpecBuilder, request: ShockLadderRequest) -> Plan:
    base_spec = request.base
    if base_spec.cases:
        raise CompositeError("invalid_argument", "a ladder base carries no cases of its own")
    try:
        capabilities = builder.capabilities.product(base_spec.product)
    except KeyError:
        raise CompositeError("capability", f"no capabilities for {base_spec.product}") from None
    if request.risk not in capabilities.supported_shocks:
        raise CompositeError("capability", f"{base_spec.product} has no {request.risk} shock")
    plan = Plan(kind="shock_ladder", runs=[], request=request.model_dump(mode="json"))
    magnitudes = sorted(request.magnitudes)
    shocks = {m: ladder_shock(request, m) for m in magnitudes}
    if capabilities.native_cases:
        spec = base_spec.model_copy(update={"run_type": "Valuation"})
        base = _resolve(builder, spec, plan, "ladder base")
        cases = tuple(
            ResolvedCase(name=case_name(request.risk, request.mode, m), shocks=(shocks[m],))
            for m in magnitudes
        )
        run = base.model_copy(update={"run_type": "Sensitivities", "cases": cases})
        plan.runs.append(
            PlannedRun(
                run,
                "ladder",
                f"{request.risk} ladder (Sensitivities)",
                meta={
                    "points": [{"magnitude": 0.0, "case": "Base"}]
                    + [
                        {"magnitude": m, "case": case_name(request.risk, request.mode, m)}
                        for m in magnitudes
                    ]
                },
            )
        )
        plan.request["mechanism"] = "native_cases"
        return plan
    if request.risk != "interest":
        raise CompositeError(
            "capability",
            f"{base_spec.product} cannot run Cases (gap G2); only an interest ladder is built "
            f"from derived curves, and {request.risk} shocks are run parameters, not tables",
        )
    if base_spec.run_type != "Valuation":
        raise CompositeError("capability", f"{base_spec.product} ladders start from a Valuation")
    base = _resolve(builder, base_spec, plan, "ladder base")
    plan.runs.append(
        PlannedRun(base, "ladder_base", "Base", meta={"point": {"magnitude": 0.0, "case": "Base"}})
    )
    curve = base.inputs.get("interest_rates")
    if curve is None:
        raise CompositeError("invalid_argument", "the base names no interest_rates curve")
    for m in magnitudes:
        shock = shocks[m]
        try:
            artefact = derive_shocked_curve(
                builder.artefacts,
                Path(curve.path),
                product=base.product,
                additive=shock.additive,
                multiplicative=shock.multiplicative,
                source_label=f"{curve.origin}:interest_rates",
            )
        except CurveShockError as error:
            raise CompositeError("guardrail", f"G-4: {error}") from None
        if artefact.approval != "approved":
            plan.unapproved_artefacts.append(artefact.artefact_id)
        run = base.model_copy(
            update={
                "inputs": {
                    **base.inputs,
                    "interest_rates": builder.artefact_input(artefact, curve),
                },
                "derived": True,
                "artefacts": tuple(sorted({*base.artefacts, artefact.artefact_id})),
            }
        )
        plan.runs.append(
            PlannedRun(
                run,
                "ladder_point",
                case_name(request.risk, request.mode, m),
                parents=(0,),
                meta={
                    "point": {"magnitude": m, "case": "Base", "artefact_id": artefact.artefact_id}
                },
            )
        )
    plan.request["mechanism"] = "derived_curve_valuations"
    return plan
