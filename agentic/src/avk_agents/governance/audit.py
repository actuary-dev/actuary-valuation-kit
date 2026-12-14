"""Deterministic audit gate and advisory critic (plan §§3, 8.6, 9 and 14)."""

from __future__ import annotations

import inspect
import math
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from typing import Literal, Protocol

from pydantic import Field, ValidationError

from avk_agents.schemas.docs import Passage
from avk_agents.schemas.plan import AuditCheck, AuditReport, CheckId, Draft, Finding, Verdict
from avk_agents.schemas.provenance import EvidenceItem, Frozen, RunId, RunRef, SavedRunRef
from avk_agents.schemas.tools import ToolError
from avk_agents.semantic.registry import load

from ._language import clauses, lint_numbers, methodological, sentences
from ._verification import (
    analytic_name,
    derived_sources,
    is_derived,
    measure_column,
    result_match,
    source_match,
    valid_result,
)
from .redaction import contains_private_data, contains_private_sql, contains_private_text
from .render import CITATION_TOKEN, EVIDENCE_TOKEN, format_compatible, render_sha256

type MaybeAsync[T] = T | Awaitable[T]
type Run = RunRef | SavedRunRef


class Verifier(Protocol):
    """Resolve evidence through trusted tools. Refetch must reread the source and rerun SQL."""

    def refetch(self, item: EvidenceItem) -> MaybeAsync[EvidenceItem | ToolError]: ...
    def recompute(
        self, item: EvidenceItem, parents: Mapping[str, EvidenceItem]
    ) -> MaybeAsync[EvidenceItem | ToolError]: ...
    def run_ref(self, run_id: str) -> MaybeAsync[Run | None]: ...
    def passage(self, passage_id: str) -> MaybeAsync[Passage | None]: ...


class ReproductionProof(Frozen):
    """The runtime's parity result for a chain endpoint against its official run (§8.6 A6)."""

    candidate: RunId
    official: RunId
    verdict: Literal["bitwise", "within_tolerance", "different"]


class ChainScope(Frozen):
    """One agent-built AoC chain or shock ladder that the draft cites (§8.6 A6, WP17).

    `run_ids` are the chain's runs in execution order. `officials` maps `official_opening`
    and `official_closing` (an AoC chain) or `official_base` (a shock ladder) to the official
    runs its endpoints must reproduce, and `reproduction` holds a parity verdict for each
    required (candidate, official) pair.
    """

    kind: Literal["aoc", "shock"]
    run_ids: tuple[RunId, ...]
    officials: dict[str, RunId] = {}
    reproduction_pairs: tuple[tuple[RunId, RunId], ...] = ()
    reproduction: tuple[ReproductionProof, ...] = ()


class ClosureProof(Frozen):
    """The runtime's closure verdict from check_rollforward, check_sum or sequential (§8.6 A7)."""

    closes: bool
    residual_id: str | None = None


class AuditScope(Frozen):
    """Thread scope plus facts attached by the runtime from deterministic tool results (§8.6)."""

    products: tuple[str, ...] = ()
    run_ids: dict[str, RunId] = {}
    allowed_run_ids: frozenset[RunId] | None = None
    variant_names: tuple[str, ...] = ()
    aoc_step_names: tuple[str, ...] = ()
    driver_ranks: dict[str, int] = {}
    reproduction_kind: Literal["aoc", "shock"] | None = None
    chain_run_ids: tuple[RunId, ...] = ()
    # Runs of an approved override counterfactual (a stated parameter override on an official
    # template): they reproduce no official run by design and belong to no audited chain (A6).
    counterfactual_run_ids: frozenset[RunId] = frozenset()
    reproduction_pairs: tuple[tuple[RunId, RunId], ...] = ()
    reproduction: tuple[ReproductionProof, ...] = ()
    # Every chain the draft cites (WP17). When set, A6 audits each of them and ignores the
    # single-chain fields above, which then describe only the first for older readers.
    chains: tuple[ChainScope, ...] = ()
    closure: dict[str, ClosureProof] = {}
    template_lineages: dict[RunId, str] = {}
    run_document_commits: dict[RunId, str] = {}
    model_change_pairs: tuple[tuple[RunId, RunId], ...] = ()
    cross_basis_pairs: tuple[tuple[RunId, RunId], ...] = ()
    ifrs_pp_compatible_builds: frozenset[str] = frozenset()
    min_cell: int = Field(default=10, ge=1)
    cell_sizes: dict[str, int] = {}
    grouped_evidence_ids: frozenset[str] = frozenset()


class Critique(Frozen):
    """Advisory caveats only, reviewed by the gate before release (plan §8.6)."""

    caveats: tuple[str, ...] = ()


type Critic = Callable[[Draft], MaybeAsync[Critique]]

_DIRECTION = re.compile(
    r"\b(?:(?P<neg>not|never|no|didn['’]t)\s+)?(?:"
    r"(?P<up>increas(?:e[ds]?|ing)|ris(?:e[sn]?|ing)|rose|grew|grow(?:s|ing)?|(?:went|moved) up)|"
    r"(?P<down>decreas(?:e[ds]?|ing)|declin(?:e[ds]?|ing)|fall(?:s|ing)?|fell|"
    r"drop(?:s|ped|ping)?|(?:went|moved) down)|"
    r"(?P<flat>unchanged|flat|stable))\b",
    re.IGNORECASE,
)
_SENSITIVITY = re.compile(r"\b(less|more)\s+sensitive\b", re.IGNORECASE)
_UP_FIRST = re.compile(r"\b(?:up|upward|upwards)\b.*\b(?:down|downward|downwards)\b", re.I)
_PRIMARY = re.compile(r"\bprimary\s+driver\b", re.IGNORECASE)
_MOVEMENT = re.compile(r"\b(?:delta|movement|change|release|contribution)\b", re.IGNORECASE)
_MODEL_CHANGE = r"model[\s-]+change"
_CLOSURE_ANALYTICS = {
    "identities.check_sum",
    "waterfall.check_rollforward",
    "attribution.sequential",
}
_FILTER_SELECTORS = {
    "base",
    "basis",
    "case",
    "folder",
    "projectionstep",
    "rank",
    "scenario",
    "step",
    "product",
    "risktype",
    "risk",
    "stress",
    # A book total over every group of a roll-forward names the grouping it was summed from.
    "groupby",
}
# Labels an analytic puts on its own result rows (interfaces.md 5.4): the residual of an
# identity, a ranked driver, a telescoping verdict. They name a row of the result, not a group
# of policies, so a derived item is grouped only when an input it was computed from is.
_ANALYTIC_LABELS = {
    "component",
    "holds",
    "telescopes",
    "driver",
    "material",
    "tied",
    "primary",
}
_FIXED_STEPS = (
    "Data roll-forward",
    "Economic",
    "Demographic",
    "Expense and parameters",
    "Model change",
    "Opening",
    "Closing",
    "Prior assumptions",
    "New business",
    "Interest accretion",
    "Experience and assumptions",
    "Release",
    "Unexplained",
)


def _check(check: CheckId, good: str, bad: str, offending: Iterable[str]) -> AuditCheck:
    issues = tuple(dict.fromkeys(offending))
    return AuditCheck(
        check=check, passed=not issues, detail=bad if issues else good, offending=issues
    )


def _evidence_ids(text: str) -> tuple[str, ...]:
    return tuple(match[1] for match in EVIDENCE_TOKEN.finditer(text))


def _citation_ids(text: str) -> tuple[str, ...]:
    return tuple(match[1] for match in CITATION_TOKEN.finditer(text))


def _draft_text(draft: Draft) -> str:
    return "\n\n".join((draft.markdown, *draft.caveats))


def _findings(draft: Draft, findings: Sequence[Finding]) -> tuple[Finding, ...]:
    return tuple(
        finding
        for finding in findings
        if not draft.finding_ids or finding.finding_id in draft.finding_ids
    )


def _referenced(
    initial: Iterable[str], evidence: Mapping[str, EvidenceItem]
) -> dict[str, EvidenceItem]:
    items: dict[str, EvidenceItem] = {}
    queue = list(dict.fromkeys(initial))
    for evidence_id in queue:
        if evidence_id not in items and evidence_id in evidence:
            items[evidence_id] = item = evidence[evidence_id]
            queue.extend(item.provenance.parents)
    return items


def _check_a1(text: str, findings: Sequence[Finding], scope: AuditScope) -> AuditCheck:
    terms = (*_FIXED_STEPS, *scope.variant_names, *scope.aoc_step_names)
    invalid = []
    for key, statement in [("draft", text), *((f.finding_id, f.statement) for f in findings)]:
        if "{{E:" in EVIDENCE_TOKEN.sub("", statement) or lint_numbers(statement, terms):
            invalid.append(key)
    return _check("A1", "All figures use placeholders", "Free numeral or malformed token", invalid)


def _check_a2(
    ids: Iterable[str],
    evidence: Mapping[str, EvidenceItem],
    scope: AuditScope,
    unknown_findings: Iterable[str],
) -> AuditCheck:
    errors = list(unknown_findings)
    allowed = scope.allowed_run_ids
    if allowed is None and scope.run_ids:
        allowed = frozenset(scope.run_ids.values())
    for evidence_id in ids:
        item = evidence.get(evidence_id)
        if (
            item is None
            or item.evidence_id != evidence_id
            or (allowed is not None and not set(item.provenance.run_ids) <= allowed)
        ):
            errors.append(evidence_id)
    return _check("A2", "Evidence resolves in scope", "Missing or out-of-scope evidence", errors)


def _check_a3(
    items: Mapping[str, EvidenceItem],
    runs: Mapping[str, Run | None],
    fresh: Mapping[str, EvidenceItem | ToolError | None],
) -> AuditCheck:
    errors = [key for key, run in runs.items() if run is None]
    for key, item in items.items():
        if not valid_result(item) or any(runs.get(run) is None for run in item.provenance.run_ids):
            errors.append(key)
            continue
        if is_derived(item):
            parents = {
                parent: items[parent] for parent in item.provenance.parents if parent in items
            }
            if not derived_sources(item, parents):
                errors.append(key)
            # Analytics with ledger parents inherit the independently checked source files.
            if parents and not item.provenance.query_sql:
                continue
        refetched = fresh.get(key)
        if (
            not isinstance(refetched, EvidenceItem)
            or not source_match(item, refetched)
            or (not result_match(item, refetched))
        ):
            errors.append(key)
    return _check(
        "A3",
        "Run, source and result provenance verified",
        "Run, digest or refetch mismatch",
        errors,
    )


def _check_a4(
    items: Mapping[str, EvidenceItem],
    results: Mapping[str, EvidenceItem | ToolError | None],
) -> AuditCheck:
    errors = []
    for key, item in items.items():
        if not is_derived(item):
            continue
        rerun = results.get(key)
        p = item.provenance
        if (
            not p.function
            or not p.function_version
            or not p.arguments_sha256
            or any(parent not in items or parent == key for parent in p.parents)
            or not isinstance(rerun, EvidenceItem)
            or p.function != rerun.provenance.function
            or p.function_version != rerun.provenance.function_version
            or p.parents != rerun.provenance.parents
            or p.arguments_sha256 != rerun.provenance.arguments_sha256
            or not source_match(item, rerun)
            or not derived_sources(rerun, {parent: items[parent] for parent in p.parents})
            or not result_match(item, rerun, derived=True)
        ):
            errors.append(key)
    return _check(
        "A4", "Derived values recomputed", "Recomputation could not verify result", errors
    )


def _is_delta(item: EvidenceItem) -> bool:
    return (
        _MOVEMENT.search(item.label) is not None
        or analytic_name(item).split(".")[-1]
        in {"delta", "pct_change", "directional", "sequential"}
        or item.sign_convention in {"signed_movement", "negative_movement", "release_toward_zero"}
    )


def _direction_agrees(value: float | None, direction: str, negated: bool = False) -> bool:
    if value is None:
        return False
    if direction in {"up", "increase"}:
        return value <= 0 if negated else value > 0
    if direction in {"down", "decrease"}:
        return value >= 0 if negated else value < 0
    return value != 0 if negated else value == 0


def _rank(item: EvidenceItem, scope: AuditScope) -> int | None:
    if item.evidence_id in scope.driver_ranks:
        return scope.driver_ranks[item.evidence_id]
    if analytic_name(item) == "attribution.rank_drivers":
        rank = item.filters.get("rank", "")
        if rank.isascii() and rank.isdecimal():
            return int(rank)
    return None


def _claim_semantics(
    text: str,
    items: Mapping[str, EvidenceItem],
    scope: AuditScope,
) -> tuple[list[str], list[str]]:
    """Check clause claims and identify unmatched display magnitudes (plan §8.6 A5)."""
    errors: list[str] = []
    unpaired_magnitudes: list[str] = []
    for clause in clauses(text):
        matches = list(EVIDENCE_TOKEN.finditer(clause))
        tokens = [m for m in matches if m[1] in items]
        magnitudes = {m.start(): m[1] for m in matches if m[2].endswith(":abs")}
        if not tokens:
            if _PRIMARY.search(clause):
                errors.append("primary driver")
            if _DIRECTION.search(clause) and not (
                re.search(r"\b(?:can|could|may|might|would|if|when)\b", clause, re.IGNORECASE)
                and _citation_ids(text)
            ):
                errors.append("direction without delta")
            unpaired_magnitudes.extend(magnitudes.values())
            continue
        deltas = [m for m in tokens if _is_delta(items[m[1]])]
        for direction in _DIRECTION.finditer(clause):
            if direction.end() < len(clause) and re.match(
                r"\s+(?:shock|scenario|case)\b", clause[direction.end() :], re.IGNORECASE
            ):
                continue
            if not deltas:
                errors.append("direction without delta")
                continue
            nearest = min(
                deltas,
                key=lambda m: min(
                    abs(m.start() - direction.end()), abs(m.end() - direction.start())
                ),
            )
            if direction.end() <= nearest.start():
                magnitudes.pop(nearest.start(), None)
            # A display modifier affects rendering while A5 reads the stored signed value.
            if not _direction_agrees(
                items[nearest[1]].value, direction.lastgroup or "", direction["neg"] is not None
            ):
                errors.append(nearest[1])
        unpaired_magnitudes.extend(magnitudes.values())
        sensitivity = _SENSITIVITY.search(clause)
        if sensitivity:
            ratios = [
                items[m[1]]
                for m in tokens
                if analytic_name(items[m[1]]) == "sensitivity.asymmetry_ratio"
            ]
            up_first = _UP_FIRST.search(clause) is not None
            should_be_below = (sensitivity[1].lower() == "less") != up_first
            if not ratios or any(
                item.value is None or item.value == 1 or (item.value < 1) != should_be_below
                for item in ratios
            ):
                errors.append("asymmetry direction")
        for assertion in _PRIMARY.finditer(clause):
            ranked = [match for match in tokens if _rank(items[match[1]], scope) is not None]
            if not ranked:
                errors.append("primary driver")
                continue
            nearest = min(
                ranked,
                key=lambda m: min(
                    abs(m.start() - assertion.end()), abs(m.end() - assertion.start())
                ),
            )
            if _rank(items[nearest[1]], scope) != 1:
                errors.append("primary driver")
    return errors, unpaired_magnitudes


def _check_a5(
    text: str, findings: Sequence[Finding], items: Mapping[str, EvidenceItem], scope: AuditScope
) -> AuditCheck:
    statements = [text, *(finding.statement for finding in findings)]
    errors: list[str] = []
    unpaired_magnitudes: list[str] = []
    sign_registry = load().signs
    for statement in statements:
        for match in EVIDENCE_TOKEN.finditer(statement):
            if (item := items.get(match[1])) is None:
                continue
            sign = sign_registry.get(item.sign_convention)
            if (
                not format_compatible(item.unit, match[2])
                or item.shape != "scalar"
                or item.value is None
                or not math.isfinite(item.value)
                or sign is None
                or (not _is_delta(item) and not sign.admits(item.value))
                or (item.sign_convention == "negative_movement" and not sign.admits(item.value))
            ):
                errors.append(match[1])
        for sentence in sentences(statement):
            claim_errors, unpaired = _claim_semantics(sentence, items, scope)
            errors.extend(claim_errors)
            unpaired_magnitudes.extend(unpaired)
    for finding in findings:
        candidates = [items[ev] for ev in finding.evidence_ids if ev in items]
        if finding.direction is not None:
            deltas = [item for item in candidates if _is_delta(item)]
            if not deltas or not any(
                _direction_agrees(item.value, finding.direction) for item in deltas
            ):
                errors.append(finding.finding_id)
        if finding.kind == "driver" and finding.rank is not None:
            known_ranks = {_rank(item, scope) for item in candidates} - {None}
            if known_ranks and finding.rank not in known_ranks:
                errors.append(finding.finding_id)
    detail = "Unit, sign, sensitivity or driver rank mismatch"
    if unpaired_magnitudes:
        magnitude_detail = "Magnitude without a direction word"
        detail = f"{detail}. {magnitude_detail}" if errors else magnitude_detail
    return _check("A5", "Units, signs and ranking agree", detail, (*errors, *unpaired_magnitudes))


def _audited_chains(scope: AuditScope, sequential: bool) -> tuple[list[ChainScope], bool]:
    """(chains A6 audits, whether chain facts were given without a kind).

    `scope.chains` lists every cited chain (WP17). Without it the single-chain fields describe
    at most one: its kind is `reproduction_kind`, or an AoC chain when the draft cites a
    sequential attribution, and its official runs are the scope roles.
    """
    if scope.chains:
        return list(scope.chains), False
    kind = scope.reproduction_kind or ("aoc" if sequential else None)
    if kind is None:
        declared = bool(scope.chain_run_ids or scope.reproduction_pairs or scope.reproduction)
        return [], declared
    officials = {
        f"official_{role}": run
        for role in ("opening", "closing", "base")
        if (run := _official(scope, role)) is not None
    }
    legacy = ChainScope.model_construct(
        kind=kind,
        run_ids=scope.chain_run_ids,
        officials=officials,
        reproduction_pairs=scope.reproduction_pairs,
        reproduction=scope.reproduction,
    )
    return [legacy], False


def _chain_errors(chain: ChainScope, used: set[str], runs: Mapping[str, Run | None]) -> list[str]:
    """One chain's provenance, endpoints and reproduction proofs (§8.6 A6)."""
    members = chain.run_ids
    required = set(chain.reproduction_pairs)
    proofs = {(proof.candidate, proof.official): proof.verdict for proof in chain.reproduction}
    errors: list[str] = []
    if (
        not members
        or not used.intersection(members)
        or len(set(members)) != len(members)
        or any(not runs.get(key) for key in members)
    ):
        errors.append(f"{chain.kind} chain provenance")
    elif chain.kind == "aoc":
        opening = chain.officials.get("official_opening")
        closing = chain.officials.get("official_closing")
        if (
            len(members) < 2
            or opening is None
            or closing is None
            or opening == closing
            or required != {(members[0], opening), (members[-1], closing)}
        ):
            errors.append("aoc reproduction endpoints")
    else:
        base = chain.officials.get("official_base")
        if base is None or required != {(members[0], base)}:
            errors.append("shock reproduction endpoints")
    if len(proofs) != len(chain.reproduction) or proofs.keys() != required:
        errors.append(f"{chain.kind} reproduction proof coverage")
    for candidate, official in required | proofs.keys():
        # An endpoint the engine deduplicated to the official run is the same content-addressed
        # computation (run id = digest of spec, inputs and engine build), so it reproduces the
        # official run by identity, which its proof must show as bitwise.
        verdicts = {"bitwise"} if candidate == official else {"bitwise", "within_tolerance"}
        if (
            not runs.get(candidate)
            or not runs.get(official)
            or proofs.get((candidate, official)) not in verdicts
        ):
            errors.append(candidate)
    return errors


def _check_a6(
    items: Mapping[str, EvidenceItem],
    runs: Mapping[str, Run | None],
    scope: AuditScope,
) -> AuditCheck:
    """Every chain a cited item uses reproduces its official runs (§8.6 A6, WP17).

    Each chain is audited on its own, and a failure in any of them blocks. A cited run with a
    parent must belong to an audited chain unless it is a declared counterfactual run, and a
    cited sequential attribution needs an audited AoC chain.
    """
    sequential = any(analytic_name(i) == "attribution.sequential" for i in items.values())
    used = {run_id for item in items.values() for run_id in item.provenance.run_ids}
    children = {
        key for key in used if isinstance(run := runs.get(key), RunRef) and run.parent_run_ids
    }
    chains, kindless = _audited_chains(scope, sequential)
    members = {run for chain in chains for run in chain.run_ids}
    counterfactual = scope.counterfactual_run_ids
    children -= counterfactual - members
    errors: list[str] = []
    if kindless or counterfactual & members:
        errors.append("chain provenance")
    if not children <= members:
        errors.append("chain provenance")
    if sequential and not any(chain.kind == "aoc" for chain in chains):
        errors.append("chain provenance")
    for chain in chains:
        errors.extend(_chain_errors(chain, used, runs))
    return _check(
        "A6", "Required endpoints reproduce", "Endpoint parity failed or is missing", errors
    )


def _official(scope: AuditScope, role: str) -> str | None:
    return (
        scope.run_ids.get(f"official_{role}")
        or scope.run_ids.get(role)
        or scope.run_ids.get(f"{role}_valuation")
    )


def _affirms(text: str, term: str) -> bool:
    return (
        re.search(rf"\b{term}\b", text, re.IGNORECASE) is not None
        and re.search(
            rf"\b(?:no|not|never|without)(?:\s+\w+){{0,3}}\s+{term}\b", text, re.IGNORECASE
        )
        is None
    )


def _check_a7(
    text: str,
    findings: Sequence[Finding],
    items: Mapping[str, EvidenceItem],
    scope: AuditScope,
) -> AuditCheck:
    disclosed = {
        ev
        for sentence in sentences(text)
        if _affirms(sentence, "unexplained")
        for ev in _evidence_ids(sentence)
    }
    errors = []
    for key, item in items.items():
        proof = scope.closure.get(key)
        tool = item.provenance.tool.split("@", 1)[0]
        needs_closure = analytic_name(item) in _CLOSURE_ANALYTICS or tool.endswith(
            "/get_rollforward"
        )
        if proof is None and needs_closure:
            errors.append(key)
        elif (
            proof
            and not proof.closes
            and (proof.residual_id is None or proof.residual_id not in disclosed)
        ):
            errors.append(key)
    for finding in findings:
        if finding.kind == "identity" and not any(
            key in scope.closure
            for key in (*finding.evidence_ids, *_evidence_ids(finding.statement))
        ):
            errors.append(finding.finding_id)
    return _check(
        "A7",
        "Closure or residual disclosure verified",
        "Unverified or undisclosed residual",
        errors,
    )


def _comparable(a: Run, b: Run, scope: AuditScope) -> bool:
    if isinstance(a, SavedRunRef) and isinstance(b, SavedRunRef):
        return (a.manifest_sha256, a.mode, a.products) == (b.manifest_sha256, b.mode, b.products)
    if not isinstance(a, RunRef) or not isinstance(b, RunRef) or a.engine_build != b.engine_build:
        return False
    if a.run_type != b.run_type:
        # Cross-basis kernels differ by construction. The bridge must identify compatible runs.
        return (a.run_id, b.run_id) in scope.cross_basis_pairs or (
            b.run_id,
            a.run_id,
        ) in scope.cross_basis_pairs
    lineage = scope.template_lineages.get(a.run_id)
    return (
        bool(lineage)
        and lineage == scope.template_lineages.get(b.run_id)
        and bool(a.kernel_identities)
        and a.kernel_identities == b.kernel_identities
    )


def _claim_runs(text: str, items: Mapping[str, EvidenceItem]) -> set[str]:
    return {
        run_id
        for ev in _evidence_ids(text)
        if ev in items
        for run_id in items[ev].provenance.run_ids
    }


def _check_a8(
    text: str,
    findings: Sequence[Finding],
    items: Mapping[str, EvidenceItem],
    runs: Mapping[str, Run | None],
    scope: AuditScope,
) -> AuditCheck:
    visible_claims = [(sentence, _claim_runs(sentence, items)) for sentence in sentences(text)]
    disclosed = {
        frozenset(pair)
        for pair in scope.model_change_pairs
        if any(
            _affirms(sentence, _MODEL_CHANGE) and set(pair) <= ids
            for sentence, ids in visible_claims
        )
    }
    claims = list(visible_claims)
    claims.extend(
        (
            finding.statement,
            _claim_runs(finding.statement, items)
            | {
                run
                for ev in finding.evidence_ids
                if ev in items
                for run in items[ev].provenance.run_ids
            },
        )
        for finding in findings
    )
    errors = []
    for _, ids in claims:
        compared = [run for key in sorted(ids) if (run := runs.get(key)) is not None]
        for index, a in enumerate(compared):
            if any(
                not _comparable(a, b, scope) and frozenset((a.run_id, b.run_id)) not in disclosed
                for b in compared[index + 1 :]
            ):
                errors.append(a.run_id)
    for item in items.values():
        if measure_column(item).lower().endswith("_pp"):
            for key in item.provenance.run_ids:
                run = runs.get(key)
                if (
                    run is not None
                    and run.run_type == "IFRS17"
                    and (
                        not isinstance(run, RunRef)
                        or run.engine_build not in scope.ifrs_pp_compatible_builds
                    )
                ):
                    errors.append(item.evidence_id)
    return _check(
        "A8",
        "Compared runs share compatible lineage",
        "Undisclosed model change or legacy column",
        errors,
    )


def _grouped(key: str, items: Mapping[str, EvidenceItem], scope: AuditScope) -> bool:
    """Whether an item is a cell of a policy grouping (it then needs an attested cell size).

    A filter outside the selectors groups the item, except an analytic's own row labels on a
    derived item. A derived item's inputs are checked as items of their own (`items` holds
    every input reachable from the draft), so a grouped input still needs its attestation; an
    input missing from the snapshot cannot be checked, so the derived item then counts as
    grouped (fail closed)."""
    if key in scope.grouped_evidence_ids:
        return True
    item = items[key]
    derived = item.provenance.function is not None
    allowed = _FILTER_SELECTORS | _ANALYTIC_LABELS if derived else _FILTER_SELECTORS
    if any(re.sub(r"[^a-z0-9]", "", name.lower()) not in allowed for name in item.filters):
        return True
    return derived and any(parent not in items for parent in item.provenance.parents)


def _check_a9(
    text: str,
    findings: Sequence[Finding],
    items: Mapping[str, EvidenceItem],
    runs: Mapping[str, Run | None],
    scope: AuditScope,
) -> AuditCheck:
    errors = ["draft"] if contains_private_text(text) else []
    errors.extend(f.finding_id for f in findings if contains_private_text(f.statement))
    for key, item in items.items():
        # Check what is visible, including lineage strings rendered in the appendix.
        if contains_private_data(
            (
                item.label,
                item.measure,
                item.filters,
                item.table_ref,
                item.provenance.arguments,
                item.provenance.query_sql,
                tuple(source.path for source in item.provenance.source_files),
            )
        ) or contains_private_sql(item.provenance.query_sql or ""):
            errors.append(key)
        cell = scope.cell_sizes.get(key)
        grouped = _grouped(key, items, scope)
        if (cell is not None and cell < scope.min_cell) or (grouped and cell is None):
            errors.append(key)
        for run_id in item.provenance.run_ids:
            run = runs.get(run_id)
            if run is None:
                continue
            if scope.products and not set(run.products) <= set(scope.products):
                errors.append(key)
            if contains_private_data(
                (
                    scope.template_lineages.get(run_id),
                    (run.engine_version, run.assumption_set_id)
                    if isinstance(run, RunRef)
                    else run.source,
                )
            ):
                errors.append(key)
    return _check(
        "A9", "Scope and privacy bounds hold", "Privacy, cell-size or scope violation", errors
    )


def _check_a10(
    text: str,
    findings: Sequence[Finding],
    items: Mapping[str, EvidenceItem],
    passages: Mapping[str, Passage],
    fetched: Mapping[str, Passage | None],
    runs: Mapping[str, Run | None],
    scope: AuditScope,
) -> AuditCheck:
    errors: list[str] = []
    statements: list[tuple[str, bool, tuple[str, ...], set[str]]] = [
        (sentence, False, (), _claim_runs(sentence, items)) for sentence in sentences(text)
    ]
    for finding in findings:
        finding_runs = {
            run
            for ev in finding.evidence_ids
            if ev in items
            for run in items[ev].provenance.run_ids
        }
        statements.extend(
            (
                sentence,
                finding.kind in {"mechanism", "definition"},
                finding.citations,
                _claim_runs(sentence, items) | finding_runs,
            )
            for sentence in sentences(finding.statement)
        )
    fallback = _claim_runs(text, items) or set(scope.run_ids.values())
    for statement, method, declared, run_ids in statements:
        visible = _citation_ids(statement)
        if "[[C:" in CITATION_TOKEN.sub("", statement):
            errors.append("malformed citation")
        if (method or methodological(statement)) and not visible and not declared:
            errors.append("uncited methodology")
        revisions = {
            (run.engine_commit if isinstance(run := runs.get(run_id), RunRef) else None)
            or scope.run_document_commits.get(run_id)
            for run_id in run_ids or fallback
        }
        commits = revisions - {None}
        matched: set[str] = set()
        uses_versioned_source = False
        for passage_id in dict.fromkeys((*visible, *declared)):
            stored, fresh = passages.get(passage_id), fetched.get(passage_id)
            if (
                stored is None
                or fresh is None
                or fresh.passage_id != passage_id
                or stored.model_dump(exclude={"score"}) != fresh.model_dump(exclude={"score"})
                or contains_private_text(f"{stored.path} {stored.anchor}")
            ):
                errors.append(passage_id)
            elif stored.doc_type in {"engine", "product", "design_log"}:
                uses_versioned_source = True
                if (
                    stored.commit is None
                    or None in revisions
                    or (commits and stored.commit not in commits)
                ):
                    errors.append(passage_id)
                else:
                    matched.add(stored.commit)
        if uses_versioned_source and not commits <= matched:
            errors.append("run commit coverage")
    return _check(
        "A10",
        "Methodology is cited at the source revision",
        "Citation missing, unresolved or stale",
        errors,
    )


async def _call[T](method: Callable[..., MaybeAsync[T]], *args: object) -> T | None:
    try:
        result = method(*args)
        return await result if inspect.isawaitable(result) else result
    except Exception:
        # Provider exceptions may carry data. Emit the check ID and evidence ID only.
        return None


async def audit(
    draft: Draft,
    findings: Sequence[Finding],
    evidence: Mapping[str, EvidenceItem],
    passages: Mapping[str, Passage],
    verifier: Verifier,
    scope: AuditScope | Mapping[str, object],
    attempt: int = 1,
    *,
    critic: Critic | None = None,
    release_only: bool = False,
) -> AuditReport:
    """Return the deterministic verdict and any safe advisory caveats (plan §8.6)."""
    try:
        facts = (
            scope
            if isinstance(scope, AuditScope)
            else AuditScope.model_validate(
                {k: v for k, v in scope.items() if k in AuditScope.model_fields}
            )
        )
    except ValidationError:
        return AuditReport(
            verdict="fail",
            checks=(_check("A9", "Scope is valid", "Invalid audit scope", ["scope"]),),
            attempt=attempt,
        )
    text = _draft_text(draft)
    selected = _findings(draft, findings)
    keys = tuple(
        dict.fromkeys(
            (
                *_evidence_ids(text),
                *(
                    ev
                    for finding in selected
                    for ev in (*finding.evidence_ids, *_evidence_ids(finding.statement))
                ),
            )
        )
    )
    items = _referenced(keys, evidence)
    run_ids = dict.fromkeys(
        (
            *(run for item in items.values() for run in item.provenance.run_ids),
            *facts.run_ids.values(),
            *facts.chain_run_ids,
            *(key for pair in facts.reproduction_pairs for key in pair),
            *(key for proof in facts.reproduction for key in (proof.candidate, proof.official)),
            *(key for chain in facts.chains for key in chain.run_ids),
            *(key for chain in facts.chains for key in chain.officials.values()),
            *(key for chain in facts.chains for pair in chain.reproduction_pairs for key in pair),
            *(
                key
                for chain in facts.chains
                for proof in chain.reproduction
                for key in (proof.candidate, proof.official)
            ),
        )
    )
    runs: dict[str, Run | None] = {}
    for run_id in run_ids:
        run = await _call(verifier.run_ref, run_id)
        runs[run_id] = (
            run
            if isinstance(run, (RunRef, SavedRunRef))
            and run.run_id == run_id
            and (not isinstance(run, RunRef) or run.status == "completed")
            else None
        )
    fresh: dict[str, EvidenceItem | ToolError | None] = {}
    recomputed: dict[str, EvidenceItem | ToolError | None] = {}
    for key, item in items.items():
        if not valid_result(item) or not all(runs.get(r) for r in item.provenance.run_ids):
            continue
        if is_derived(item):
            if all(parent in items and parent != key for parent in item.provenance.parents):
                parents = {parent: items[parent] for parent in item.provenance.parents}
                recomputed[key] = await _call(verifier.recompute, item, parents)
            if item.provenance.parents and not item.provenance.query_sql:
                continue
        fresh[key] = await _call(verifier.refetch, item)
    citation_ids = dict.fromkeys(
        (
            *_citation_ids(text),
            *(
                ps
                for finding in selected
                for ps in (*finding.citations, *_citation_ids(finding.statement))
            ),
        )
    )
    fetched = {key: await _call(verifier.passage, key) for key in citation_ids}
    trace_checks = (
        _check_a1(text, selected, facts),
        _check_a2(
            (*keys, *items),
            evidence,
            facts,
            set(draft.finding_ids) - {finding.finding_id for finding in selected},
        ),
        _check_a3(items, runs, fresh),
        _check_a4(items, recomputed),
    )
    citation = _check_a10(text, selected, items, passages, fetched, runs, facts)
    if release_only:
        # The online evaluator replays only the label-free release checks (§14).
        replay = (*trace_checks, citation)
        return AuditReport(
            verdict="pass" if all(check.passed for check in replay) else "fail",
            checks=replay,
            attempt=attempt,
        )
    checks: tuple[AuditCheck, ...] = (
        *trace_checks,
        _check_a5(text, selected, items, facts),
        _check_a6(items, runs, facts),
        _check_a7(text, selected, items, facts),
        _check_a8(text, selected, items, runs, facts),
        _check_a9(text, selected, items, runs, facts),
        citation,
    )
    if any(not check.passed for check in checks):
        return AuditReport(verdict="fail", checks=checks, attempt=attempt)

    verdict: Verdict = "pass"
    caveats = draft.caveats
    if critic is not None:
        critique = await _call(critic, draft)
        if not isinstance(critique, Critique) or any(
            lint_numbers(caveat)
            or re.search(r"\d|\{\{E:|\[\[C:", caveat)
            or contains_private_text(caveat)
            for caveat in critique.caveats
        ):
            critique = Critique(caveats=("The advisory review could not be verified.",))
        if critique.caveats:
            verdict = "qualified"
            caveats = (*caveats, *critique.caveats)
            checks = (
                *checks,
                AuditCheck(check="critic", passed=True, detail="Advisory caveats added"),
            )
    return AuditReport(
        verdict=verdict,
        checks=checks,
        caveats=caveats,
        attempt=attempt,
        render_sha256=render_sha256(draft, evidence, passages),
    )
