"""Resolve official runs and ask before choosing between eligible pairs.

Saved reference results (no dates) fill single roles only. Differences in engine build or
kernel identity between an opening and a closing run are recorded as notes (A8): the answer
then treats them as a model change, never silently.

Automatic roles exclude research runs. A person can explicitly select a research valuation.
Template sources still govern automatic valuation roles when the engine names them.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from avk_agents.agents.context import NodeRun
from avk_agents.agents.gateway import ToolCallFailed, ToolContext, ToolGateway, validate
from avk_agents.agents.interrupts import answer, pending
from avk_agents.agents.nodes.intake import BASIS_WORDS, CONTEXT_ONLY, products_phrase, scope_from
from avk_agents.agents.offline.planner import MAX_PRODUCTS, reserve_measures
from avk_agents.agents.runtime import AgentRuntime, BudgetExhausted
from avk_agents.agents.selection import (
    LATEST,
    RUN_ID,
    bind,
    identity,
    invalid_pair,
    matches_by_date,
    official_ids,
    selection_digest,
)
from avk_agents.agents.state import AnalysisState, Scope
from avk_agents.agents.tools import DATA, ENGINE
from avk_agents.schemas.decisions import RunStanding, Standing
from avk_agents.schemas.plan import ApprovalRecord
from avk_agents.schemas.provenance import RunRef, SavedRunRef, canonical_json, sha256_hex
from avk_agents.schemas.selection import BoundSelection, RunSelection
from avk_agents.schemas.tools import TemplateRef
from avk_agents.semantic.registry import SemanticLayer

AnyRun = RunRef | SavedRunRef

ROLE_TYPES: dict[str, tuple[tuple[str, str], ...]] = {
    # family -> (run type, role prefix) pairs it needs
    "movement_driver:reserving": (("Valuation", "valuation"),),
    "movement_driver:be": (("Valuation", "valuation"),),
    "movement_driver:bel": (("Valuation", "valuation"),),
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
    candidates = _openings(dated[1:], closing)
    return (candidates[0] if candidates else None), closing


def _openings(dated: list[RunRef], closing: RunRef) -> list[RunRef]:
    earlier = [r for r in dated if r.valuation_date < closing.valuation_date]
    same_lineage = [r for r in earlier if r.assumption_set_id == closing.assumption_set_id]
    candidates = same_lineage or earlier
    if not candidates and closing.template_lineage:
        candidates = [
            r
            for r in dated
            if r.valuation_date == closing.valuation_date
            and r.template_lineage == closing.template_lineage
            and r.created_at < closing.created_at
        ]
    return candidates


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
    limit: int = 50,
) -> list[AnyRun]:
    key = (product, run_type)
    if key not in cache:
        arguments: dict[str, Any] = {"run_type": run_type, "limit": limit}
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
        cache[product] = official_ids(templates)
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


async def read_standings(gateway: ToolGateway, run_ids: Iterable[str]) -> dict[str, RunStanding]:
    """What was decided about each run, as the engine reports it now."""
    ids = sorted(run_ids)
    raw = await gateway.call(ENGINE, "get_run_standing", {"run_ids": ids}) if ids else {}
    found: dict[str, RunStanding] = validate(ENGINE, "get_run_standing", raw)
    return found


async def _standings(run: NodeRun, ctx: ToolContext, refs: Sequence[AnyRun]) -> dict[str, Standing]:
    ids = sorted({r.run_id for r in refs if isinstance(r, RunRef)})
    if not ids:
        return {}
    try:
        result: dict[str, RunStanding] = await run.call(
            ctx, ENGINE, "get_run_standing", {"run_ids": ids}, counted=False
        )
    except ToolCallFailed:
        return {}
    return {run_id: found.standing for run_id, found in result.items()}


STANDING_WORDS: dict[Standing | None, str] = {
    "research": "is a research run that no reviewer has made official",
    "unrecorded": "was stored without a recorded decision about its basis",
    None: "has no standing the engine could confirm",
}


def _record_explicit_standing(scope: Scope, name: str, standing: Standing | None) -> None:
    """Note a run the person chose that is not official. Notes reach the draft, which may hold
    no free digit, so the run is named by its role rather than its id."""
    if standing != "official":
        scope["notes"].append(f"The selected {name} run {STANDING_WORDS[standing]}.")


LOCAL_CHANGES = (
    "This AVK has changes that are not committed. Definitions are quoted from its last commit."
)


def _record_commit(commits: dict[str, str], *runs: AnyRun | None) -> None:
    """The engine commit of each chosen run: methodology is cited at it (A10)."""
    for found in runs:
        if isinstance(found, RunRef) and found.engine_commit:
            commits[found.run_id] = found.engine_commit.removesuffix("+dirty")


def _pairs(runs: Sequence[AnyRun]) -> list[tuple[RunRef, RunRef]]:
    """Newest closings first, with the same opening preference as pair."""
    dated = _completed(runs)
    return [(a, b) for i, b in enumerate(dated) for a in _openings(dated[i + 1 :], b)]


def _automatic(pairs: list[tuple[RunRef, RunRef]], question: str) -> bool:
    if len(pairs) <= 1:
        return True
    a, b = pairs[0]
    return (
        bool(LATEST.search(question))
        and sum(
            (x.valuation_date, y.valuation_date) == (a.valuation_date, b.valuation_date)
            for x, y in pairs
        )
        == 1
    )


def _ask(
    run: NodeRun,
    state: AnalysisState,
    role: str,
    title: str,
    options: list[tuple[str, str]],
    selection: BoundSelection | None,
) -> dict[str, Any]:
    count = state.get("run_cards", 0)
    if count >= 3:
        return run.update(status="insufficient_evidence", reason="The runs are still unclear.")
    card = pending(
        "clarify_scope",
        title,
        {
            "ambiguity": title,
            "run_role": role,
            "interpretations": [
                {"key": key, "label": label, "description": title, "default": i == 0}
                for i, (key, label) in enumerate(options[:6])
            ],
            "free_text": True,
        },
        ["choice"],
        thread_id=run.thread_id,
        key=f"runs:{count}",
    )
    run.emit("interrupt", title, card)
    return run.update(
        pending=card, status="awaiting_human", run_cards=count + 1, selection=selection
    )


def clarify_runs(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    reply = answer(interrupt(state["pending"]))
    run = NodeRun(state, runtime, "clarify_runs")
    card = state["pending"]
    assert card is not None
    payload = card["payload"]
    role = payload["run_role"]
    value = reply["value"]
    choice = value.get("choice") or value.get("text")
    key = next(
        (o["key"] for o in payload["interpretations"] if choice in (o["key"], o["label"])), ""
    )
    if role.split(":")[-1] == "valuation" and not key:
        a, b = value.get("opening_run_id"), value.get("closing_run_id")
        if all(isinstance(k, str) and RUN_ID.fullmatch(k) for k in (a, b)):
            key = f"{a}:{b}"
    choices = {**state.get("run_choices", {}), role: key}
    user = reply["user"] or state.get("user", {})
    record = ApprovalRecord(
        interrupt="clarify_scope",
        decision="choice",
        decided_by=str(user.get("user_id") or user.get("id") or "unknown"),
        role=str(user.get("role", "requester")),
        decided_at=run.runtime.clock(),
        note=key or "No matching run choice",
    )
    return run.update(approvals=[record], pending=None, status="running", run_choices=choices)


async def _verify(
    run: NodeRun, ctx: ToolContext, selected: RunSelection, digest: str, *, counted: bool = True
) -> tuple[RunRef, RunRef] | None:
    """Both runs as the engine reports them now, or None when either changed or is out of reach."""

    async def engine(tool: str, **arguments: str) -> Any:
        return await run.call(ctx, ENGINE, tool, arguments, counted=counted)

    try:
        a: RunRef = await engine("get_run", run_id=selected.opening_run_id)
        b: RunRef = await engine("get_run", run_id=selected.closing_run_id)
    except ToolCallFailed:
        return None
    if (
        invalid_pair(selected, a, b, None)
        or selection_digest(selected, identity(a), identity(b)) != digest
    ):
        return None
    return a, b


def _digest(ref: AnyRun) -> str:
    return sha256_hex(canonical_json(ref.model_dump(mode="json")))


async def read_runs(gateway: ToolGateway, run_ids: Iterable[str]) -> dict[str, AnyRun] | None:
    """The runs as the caller may read them now, or None when any is out of reach.

    Nothing is recorded, so a thread can be checked each time it is read.
    """
    found: dict[str, AnyRun] = {}
    for run_id in sorted(set(run_ids)):
        try:
            ref = validate(
                ENGINE, "get_run", await gateway.call(ENGINE, "get_run", {"run_id": run_id})
            )
        except ToolCallFailed:
            arguments = {"kind": "saved_reference", "run_id": run_id}
            try:
                saved = validate(
                    DATA, "list_runs", await gateway.call(DATA, "list_runs", arguments)
                )
            except ToolCallFailed:
                return None
            ref = next(
                (r for r in saved if isinstance(r, SavedRunRef) and r.run_id == run_id), None
            )
        if (
            not isinstance(ref, (RunRef, SavedRunRef))
            or ref.run_id != run_id
            or (isinstance(ref, RunRef) and ref.status != "completed")
        ):
            return None
        found[run_id] = ref
    return found


def state_runs(state: AnalysisState) -> set[str]:
    """Every run the thread resolved or read evidence from."""
    runs = set(state.get("scope", {}).get("run_ids", {}).values())
    for item in (state.get("evidence") or {}).values():
        runs.update(item.provenance.run_ids)
    return runs


async def selection_holds(gateway: ToolGateway, state: AnalysisState) -> bool:
    """Whether every run behind the figures is still readable and is the one first resolved."""
    scope, bound = state.get("scope", {}), state.get("selection")
    ids = scope.get("run_ids", {})
    expected = dict(scope.get("run_digests", {}))
    for job in state.get("compute", {}).values():
        for raw in job.completed_runs:
            try:
                ref = RunRef.model_validate(raw)
            except ValueError:
                return False
            digest = _digest(ref)
            if expected.setdefault(ref.run_id, digest) != digest:
                return False
    required = state_runs(state)
    if not required <= expected.keys():
        return False
    current = await read_runs(gateway, required)
    if current is None or any(_digest(ref) != expected[key] for key, ref in current.items()):
        return False
    try:
        pairs = [(bound.selection, bound.digest)] if bound else []
        if not bound:
            for product, digest in scope.get("selection_digests", {}).items():
                pairs.append(
                    (
                        RunSelection(
                            kind="run_pair",
                            product=product,
                            opening_run_id=ids[f"{product}:opening_valuation"],
                            closing_run_id=ids[f"{product}:closing_valuation"],
                            workspace_id=state.get("workspace_id"),
                        ),
                        digest,
                    )
                )
        for selected, digest in pairs:
            a, b = current[selected.opening_run_id], current[selected.closing_run_id]
            if not isinstance(a, RunRef) or not isinstance(b, RunRef):
                return False
            officials = None
            if not bound:
                raw = await gateway.call(ENGINE, "list_templates", {"product": selected.product})
                officials = official_ids(validate(ENGINE, "list_templates", raw))
                standings = await read_standings(gateway, (a.run_id, b.run_id))
                if len(standings) != 2 or any(
                    found.standing == "research" for found in standings.values()
                ):
                    return False
            if (
                invalid_pair(selected, a, b, officials)
                or selection_digest(selected, identity(a), identity(b)) != digest
            ):
                return False
    except (ToolCallFailed, KeyError, ValueError):
        return False
    return True


def _clear_runs(scope: Scope) -> None:
    """Start the run roles again, keeping the notes already made about the question."""
    scope["run_ids"], scope["dates"], scope["cases"], scope["commits"] = {}, {}, {}, {}
    scope["selection_digests"] = {}
    scope["run_digests"] = {}
    scope["notes"] = list(scope.get("notes", []))


def _record(scope: Scope, product: str, role: str, ref: AnyRun) -> None:
    key = f"{product}:{role}"
    scope["run_ids"][key] = ref.run_id
    scope["run_digests"][ref.run_id] = _digest(ref)
    if role == "closing_capital":
        scope["run_ids"][f"{product}:capital"] = ref.run_id
    if role in ("sensitivities", "ifrs_rollforward"):
        scope["cases"][key] = list(ref.cases)
    if isinstance(ref, RunRef):
        scope["dates"][key] = ref.valuation_date.isoformat()
        _record_commit(scope["commits"], ref)
        if (ref.engine_commit or "").endswith("+dirty"):
            scope["notes"].append(LOCAL_CHANGES)


def _record_pair(scope: Scope, product: str, role: str, a: RunRef, b: RunRef) -> None:
    _record(scope, product, f"opening_{role}", a)
    _record(scope, product, f"closing_{role}", b)
    scope["notes"] += comparability(product, a, b, role)
    if role == "valuation" or "period" not in scope:
        scope["period"] = [a.valuation_date.isoformat(), b.valuation_date.isoformat()]


async def _selected_roles(
    run: NodeRun,
    ctx: ToolContext,
    state: AnalysisState,
    scope: Scope,
    bound: BoundSelection,
    needs: tuple[tuple[str, str], ...],
) -> dict[str, Any] | None:
    product = bound.selection.product
    refs = await _verify(run, ctx, bound.selection, bound.digest)
    if refs is None or (
        state.get("workspace_id") and bound.selection.workspace_id != state["workspace_id"]
    ):
        return run.update(
            status="insufficient_evidence",
            reason="A selected valuation changed or is unavailable. Select the runs again.",
        )
    a, b = refs
    _record_pair(scope, product, "valuation", a, b)
    standing = await _standings(run, ctx, refs)
    for name, ref in (("opening valuation", a), ("closing valuation", b)):
        _record_explicit_standing(scope, name, standing.get(ref.run_id))
    scope["products"] = [product]
    if bound.selection.measure:
        scope["measures"] = [bound.selection.measure]
    capabilities = run.runtime.capabilities.product(product)
    for run_type, role in needs:
        if role == "valuation" or (role == "sensitivities" and not capabilities.native_cases):
            continue
        runs = _completed(await _list(run, ctx, {}, product, run_type, limit=500))
        standing = await _standings(run, ctx, runs)
        targets = (
            [("opening_capital", a), ("closing_capital", b)] if role == "capital" else [(role, b)]
        )
        found: list[RunRef] = []
        for name, anchor in targets:
            matches = matches_by_date(runs, anchor, run_type)
            choice = state.get("run_choices", {}).get(f"{product}:{name}")
            chosen = next((r for r in matches if r.run_id == choice), None)
            automatic = [r for r in matches if standing.get(r.run_id) in ("official", "unrecorded")]
            if matches and not chosen and (len(automatic) != 1 or choice is not None):
                title = f"Which {name.replace('_', ' ')} run should be used?"
                return _ask(
                    run,
                    state,
                    f"{product}:{name}",
                    title,
                    [(r.run_id, f"{product} {r.valuation_date} {r.run_id[-8:]}") for r in matches],
                    bound,
                )
            if not matches:
                scope["notes"].append(
                    f"No {name.replace('_', ' ')} run matched the selected valuations."
                )
                continue
            ref = chosen or automatic[0]
            if chosen is not None:
                _record_explicit_standing(scope, name.replace("_", " "), standing.get(ref.run_id))
            found.append(ref)
            _record(scope, product, name, ref)
        if role == "capital" and len(found) == 2:
            scope["notes"] += comparability(product, found[0], found[1], role)
    return None


def _readable_basis(scope: Scope, semantic: SemanticLayer) -> None:
    """Every product has a best-estimate reserve: it stands in, and the answer says so, where a
    product has no statutory reserve or best-estimate liability that the agents can read."""
    asked = scope.get("measure_family", "reserving")
    if scope.get("family") != "movement_driver" or asked not in ("reserving", "bel"):
        return
    if all(reserve_measures(semantic, product, asked) for product in scope.get("products", [])):
        return
    scope["measure_family"] = "be"
    reading = scope["interpretation"].replace(CONTEXT_ONLY, "")
    scope["interpretation"] = reading.replace(BASIS_WORDS[asked], BASIS_WORDS["be"])
    name = "statutory reserve" if asked == "reserving" else "best-estimate liability"
    scope["notes"] = [
        *scope.get("notes", []),
        f"The agents have no {name} of this product to read. This is its best-estimate reserve.",
    ]


async def scope_resolver(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "scope_resolver")
    ctx = run.tools()
    scope = Scope(**state.get("scope", {}))
    _readable_basis(scope, run.runtime.semantic)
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
    bound = state.get("selection")
    choices = state.get("run_choices", {})
    if bound and any(p != bound.selection.product for p in products):
        if choices.get("product") == "question":
            bound = None
        elif choices.get("product") == "keep":
            intake = state.get("intake")
            if intake:
                scope = scope_from(
                    intake.model_copy(update={"products": (bound.selection.product,)}),
                    state["question"],
                )
        else:
            return _ask(
                run,
                state,
                "product",
                "Which product should be used?",
                [
                    ("keep", f"Keep the selected {bound.selection.product} runs"),
                    ("question", f"Use {', '.join(products)} from the question"),
                ],
                bound,
            )
    _clear_runs(scope)
    try:
        if not bound and not products and needs:
            first_type = needs[0][0]
            runs = await _list(run, ctx, cache, None, first_type)
            found = sorted({str(p) for r in runs for p in r.products if p in capabilities.products})
            products = list(found[:MAX_PRODUCTS])
        scope["products"] = products
        ordered = sorted(products, key=lambda p: not any(k.startswith(f"{p}:") for k in choices))
        for product in ordered:
            if bound:
                break
            for run_type, role in needs:
                if run_type == "Sensitivities" and not capabilities.product(product).native_cases:
                    continue
                if run_type not in capabilities.product(product).run_types:
                    continue
                runs = await _list(run, ctx, cache, product, run_type)
                runs = [r for r in runs if product in r.products]
                standing = await _standings(run, ctx, runs)
                eligible = [
                    r
                    for r in runs
                    if isinstance(r, SavedRunRef)
                    or standing.get(r.run_id) in ("official", "unrecorded")
                ]
                officials = (
                    await _officials(run, ctx, templates, product) if role == "valuation" else None
                )
                runs = _official_only(eligible, officials)
                dated = _completed(runs)
                if not dated:
                    saved = next((r for r in runs if isinstance(r, SavedRunRef)), None)
                    if saved:
                        _record(
                            scope,
                            product,
                            "closing_valuation" if role == "valuation" else role,
                            saved,
                        )
                    continue
                if role not in ("valuation", "capital"):
                    _record(scope, product, role, dated[0])
                    continue
                pairs = _pairs(dated)
                if not pairs:
                    _record(scope, product, f"closing_{role}", dated[0])
                    continue
                pick = choices.get(f"{product}:{role}")
                chosen = next(((a, b) for a, b in pairs if f"{a.run_id}:{b.run_id}" == pick), None)
                if role == "valuation" or needs == (("StressCapital", "capital"),):
                    if chosen is None and (
                        pick is not None or not _automatic(pairs, state["question"])
                    ):
                        options = [
                            (
                                f"{a.run_id}:{b.run_id}",
                                f"{product} {a.valuation_date} to {b.valuation_date} "
                                f"({a.run_id[-8:]}, {b.run_id[-8:]})",
                            )
                            for a, b in pairs[:6]
                        ]
                        return _ask(
                            run,
                            state,
                            f"{product}:{role}",
                            f"Which {role} runs should be compared?",
                            options,
                            None,
                        )
                opening, closing = chosen or pairs[0]
                if role == "valuation":
                    selected = RunSelection(
                        kind="run_pair",
                        product=product,
                        opening_run_id=opening.run_id,
                        closing_run_id=closing.run_id,
                        workspace_id=state.get("workspace_id"),
                    )
                    if chosen:
                        bound = bind(selected, opening, closing, "clarified")
                        scope = Scope(**state.get("scope", {}))
                        _clear_runs(scope)
                        others = [p for p in products if p != product]
                        if others:
                            scope["notes"].append(
                                f"This answer covers {products_phrase((product,))} only. Ask a "
                                f"separate question about {products_phrase(tuple(others))}."
                            )
                        break
                    scope["selection_digests"][product] = selection_digest(
                        selected, identity(opening), identity(closing)
                    )
                _record_pair(scope, product, role, opening, closing)
        if bound:
            pending_update = await _selected_roles(run, ctx, state, scope, bound, needs)
            if pending_update:
                return pending_update
            description = {
                "request": "the selected valuations",
                "thread": "the valuations selected earlier in this thread",
                "clarified": "the valuations selected during clarification",
                "question": "the valuations named in the question",
            }
            scope["interpretation"] = (
                scope.get("interpretation", "")
                + f" The comparison uses {description[bound.source]}."
            )
        elif scope.get("period"):
            scope["interpretation"] = (
                scope.get("interpretation", "")
                + " The comparison uses the latest pair of valuations that can be compared."
            )
    except BudgetExhausted:
        return run.update(
            status="insufficient_evidence",
            reason="the tool-call budget ran out while resolving the runs",
        )
    scope["notes"] = list(dict.fromkeys(scope["notes"]))
    run.emit("scope", "runs resolved", {"scope": dict(scope)})
    return run.update(scope=scope, selection=bound)


def route_scope(state: AnalysisState) -> str:
    if state.get("pending"):
        return "clarify_runs"
    return "finalise" if state.get("status") == "insufficient_evidence" else "planner"
