"""Template planner for the offline deterministic mode (plan sections 8.2, 8.3 and 9).

The templates reproduce the plans of the three walkthroughs and adapt them to any product: the
measures come from the semantic layer (`semantic/measures.yaml`), chosen by product, basis, unit
and identity, never hard-coded per product, and compute is requested only where the capability
matrix allows it. Each task carries a `recipe` input naming the deterministic specialist recipe
that runs it offline; a language-model specialist reads the objective instead.

When the semantic layer has no measures for a product, or the scope resolver found no runs for a
role, the planner returns a `PlanningGap` with the reason, and the thread ends as
`insufficient_evidence` rather than guessing a column.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from avk_agents.agents.state import Scope
from avk_agents.schemas.engine import CapabilityMatrix
from avk_agents.schemas.plan import Plan, PlanTask
from avk_agents.semantic.registry import Measure, SemanticLayer

LADDER = (-0.02, -0.01, -0.005, 0.005, 0.01, 0.02)
COUNTERFACTUAL_LADDER = (-0.01, 0.01)
ATTRIBUTION_DIMENSIONS = ("variant_id", "portfolio")
MAX_PRODUCTS = 3


@dataclass(frozen=True)
class PlanningGap:
    reason: str


@dataclass(frozen=True)
class ReserveMeasures:
    headline: str
    components: tuple[str, ...]  # identity closure, in identity order
    floor_bite: str | None  # derived floors.bite measure
    floor_inputs: tuple[str, ...]  # (held, unfloored)

    @property
    def all(self) -> tuple[str, ...]:
        keys = [self.headline, *self.components, *self.floor_inputs]
        return tuple(dict.fromkeys(keys))


def _product_measures(semantic: SemanticLayer, product: str) -> list[Measure]:
    return [
        measure
        for measure in semantic.measures.values()
        if measure.products != "any" and product in measure.products
    ]


def identity_closure(semantic: SemanticLayer, key: str) -> tuple[str, ...]:
    """Components of a measure's identity, depth first (total = unit + non-unit, ...)."""
    out: list[str] = []
    for component in semantic.measure(key).identity:
        out.append(component)
        out.extend(identity_closure(semantic, component))
    return tuple(dict.fromkeys(out))


def reserve_measures(
    semantic: SemanticLayer, product: str, basis: str = "reserving"
) -> ReserveMeasures | None:
    """The headline reserve on a basis: the widest identity among currency column measures.
    "bel" is the best-estimate liability, a present value of cashflows and not a held reserve."""
    if basis == "bel":
        liability = [m for m in _product_measures(semantic, product) if m.column == "MCEV_BEL_BE"]
        return ReserveMeasures(liability[0].key, (), None, ()) if liability else None
    candidates = [
        m
        for m in _product_measures(semantic, product)
        if m.kind == "column"
        and "Valuation" in m.run_types
        and m.basis == basis
        and m.unit == "currency"
        and m.sign == "liability_positive"
    ]
    if not candidates:
        return None
    components_of: set[str] = set()
    for measure in candidates:
        components_of.update(identity_closure(semantic, measure.key))
    tops = [m for m in candidates if m.key not in components_of]
    headline = max(
        tops or candidates,
        key=lambda m: (
            len(identity_closure(semantic, m.key)),
            "total" in m.key,
            "reserve" in m.key,
        ),
    )
    components = identity_closure(semantic, headline.key)
    floor_bite: str | None = None
    floor_inputs: tuple[str, ...] = ()
    for measure in _product_measures(semantic, product):
        if (
            measure.kind == "derived"
            and measure.function == "floors.bite"
            and measure.basis == basis
            and len(measure.inputs) == 2
        ):
            floor_bite, floor_inputs = measure.key, tuple(measure.inputs)
            break
    return ReserveMeasures(headline.key, components, floor_bite, floor_inputs)


def capital_measures(semantic: SemanticLayer, product: str) -> tuple[str, ...]:
    """Capital measures that apply to the product: total and diversified first, then modules."""
    keys = [
        m.key
        for m in semantic.measures.values()
        if "StressCapital" in m.run_types and m.kind == "column" and m.applies_to(product)
    ]
    first = [k for k in ("capital.total", "capital.diversified") if k in keys]
    return tuple(first + sorted(k for k in keys if k not in first))


def mc_measures(semantic: SemanticLayer, product: str) -> tuple[str, ...]:
    return tuple(
        sorted(
            m.key
            for m in _product_measures(semantic, product)
            if m.kind == "column" and m.basis == "mc" and "Valuation" in m.run_types
        )
    )


def ifrs_measures(semantic: SemanticLayer, product: str) -> tuple[str, ...]:
    wanted = ("ifrs.bel_current", "ifrs.ra_current")
    return tuple(
        k for k in wanted if k in semantic.measures and semantic.measures[k].applies_to(product)
    )


def sensitivity_measures(semantic: SemanticLayer, product: str) -> tuple[str, ...]:
    """Measures read at every ladder point: MC and BE liabilities, the reserve, then floors."""
    keys: list[str] = []
    for basis in ("mc", "be", "reserving"):
        found = reserve_measures(semantic, product, basis)
        if found is not None:
            keys.append(found.headline)
    reserving = reserve_measures(semantic, product, "reserving")
    if reserving is not None:
        keys.extend(reserving.floor_inputs)
    mc = [k for k in mc_measures(semantic, product) if k not in keys and "bel" in k]
    keys = mc[:1] + keys
    return tuple(dict.fromkeys(keys))


def _task(
    task_id: str,
    agent: str,
    objective: str,
    recipe: str,
    product: str,
    *,
    depends_on: Sequence[str] = (),
    compute: str = "none",
    expected: Iterable[str] = (),
    **inputs: str,
) -> PlanTask:
    return PlanTask.model_validate(
        {
            "id": task_id,
            "agent": agent,
            "objective": objective,
            "inputs": {"recipe": recipe, "product": product, **inputs},
            "depends_on": tuple(depends_on),
            "compute": compute,
            "expected_evidence": tuple(expected),
        }
    )


def _roles(scope: Scope, product: str) -> dict[str, str]:
    prefix = f"{product}:"
    return {
        key[len(prefix) :]: run
        for key, run in scope.get("run_ids", {}).items()
        if key.startswith(prefix)
    }


def plan_movement(
    scope: Scope, semantic: SemanticLayer, capabilities: CapabilityMatrix, product: str
) -> list[PlanTask] | PlanningGap:
    """Q1 (plan 9.1): size, attribute, chain the AoC, and cite the formula lineage."""
    roles = _roles(scope, product)
    family = scope.get("measure_family", "reserving")
    if family == "ifrs":
        if "ifrs_rollforward" not in roles:
            return PlanningGap(f"no IFRS 17 roll-forward run for {product}")
        return [
            _task(
                "t1",
                "cross_basis",
                "Size the CSM movement and rank its roll-forward steps",
                "ifrs.csm_movement",
                product,
                expected=ifrs_measures(semantic, product),
                rollforward="ifrs_rollforward",
            ),
            _task(
                "t2",
                "methodology",
                "Cite the CSM roll-forward conventions",
                "lineage.ifrs",
                product,
            ),
        ]
    if family == "capital":
        if not {"opening_capital", "closing_capital"} <= roles.keys():
            return PlanningGap(f"no pair of capital runs for {product}")
        return [
            _task(
                "t1",
                "aoc",
                "Size the capital movement and rank the module movements",
                "capital.movement",
                product,
                expected=capital_measures(semantic, product),
                opening="opening_capital",
                closing="closing_capital",
            ),
            _task(
                "t2",
                "methodology",
                "Cite the capital aggregation method",
                "lineage.capital",
                product,
            ),
        ]
    reserves = reserve_measures(semantic, product, family)
    if reserves is None:
        basis = {"be": "best-estimate", "reserving": "statutory"}.get(family, family)
        return PlanningGap(f"the agents have no {basis} reserve of {product} that they can read")
    if not {"opening_valuation", "closing_valuation"} <= roles.keys():
        return PlanningGap(
            f"this needs an opening and a closing valuation of {product}, which are not there"
        )
    tasks = [
        _task(
            "t1",
            "aoc",
            "Size and split the movement using existing runs",
            "movement.size",
            product,
            expected=reserves.all,
            opening="opening_valuation",
            closing="closing_valuation",
            headline=reserves.headline,
        ),
        _task(
            "t2",
            "aoc",
            "Attribute the movement by policy status and by dimension",
            "movement.attribute",
            product,
            depends_on=("t1",),
            expected=(reserves.headline,),
            opening="opening_valuation",
            closing="closing_valuation",
            headline=reserves.headline,
        ),
    ]
    can_chain = "Valuation" in capabilities.product(product).run_types
    if not scope.get("read_only") and can_chain:
        tasks.append(
            _task(
                "t3",
                "aoc",
                "Chained analysis of change by input group, where the data cannot isolate "
                "economic and assumption effects",
                "movement.chain",
                product,
                depends_on=("t1", "t2"),
                compute="standard",
                expected=(reserves.headline,),
                opening="opening_valuation",
                closing="closing_valuation",
                headline=reserves.headline,
            )
        )
    tasks.append(
        _task(
            f"t{len(tasks) + 1}",
            "methodology",
            "Formula lineage of the reserve components and the floor rule",
            "lineage.reserves",
            product,
            headline=reserves.headline,
        )
    )
    return tasks


def plan_cross_basis(
    scope: Scope, semantic: SemanticLayer, capabilities: CapabilityMatrix, product: str
) -> list[PlanTask] | PlanningGap:
    """Q2 (plan 9.2): IFRS 17 side, Solvency II side, settings, mechanisms, citations."""
    roles = _roles(scope, product)
    needed = {"ifrs_rollforward", "opening_capital", "closing_capital"}
    if not needed <= roles.keys():
        missing = ", ".join(sorted(needed - roles.keys()))
        return PlanningGap(f"no runs for {missing} of {product}")
    capital = capital_measures(semantic, product)
    if not capital:
        return PlanningGap(f"the semantic layer has no capital measures for {product}")
    option = scope.get("option", "scr")
    sii_inputs = {"opening": "opening_capital", "closing": "closing_capital", "option": option}
    if {"opening_valuation", "closing_valuation"} <= roles.keys():
        sii_inputs.update(
            opening_valuation="opening_valuation", closing_valuation="closing_valuation"
        )
    return [
        _task(
            "t1",
            "cross_basis",
            "The IFRS 17 side: the CSM roll-forward and current balances",
            "crossbasis.ifrs",
            product,
            expected=ifrs_measures(semantic, product),
            rollforward="ifrs_rollforward",
        ),
        _task(
            "t2",
            "cross_basis",
            "The Solvency II side: capital and market-consistent movements",
            "crossbasis.sii",
            product,
            expected=capital + (mc_measures(semantic, product) if option != "scr" else ()),
            **sii_inputs,
        ),
        _task(
            "t3",
            "data_analyst",
            "Run settings and curves of the IFRS 17 and capital runs",
            "crossbasis.settings",
            product,
            rollforward="ifrs_rollforward",
            closing="closing_capital",
        ),
        _task(
            "t4",
            "cross_basis",
            "Test the mechanisms and build the bridge",
            "crossbasis.mechanisms",
            product,
            depends_on=("t1", "t2", "t3"),
            expected=("ifrs.csm_bridge",),
            option=option,
        ),
        _task(
            "t5",
            "methodology",
            "Citations for the IFRS 17 and Solvency II mechanisms",
            "crossbasis.citations",
            product,
        ),
    ]


def plan_asymmetry(
    scope: Scope,
    semantic: SemanticLayer,
    capabilities: CapabilityMatrix,
    products: Sequence[str],
) -> list[PlanTask] | PlanningGap:
    """Q3 (plan 9.3), one branch per product: existing evidence, ladder, analytics,
    counterfactual and lineage. Branches for different products run in parallel."""
    shock = scope.get("shock_family", "interest")
    tasks: list[PlanTask] = []
    gaps: list[str] = []
    number = 0

    def next_id() -> str:
        nonlocal number
        number += 1
        return f"t{number}"

    for product in products[:MAX_PRODUCTS]:
        roles = _roles(scope, product)
        measures = sensitivity_measures(semantic, product)
        caps = capabilities.product(product)
        if not measures:
            gaps.append(f"no sensitivity measures for {product} in the semantic layer")
            continue
        if shock not in caps.supported_shocks:
            gaps.append(f"{product} does not support {shock} shocks")
            continue
        if "closing_valuation" not in roles and "sensitivities" not in roles:
            gaps.append(f"no valuation or sensitivities run for {product}")
            continue
        existing = next_id()
        tasks.append(
            _task(
                existing,
                "sensitivity",
                "Existing capital and case evidence, and why official capital is one-sided",
                "asym.existing",
                product,
                expected=measures,
                shock=shock,
                **{
                    role: role
                    for role in ("capital", "sensitivities", "closing_valuation")
                    if role in roles
                },
            )
        )
        if scope.get("read_only") or "closing_valuation" not in roles:
            continue
        ladder = next_id()
        tasks.append(
            _task(
                ladder,
                "sensitivity",
                f"A {shock} shock ladder on the closing valuation",
                "asym.ladder",
                product,
                compute="standard",
                expected=measures,
                shock=shock,
                base="closing_valuation",
            )
        )
        analytics = next_id()
        tasks.append(
            _task(
                analytics,
                "data_analyst",
                "Directional changes, asymmetry, convexity, duration, kink and floor bite",
                "asym.analytics",
                product,
                depends_on=(ladder,),
                expected=measures,
                ladder=ladder,
                shock=shock,
            )
        )
        reserving = reserve_measures(semantic, product, "reserving")
        if reserving is not None and reserving.floor_bite is not None:
            counterfactual = next_id()
            tasks.append(
                _task(
                    counterfactual,
                    "sensitivity",
                    "One-at-a-time counterfactual with the days-based floor switched off",
                    "asym.counterfactual",
                    product,
                    depends_on=(analytics,),
                    compute="heavy",
                    expected=measures[:1],
                    shock=shock,
                    base="closing_valuation",
                    analytics=analytics,
                )
            )
        tasks.append(
            _task(
                next_id(),
                "methodology",
                "Formula lineage of the floors, guarantees and dynamic lapse bounds",
                "lineage.asymmetry",
                product,
            )
        )
    if not tasks:
        return PlanningGap("; ".join(gaps) or "no product in scope has sensitivity evidence")
    return tasks


def _first_fit(
    template: Callable[[Scope, SemanticLayer, CapabilityMatrix, str], list[PlanTask] | PlanningGap],
    scope: Scope,
    semantic: SemanticLayer,
    capabilities: CapabilityMatrix,
    products: Sequence[str],
) -> list[PlanTask] | PlanningGap:
    """A one-product template on the first product in scope that has the runs it needs.

    A question that names no product is scoped to every product with runs of the first type
    it needs (scope resolver); a TERM book with IFRS 17 runs but no capital runs then gives way
    to the unit-linked book that has both, instead of ending the thread.
    """
    gaps: list[PlanningGap] = []
    for product in products:
        result = template(scope, semantic, capabilities, product)
        if not isinstance(result, PlanningGap):
            return result
        gaps.append(result)
    return gaps[0]


def plan_question(
    scope: Scope,
    semantic: SemanticLayer,
    capabilities: CapabilityMatrix,
    *,
    feedback: Sequence[str] = (),
) -> Plan | PlanningGap:
    """The template plan for the scoped question (plan 8.2: a `Plan`), or the reason none fits."""
    family = scope.get("family")
    products = list(scope.get("products", []))
    if not products:
        return PlanningGap("no product in scope has the runs this question needs")
    result: list[PlanTask] | PlanningGap
    stops: tuple[str, ...]
    if family == "movement_driver":
        result = _first_fit(plan_movement, scope, semantic, capabilities, products)
        stops = (
            "identities close",
            "the chain reproduces both official runs",
            "the driver ranking returns a unique top item or a disclosed tie",
        )
    elif family == "cross_basis":
        result = _first_fit(plan_cross_basis, scope, semantic, capabilities, products)
        stops = (
            "the CSM roll-forward closes",
            "the direction of each basis is confirmed before it is explained",
            "every confirmed mechanism has evidence and a citation",
        )
    elif family == "asymmetry":
        result = plan_asymmetry(scope, semantic, capabilities, products)
        stops = (
            "the asymmetry is confirmed for the stated measure before it is explained",
            "counterfactuals are reported one mechanism at a time with an interaction residual",
        )
    else:
        return PlanningGap(f"no plan template for question family {family!r}")
    if isinstance(result, PlanningGap):
        return result
    if feedback:
        stops = (*stops, "resolve the failed audit checks: " + "; ".join(feedback))
    return Plan(
        interpretation=scope.get("interpretation", ""),
        tasks=tuple(result),
        stop_conditions=stops,
    )
