"""`scope_resolver`: deterministic run lookup with `actuarial-data.list_runs` (plan 8.3, 9).

Fills `scope.run_ids` with the latest completed runs per role, keyed `"<product>:<role>"`:

- `closing_valuation`, `opening_valuation`: the two latest completed Valuation runs with
  different valuation dates, preferring the closing run's assumption-set lineage;
- `opening_capital`, `closing_capital`, `capital`: the same for StressCapital runs;
- `ifrs_rollforward`: the latest IFRS17 run (it embeds the opening and prior assumptions);
- `sensitivities`: the latest Sensitivities run, for products with native cases.

Saved reference results (no dates) fill single roles only. Differences in engine build or
kernel identity between an opening and a closing run are recorded as notes (A8): the answer
then treats them as a model change, never silently.

Only official runs fill a role. Runs the agents built from another run (a chain step or a
ladder point records its `parent_run_ids`) never do. For the valuation roles, when the engine
names its registered templates' official runs (`valuation-engine.list_templates`,
`source_run_id`), only those qualify, so a counterfactual or a chain step on the closing date
is never taken for the closing valuation.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langgraph.runtime import Runtime

from avk_agents.agents.context import NodeRun
from avk_agents.agents.gateway import ToolCallFailed, ToolContext
from avk_agents.agents.offline.planner import MAX_PRODUCTS
from avk_agents.agents.runtime import AgentRuntime, BudgetExhausted
from avk_agents.agents.state import AnalysisState, Scope
from avk_agents.agents.tools import DATA, ENGINE
from avk_agents.schemas.provenance import RunRef, SavedRunRef
from avk_agents.schemas.tools import TemplateRef

AnyRun = RunRef | SavedRunRef

ROLE_TYPES: dict[str, tuple[tuple[str, str], ...]] = {
    # family -> (run type, role prefix) pairs it needs
    "movement_driver:reserving": (("Valuation", "valuation"),),
    "movement_driver:be": (("Valuation", "valuation"),),
    "movement_driver:mc": (("Valuation", "valuation"),),
    "movement_driver:ifrs": (("IFRS17", "ifrs_rollforward"),),
    "movement_driver:capital": (("StressCapital", "capital"),),
    "cross_basis": (
        ("IFRS17", "ifrs_rollforward"),
        ("StressCapital", "capital"),
        ("Valuation", "valuation"),
    ),
    "asymmetry": (
        ("Valuation", "valuation"),
        ("StressCapital", "capital"),
        ("Sensitivities", "sensitivities"),
    ),
}


def _completed(runs: Sequence[AnyRun]) -> list[RunRef]:
    dated = [r for r in runs if isinstance(r, RunRef) and r.status == "completed"]
    return sorted(dated, key=lambda r: (r.valuation_date, r.created_at), reverse=True)


def pair(runs: Sequence[AnyRun]) -> tuple[RunRef | None, RunRef | None]:
    """(opening, closing): the latest run, and the latest earlier-dated run of its lineage.

    With no earlier-dated run, an earlier-created official run on the same date and of the
    same template lineage opens the pair: a same-date restatement under a changed basis (the
    planted-driver books of plan 14), whose data step is then empty."""
    dated = _completed(runs)
    if not dated:
        return None, None
    closing = dated[0]
    earlier = [r for r in dated if r.valuation_date < closing.valuation_date]
    same_lineage = [r for r in earlier if r.assumption_set_id == closing.assumption_set_id]
    candidates = same_lineage or earlier
    if not candidates and closing.template_lineage:
        candidates = [
            r
            for r in dated[1:]
            if r.valuation_date == closing.valuation_date
            and r.template_lineage == closing.template_lineage
            and r.created_at < closing.created_at
        ]
    return (candidates[0] if candidates else None), closing


def comparability(product: str, opening: RunRef, closing: RunRef, what: str) -> list[str]:
    notes: list[str] = []
    if opening.engine_build != closing.engine_build:
        notes.append(
            f"The {what} runs of {product} were produced by different engine builds; "
            "the difference is a model-change step."
        )
    if opening.kernel_identities.get(product) != closing.kernel_identities.get(product):
        notes.append(f"The {what} runs of {product} use different kernel identities.")
    return notes


async def _list(
    run: NodeRun,
    ctx: ToolContext,
    cache: dict[tuple[str | None, str], list[AnyRun]],
    product: str | None,
    run_type: str,
) -> list[AnyRun]:
    key = (product, run_type)
    if key not in cache:
        arguments: dict[str, Any] = {"run_type": run_type, "limit": 50}
        if product is not None:
            arguments["product"] = product
        try:
            cache[key] = list(await run.call(ctx, DATA, "list_runs", arguments))
        except ToolCallFailed:
            cache[key] = []
    return cache[key]


async def _officials(
    run: NodeRun, ctx: ToolContext, cache: dict[str, set[str] | None], product: str
) -> set[str] | None:
    """The official runs of the product's registered templates, or None when none is known."""
    if product not in cache:
        try:
            templates: list[TemplateRef] = await run.call(
                ctx, ENGINE, "list_templates", {"product": product}
            )
        except ToolCallFailed:
            templates = []
        cache[product] = {t.source_run_id for t in templates if t.source_run_id} or None
    return cache[product]


def _official_only(runs: Sequence[AnyRun], officials: set[str] | None) -> list[AnyRun]:
    """Saved references and official engine runs: no run derived from another, and only the
    templates' official runs when those are known."""
    kept: list[AnyRun] = []
    for ref in runs:
        if isinstance(ref, RunRef) and (
            ref.parent_run_ids or (officials is not None and ref.run_id not in officials)
        ):
            continue
        kept.append(ref)
    return kept


def _record_commit(commits: dict[str, str], *runs: AnyRun | None) -> None:
    """The engine commit of each chosen run: methodology is cited at it (A10)."""
    for found in runs:
        if isinstance(found, RunRef) and found.engine_commit:
            commits[found.run_id] = found.engine_commit


async def scope_resolver(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "scope_resolver")
    ctx = run.tools()
    scope = Scope(**state.get("scope", {}))
    family = scope.get("family", "")
    key = (
        f"{family}:{scope.get('measure_family', 'reserving')}"
        if family == "movement_driver"
        else family
    )
    needs = ROLE_TYPES.get(key, ())
    cache: dict[tuple[str | None, str], list[AnyRun]] = {}
    templates: dict[str, set[str] | None] = {}
    products = list(scope.get("products", []))
    capabilities = run.runtime.capabilities
    try:
        if not products and needs:
            first_type = needs[0][0]
            runs = await _list(run, ctx, cache, None, first_type)
            found = sorted({str(p) for r in runs for p in r.products if p in capabilities.products})
            products = list(found[:MAX_PRODUCTS])
        run_ids: dict[str, str] = dict(scope.get("run_ids", {}))
        dates: dict[str, str] = dict(scope.get("dates", {}))
        cases: dict[str, list[str]] = dict(scope.get("cases", {}))
        commits: dict[str, str] = dict(scope.get("commits", {}))
        notes = list(scope.get("notes", []))
        for product in products:
            for run_type, role in needs:
                if run_type == "Sensitivities" and not capabilities.product(product).native_cases:
                    continue
                if run_type not in capabilities.product(product).run_types:
                    continue
                runs = await _list(run, ctx, cache, product, run_type)
                runs = [r for r in runs if product in r.products]
                officials = (
                    await _officials(run, ctx, templates, product) if role == "valuation" else None
                )
                runs = _official_only(runs, officials)
                if role in ("valuation", "capital"):
                    opening, closing = pair(runs)
                    if closing is None:
                        saved = [r for r in runs if isinstance(r, SavedRunRef)]
                        if saved and role == "capital":
                            run_ids[f"{product}:capital"] = saved[0].run_id
                        if saved and role == "valuation":
                            run_ids[f"{product}:closing_valuation"] = saved[0].run_id
                        continue
                    run_ids[f"{product}:closing_{role}"] = closing.run_id
                    _record_commit(commits, closing, opening)
                    dates[f"{product}:closing_{role}"] = closing.valuation_date.isoformat()
                    if role == "capital":
                        run_ids[f"{product}:capital"] = closing.run_id
                    if opening is not None:
                        run_ids[f"{product}:opening_{role}"] = opening.run_id
                        dates[f"{product}:opening_{role}"] = opening.valuation_date.isoformat()
                        notes += comparability(product, opening, closing, role)
                else:
                    latest = _completed(runs)
                    chosen: AnyRun | None = latest[0] if latest else (runs[0] if runs else None)
                    if chosen is None:
                        continue
                    run_ids[f"{product}:{role}"] = chosen.run_id
                    _record_commit(commits, chosen)
                    if isinstance(chosen, RunRef):
                        dates[f"{product}:{role}"] = chosen.valuation_date.isoformat()
                    cases[f"{product}:{role}"] = list(chosen.cases)
    except BudgetExhausted:
        return run.update(
            status="insufficient_evidence",
            reason="the tool-call budget ran out while resolving the runs",
        )
    scope["products"] = products
    scope["run_ids"] = run_ids
    scope["dates"] = dates
    scope["cases"] = cases
    scope["commits"] = commits
    scope["notes"] = list(dict.fromkeys(notes))
    run.emit("scope", "runs resolved", {"scope": dict(scope)})
    return run.update(scope=scope)


def route_scope(state: AnalysisState) -> str:
    return "finalise" if state.get("status") == "insufficient_evidence" else "planner"
