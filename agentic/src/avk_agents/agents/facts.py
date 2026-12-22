"""Audit facts: what trusted tool results establish for the audit gate (plan 8.6).

interfaces.md section 6 ("WP5 runtime inputs") asks the runtime to build `AuditScope` from
trusted tool results, never from model output. Facts are collected in two places:

- the tool-result guard derives them from every validated result (`from_result`): driver ranks
  from `attribution.rank_drivers` (tied drivers get no rank), closure proofs from
  `identities.check_sum`, `attribution.sequential` and `get_rollforward`, cell sizes and
  variant names from `attribute_movement`, a shared template lineage for runs `compare_runs`
  reports comparable, AoC step names, the runs a completed job produced, and the runs a
  `crossbasis.bridge` reconciles on both bases;
- a recipe adds what only it knows (`Work.fact`): an AoC chain or shock ladder, its official
  endpoints and their parity verdicts, and the lineage of runs built from a template.

Facts are plain JSON in the graph state (`audit_facts`), so they survive a checkpoint, and
`audit_scope` turns them, with the thread scope, into the `AuditScope` of one audit.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from avk_agents.governance.audit import AuditScope
from avk_agents.schemas.data import Waterfall
from avk_agents.schemas.engine import JobStatus
from avk_agents.schemas.provenance import EvidenceItem, canonical_json
from avk_agents.schemas.tools import AnalyticResult, AttributionResult, ComparisonResult

Facts = dict[str, Any]

LISTS = (
    "allowed_run_ids",
    "variant_names",
    "aoc_step_names",
    "grouped_evidence_ids",
    "lineage_groups",
    "cross_basis_pairs",
    "model_change_pairs",
    "counterfactual_run_ids",
)
MAPS = (
    "driver_ranks",
    "closure",
    "cell_sizes",
    "run_document_commits",
    "official_run_ids",
    "chains",
    # product -> the chained AoC bridge as ledger ids (opening, steps, closing, residual), which
    # the renderer shows as the answer's AoC waterfall (interfaces.md 7, `extra.aoc_waterfall`).
    "aoc_bridges",
)
# Parity verdicts of compare_runs, as reproduction proof verdicts (plan 8.6 A6).
REPRODUCTION = {"identical": "bitwise", "within_tolerance": "within_tolerance"}


def merge_facts(a: Facts, b: Facts) -> Facts:
    """State reducer: maps merge key by key, lists keep first-seen order without duplicates."""
    out = dict(a)
    for key, value in b.items():
        if key in MAPS:
            out[key] = {**out.get(key, {}), **value}
        elif key in LISTS:
            seen = {canonical_json(v) for v in out.get(key, [])}
            merged = list(out.get(key, []))
            for entry in value:
                marker = canonical_json(entry)
                if marker not in seen:
                    seen.add(marker)
                    merged.append(entry)
            out[key] = merged
        else:
            out[key] = value
    return out


def closure(ids: Iterable[str], closes: bool, residual_id: str | None = None) -> Facts:
    proof = {"closes": closes, "residual_id": None if closes else residual_id}
    return {"closure": {key: proof for key in ids}}


def lineage(runs: Sequence[str]) -> Facts:
    """Runs that share one template lineage (A8), as established by a trusted result."""
    unique = list(dict.fromkeys(runs))
    return {"lineage_groups": [unique]} if len(unique) >= 2 else {}


def chain(
    kind: str,
    runs: Sequence[str],
    officials: Mapping[str, str],
    proofs: Sequence[tuple[str, str, str]],
    *,
    product: str | None = None,
) -> Facts:
    """An agent-built AoC chain or shock ladder: its runs in execution order, the official runs
    its endpoints must reproduce (`official_opening` and `official_closing`, or
    `official_base`), and the parity verdict of each (candidate, official) pair (A6).

    Chains are keyed `<kind>:<product>` when the product is given (WP17), so the chains of
    several products, and an AoC chain beside a shock ladder, are all kept for the audit."""
    return {
        "chains": {
            kind if product is None else f"{kind}:{product}": {
                "kind": kind,
                "runs": list(runs),
                "officials": dict(officials),
                "proofs": [list(proof) for proof in proofs],
            }
        },
        "allowed_run_ids": list(dict.fromkeys([*runs, *officials.values()])),
    }


def _filters(item: EvidenceItem, key: str) -> str | None:
    return item.filters.get(key)


def from_result(tool: str, arguments: Mapping[str, Any], value: Any) -> Facts:
    """Facts a validated tool result establishes on its own (plan 8.6)."""
    facts: Facts = {}
    if isinstance(value, ComparisonResult) and value.comparable:
        facts = merge_facts(facts, lineage([value.run_a, value.run_b]))
    elif isinstance(value, AttributionResult):
        cells = {c.contribution.evidence_id: c.policies for c in value.contributions}
        grouped = []
        if value.other_attributable is not None:
            key = value.other_attributable.evidence_id
            grouped.append(key)
            cells[key] = value.other_policies
        if value.suppressed is not None:
            key = value.suppressed.evidence_id
            grouped.append(key)
            if value.suppressed_policies is not None:
                cells[key] = value.suppressed_policies
        facts = {
            "cell_sizes": cells,
            "grouped_evidence_ids": grouped,
            "variant_names": sorted({c.key for c in value.contributions} - {"other"}),
        }
    elif isinstance(value, Waterfall):
        facts = closure((step.evidence_id for step in value.steps), value.closes)
    elif isinstance(value, JobStatus) and value.state == "completed":
        facts = {"allowed_run_ids": [ref.run_id for ref in value.completed_runs]}
    elif isinstance(value, AnalyticResult):
        facts = _analytic(value, arguments)
    return facts


def _analytic(result: AnalyticResult, arguments: Mapping[str, Any]) -> Facts:
    items = result.evidence
    if result.function == "identities.check_sum":
        residuals = [i for i in items if _filters(i, "component") == "residual"]
        if not residuals:
            return {}
        first = residuals[0]
        holds = _filters(first, "holds") == "true"
        total = list(result.parents[:1])
        return closure([first.evidence_id, *total], holds, first.evidence_id)
    if result.function == "attribution.sequential":
        residual = next((i for i in items if _filters(i, "step") == "Unexplained"), None)
        telescopes = residual is not None and _filters(residual, "telescopes") == "true"
        names = [
            step
            for i in items
            if (step := _filters(i, "step")) is not None and step not in ("Total", "Unexplained")
        ]
        return merge_facts(
            closure(
                [i.evidence_id for i in items],
                telescopes,
                residual.evidence_id if residual is not None else None,
            ),
            {"aoc_step_names": names},
        )
    if result.function == "attribution.rank_drivers":
        params = arguments.get("params") or {}
        names = list(params.get("labels") or params.get("names") or [])
        parents = list(result.parents)
        by_name = dict(zip(names, parents, strict=False))
        ranks: dict[str, int] = {}
        for item in items:
            name, rank = _filters(item, "driver"), _filters(item, "rank")
            if name is None or rank is None or not rank.isdecimal():
                continue
            if _filters(item, "tied") == "true":
                continue  # a tie makes no unique rank-one assertion (interfaces.md 6)
            if name in by_name:
                ranks[by_name[name]] = int(rank)
        return {"driver_ranks": ranks}
    if result.function == "crossbasis.bridge":
        # A bridge that reconciles each basis on its own terms (an unexplained row on both
        # sides, so nothing is hidden) identifies the runs it spans as one cross-basis set:
        # A8 then accepts a claim across those run types, and only across those runs.
        sides = {_filters(i, "basis") for i in items if _filters(i, "step") == "Unexplained"}
        if not {"ifrs", "sii"} <= sides:
            return {}
        runs = sorted({run for item in items for run in item.provenance.run_ids})
        return {"cross_basis_pairs": [[a, b] for n, a in enumerate(runs) for b in runs[n + 1 :]]}
    return {}


def _lineages(groups: Sequence[Sequence[str]]) -> dict[str, str]:
    """Union of the lineage groups; each run maps to its group's smallest run id."""
    parent: dict[str, str] = {}

    def find(run: str) -> str:
        parent.setdefault(run, run)
        while parent[run] != run:
            parent[run] = parent[parent[run]]
            run = parent[run]
        return run

    for group in groups:
        for run in group[1:]:
            a, b = find(group[0]), find(run)
            if a != b:
                parent[max(a, b)] = min(a, b)
    return {run: "lineage:" + find(run) for run in parent}


def _roles(run_ids: Mapping[str, str]) -> dict[str, str]:
    """Scope roles keyed `<product>:<role>`; a role used by one product only drops the prefix,
    so the audit finds `opening_valuation` and the other roles it looks up."""
    roles: dict[str, str] = {}
    counts: dict[str, int] = {}
    for key in run_ids:
        role = key.split(":", 1)[-1]
        counts[role] = counts.get(role, 0) + 1
    for key, run in run_ids.items():
        role = key.split(":", 1)[-1]
        roles[role if counts[role] == 1 else key] = run
    return roles


def audit_scope(scope: Mapping[str, Any], facts: Mapping[str, Any]) -> AuditScope:
    """The `AuditScope` of one audit (raises when a fact does not validate)."""
    return AuditScope.model_validate(scope_fields(scope, facts))


def _chain_scope(kind: str, entry: Mapping[str, Any]) -> dict[str, Any]:
    """One chain's `ChainScope` fields: the endpoint pairs its kind requires (§8.6 A6)."""
    officials: Mapping[str, str] = entry.get("officials", {})
    runs = tuple(entry.get("runs", ()))
    pairs: tuple[tuple[str, str], ...] = ()
    if kind == "aoc" and runs and {"official_opening", "official_closing"} <= set(officials):
        pairs = (
            (runs[0], officials["official_opening"]),
            (runs[-1], officials["official_closing"]),
        )
    elif kind == "shock" and runs and "official_base" in officials:
        pairs = ((runs[0], officials["official_base"]),)
    return {
        "kind": kind,
        "run_ids": runs,
        "officials": dict(officials),
        "reproduction_pairs": pairs,
        "reproduction": tuple(
            {"candidate": c, "official": o, "verdict": v} for c, o, v in entry.get("proofs", ())
        ),
    }


def scope_fields(
    scope: Mapping[str, Any],
    facts: Mapping[str, Any],
    cited_runs: Collection[str] | None = None,
) -> dict[str, Any]:
    """The fields of `AuditScope`, from the thread scope and the collected facts (§8.6).

    Every agent-built chain the draft cites is audited (WP17): an AoC chain and a shock
    ladder, or the chains of several products, each go to `chains`, AoC chains first. With
    `cited_runs` (the runs the draft's evidence uses), a chain none of whose runs is cited is
    left out: its reproduction proofs say nothing about the answer, and A6 would otherwise
    require the draft to use it. The single-chain fields repeat the first chain for older
    readers. The audit gate passes these fields to the audit as a mapping when they do not
    validate, so the audit reports an invalid scope instead of the node failing.
    """
    run_ids = _roles(scope.get("run_ids", {}))
    chains: Mapping[str, Any] = facts.get("chains", {})
    cited = None if cited_runs is None else set(cited_runs)
    usable = sorted(
        (
            (str(entry.get("kind") or key.split(":", 1)[0]), entry)
            for key, entry in chains.items()
            if cited is None or cited.intersection(entry.get("runs", ()))
        ),
        key=lambda pair: pair[0] != "aoc",
    )
    audited = [_chain_scope(kind, entry) for kind, entry in usable if kind in ("aoc", "shock")]
    chosen = audited[0] if audited else None
    kind = chosen["kind"] if chosen else None
    if chosen:
        run_ids.update(chosen["officials"])
    chain_runs = tuple(chosen["run_ids"]) if chosen else ()
    pairs = chosen["reproduction_pairs"] if chosen else ()
    proofs = chosen["reproduction"] if chosen else ()
    allowed = {
        *run_ids.values(),
        *facts.get("allowed_run_ids", ()),
        *(run for entry in audited for run in entry["run_ids"]),
        *(run for entry in audited for run in entry["officials"].values()),
    }
    return {
        "products": tuple(scope.get("products", ())),
        "run_ids": run_ids,
        "allowed_run_ids": frozenset(allowed),
        "variant_names": tuple(facts.get("variant_names", ())),
        "aoc_step_names": tuple(facts.get("aoc_step_names", ())),
        "driver_ranks": dict(facts.get("driver_ranks", {})),
        "reproduction_kind": kind,
        "chain_run_ids": chain_runs,
        "counterfactual_run_ids": frozenset(facts.get("counterfactual_run_ids", ())),
        "reproduction_pairs": pairs,
        "reproduction": proofs,
        "chains": tuple(audited),
        "closure": {key: dict(proof) for key, proof in facts.get("closure", {}).items()},
        "template_lineages": _lineages(facts.get("lineage_groups", ())),
        "run_document_commits": dict(facts.get("run_document_commits", {})),
        "model_change_pairs": tuple(tuple(p) for p in facts.get("model_change_pairs", ())),
        "cross_basis_pairs": tuple(tuple(p) for p in facts.get("cross_basis_pairs", ())),
        "cell_sizes": dict(facts.get("cell_sizes", {})),
        "grouped_evidence_ids": frozenset(facts.get("grouped_evidence_ids", ())),
    }
