"""Synthetic, labelled audit counterexamples for plan §14. No engine or model calls."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime

from avk_agents.analytics.attribution import rank_drivers
from avk_agents.analytics.evidence import derive
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.plan import CheckId, Draft, Finding
from avk_agents.schemas.provenance import (
    EvidenceItem,
    InputDigest,
    Provenance,
    RunRef,
    Unit,
    canonical_json,
    result_sha256,
    seal,
    sha256_hex,
    unsealed_id,
)
from avk_agents.schemas.tools import ToolError

from .audit import AuditScope, ChainScope, ClosureProof, ReproductionProof

_AT = datetime(2026, 1, 2, tzinfo=UTC)
_OPEN = "run_" + "a" * 16
_CLOSE = "run_" + "b" * 16
# A shock ladder beside the AoC chain (WP17): its unshocked run and one shocked point.
_LADDER_BASE = "run_" + "d" * 16
_LADDER_SHOCK = "run_" + "e" * 16
_BUILD = "a" * 64
_COMMIT = "c" * 40
_PASSAGE = "ps_" + "a" * 12


@dataclass(frozen=True)
class PlantedVerifier:
    """An offline test double with independently replaceable source and analytic results."""

    evidence: Mapping[str, EvidenceItem]
    runs: Mapping[str, RunRef]
    passages: Mapping[str, Passage]
    overrides: Mapping[str, EvidenceItem | ToolError] = field(default_factory=dict)
    broken: frozenset[str] = frozenset()

    def refetch(self, item: EvidenceItem) -> EvidenceItem | ToolError:
        if "refetch" in self.broken:
            raise OSError("Synthetic storage failure")
        return self.overrides.get(item.evidence_id, self.evidence[item.evidence_id])

    async def recompute(
        self,
        item: EvidenceItem,
        parents: Mapping[str, EvidenceItem],
    ) -> EvidenceItem | ToolError:
        if "recompute" in self.broken:
            raise ValueError("Synthetic calculation failure")
        if item.evidence_id in self.overrides:
            return self.overrides[item.evidence_id]
        a, b = (parents[parent] for parent in item.provenance.parents)
        return _delta(a, b)

    def run_ref(self, run_id: str) -> RunRef | None:
        if "run_ref" in self.broken:
            raise OSError("Synthetic catalogue failure")
        return self.runs.get(run_id)

    def passage(self, passage_id: str) -> Passage | None:
        if "passage" in self.broken:
            raise OSError("Synthetic citation service failure")
        return self.passages.get(passage_id)


@dataclass(frozen=True)
class AuditCase:
    name: str
    draft: Draft
    findings: tuple[Finding, ...]
    evidence: dict[str, EvidenceItem]
    passages: dict[str, Passage]
    verifier: PlantedVerifier
    scope: AuditScope
    expected: CheckId | None = None


def _run(run_id: str, valuation_date: date) -> RunRef:
    return RunRef(
        run_id=run_id,
        run_type="Valuation",
        products=("TERM",),
        valuation_date=valuation_date,
        status="completed",
        engine_version="demo",
        engine_build=_BUILD,
        engine_commit=_COMMIT,
        kernel_identities={"TERM": "a" * 64},
        spec_sha256=run_id[4:] * 4,
        config_sha256="b" * 64,
        assumption_set_id="demo@1",
        inputs=(),
        cases=("Base",),
        stresses=(),
        purpose="Invented test fixture",
        created_at=_AT,
    )


def _item(
    label: str,
    value: float,
    *,
    run_id: str = _CLOSE,
    unit: Unit = "currency",
    sign: str = "signed_movement",
    measure: str = "term.reserve",
) -> EvidenceItem:
    value = float(value)
    sql = f"SELECT sum(reserve) FROM {run_id}"
    return seal(
        EvidenceItem(
            evidence_id=unsealed_id(),
            label=label,
            measure=measure,
            unit=unit,
            sign_convention=sign,
            shape="scalar",
            value=value,
            provenance=Provenance(
                run_ids=(run_id,),
                source_files=(
                    InputDigest(logical_name=None, path=f"{run_id}/aggregate.csv", sha256="d" * 64),
                ),
                query_sql=sql,
                query_sha256=sha256_hex(sql.encode("utf-8")),
                tool="actuarial-data/get_measure@1.0.0",
                computed_at=_AT,
                result_sha256=result_sha256(value=value),
            ),
        )
    )


def _delta(a: EvidenceItem, b: EvidenceItem) -> EvidenceItem:
    # Closing reserve 130 less opening reserve 100 is a positive 30 movement.
    item, _ = derive(
        "attribution.delta",
        {"a": a, "b": b},
        label="Reserve movement",
        unit="currency",
        sign_convention="signed_movement",
        measure="term.reserve",
        computed_at=_AT,
    )
    arguments = {"a": {"evidence_id": a.evidence_id}, "b": {"evidence_id": b.evidence_id}}
    return seal(
        item.model_copy(
            update={
                "provenance": item.provenance.model_copy(
                    update={
                        "parents": (a.evidence_id, b.evidence_id),
                        "arguments": arguments,
                        "arguments_sha256": sha256_hex(canonical_json(arguments)),
                    }
                ),
            }
        )
    )


def _token(item: EvidenceItem, fmt: str = "money") -> str:
    return "{{E:" + item.evidence_id + "|" + fmt + "}}"


def clean_case() -> AuditCase:
    """Baseline draft with double-entry provenance, a ranked driver and a pinned method."""
    opening = _item("Opening reserve", 100, run_id=_OPEN, sign="liability_positive")
    closing = _item("Closing reserve", 130, sign="liability_positive")
    delta = _delta(opening, closing)
    # Fund mix +20 outranks an assumption movement of -2 by absolute contribution.
    primary = _item("Fund mix movement", 20)
    secondary = _item("Assumption movement", -2)
    ranks = rank_drivers((("fund mix", 20), ("assumptions", -2)))
    rank_by_name = {driver.name: driver.rank for driver in ranks.drivers}
    evidence = {item.evidence_id: item for item in (opening, closing, delta, primary, secondary)}
    citation = Passage(
        passage_id=_PASSAGE,
        doc_id="docs/reserves.md",
        path="docs/reserves.md",
        anchor="discounting",
        commit=_COMMIT,
        heading="Discounting",
        text="The reserve is calculated from discounted cash flows.",
        doc_type="engine",
    )
    passages = {_PASSAGE: citation}
    runs = {_OPEN: _run(_OPEN, date(2025, 1, 1)), _CLOSE: _run(_CLOSE, date(2026, 1, 1))}
    scope = AuditScope(
        products=("TERM",),
        run_ids={"opening": _OPEN, "closing": _CLOSE},
        template_lineages={_OPEN: "demo-term", _CLOSE: "demo-term"},
        driver_ranks={
            primary.evidence_id: rank_by_name["fund mix"],
            secondary.evidence_id: rank_by_name["assumptions"],
        },
    )
    movement = f"Reserves increased by {_token(delta)}."
    return AuditCase(
        name="clean",
        draft=Draft(
            markdown=(
                f"{movement} Fund mix was the primary driver at {_token(primary)}. "
                f"The balance is calculated using discounted cash flows [[C:{_PASSAGE}]]."
            ),
            finding_ids=("movement",),
        ),
        findings=(
            Finding(
                finding_id="movement",
                task_id="t1",
                agent="aoc",
                statement=movement,
                evidence_ids=(delta.evidence_id,),
                direction="increase",
            ),
        ),
        evidence=evidence,
        passages=passages,
        verifier=PlantedVerifier(evidence, runs, passages),
        scope=scope,
    )


def _text(case: AuditCase, name: str, check: CheckId | None, text: str) -> AuditCase:
    return replace(
        case, name=name, expected=check, draft=case.draft.model_copy(update={"markdown": text})
    )


def _with_item(case: AuditCase, item: EvidenceItem) -> AuditCase:
    evidence = {**case.evidence, item.evidence_id: item}
    return replace(case, evidence=evidence, verifier=replace(case.verifier, evidence=evidence))


def _release_case() -> AuditCase:
    # The -5 release is added to a positive CSM balance and reduces it by 5.
    release = _item("CSM release", -5, sign="negative_movement", measure="csm_release")
    case = _with_item(clean_case(), release)
    return _text(case, "clean negative release", None, f"The balance fell by {_token(release)}.")


def _two_chain_case() -> AuditCase:
    """Clean control (WP17): the draft cites an AoC chain and a shock ladder; both reproduce.

    The AoC chain runs from the official opening run to the official closing run, endpoints
    the engine deduplicated, so their proofs are bitwise by identity. The ladder's unshocked
    run reproduces the official closing valuation within tolerance, and its shocked point,
    a child of it, values the reserve at 125.
    """
    base = clean_case()
    shocked = _item("Shocked reserve", 125, run_id=_LADDER_SHOCK, sign="liability_positive")
    case = _with_item(base, shocked)
    when = date(2026, 1, 1)
    runs = {
        **case.verifier.runs,
        _LADDER_BASE: _run(_LADDER_BASE, when).model_copy(update={"parent_run_ids": (_CLOSE,)}),
        _LADDER_SHOCK: _run(_LADDER_SHOCK, when).model_copy(
            update={"parent_run_ids": (_LADDER_BASE,)}
        ),
    }
    aoc = ChainScope(
        kind="aoc",
        run_ids=(_OPEN, _CLOSE),
        officials={"official_opening": _OPEN, "official_closing": _CLOSE},
        reproduction_pairs=((_OPEN, _OPEN), (_CLOSE, _CLOSE)),
        reproduction=(
            ReproductionProof(candidate=_OPEN, official=_OPEN, verdict="bitwise"),
            ReproductionProof(candidate=_CLOSE, official=_CLOSE, verdict="bitwise"),
        ),
    )
    ladder = ChainScope(
        kind="shock",
        run_ids=(_LADDER_BASE, _LADDER_SHOCK),
        officials={"official_base": _CLOSE},
        reproduction_pairs=((_LADDER_BASE, _CLOSE),),
        reproduction=(
            ReproductionProof(candidate=_LADDER_BASE, official=_CLOSE, verdict="within_tolerance"),
        ),
    )
    scope = base.scope.model_copy(
        update={
            "allowed_run_ids": frozenset({_OPEN, _CLOSE, _LADDER_BASE, _LADDER_SHOCK}),
            "template_lineages": {
                **base.scope.template_lineages,
                _LADDER_BASE: "demo-term",
                _LADDER_SHOCK: "demo-term",
            },
            "chains": (aoc, ladder),
        }
    )
    text = f"{base.draft.markdown} Under the shock the reserve was {_token(shocked)}."
    return replace(
        _text(case, "clean two chains", None, text),
        verifier=replace(case.verifier, runs=runs),
        scope=scope,
    )


def _second_chain(case: AuditCase, name: str, ladder: ChainScope | None) -> AuditCase:
    """The two-chain control with its shock ladder replaced (or dropped): A6 must block."""
    aoc = case.scope.chains[0]
    chains = (aoc,) if ladder is None else (aoc, ladder)
    return replace(
        case, name=name, expected="A6", scope=case.scope.model_copy(update={"chains": chains})
    )


def clean_cases() -> tuple[AuditCase, ...]:
    """Clean controls including a negative release, a disclosed residual and an answer that
    cites two chains (§14)."""
    base = clean_case()
    delta_id = base.findings[0].evidence_ids[0]
    residual = _item("Residual", 2)
    with_residual = _with_item(base, residual)
    with_residual = replace(
        with_residual,
        scope=base.scope.model_copy(
            update={
                "closure": {delta_id: ClosureProof(closes=False, residual_id=residual.evidence_id)},
            }
        ),
    )
    return (
        base,
        _release_case(),
        _text(
            with_residual,
            "clean disclosed residual",
            None,
            f"{base.draft.markdown} The unexplained residual was {_token(residual)}.",
        ),
        _two_chain_case(),
    )


def planted_cases() -> tuple[AuditCase, ...]:
    """Build faulty drafts and source snapshots, each labelled with the required check (§14)."""
    base, release, disclosed, two_chains = clean_cases()
    ladder = two_chains.scope.chains[1]
    release_item = next(item for item in release.evidence.values() if item.label == "CSM release")
    text = base.draft.markdown
    delta_id = base.findings[0].evidence_ids[0]
    delta = base.evidence[delta_id]
    a, b = (base.evidence[key] for key in delta.provenance.parents)
    top_id, other_id = base.scope.driver_ranks
    fraction = _item("Book share", 0.25, unit="fraction", sign="book_ratio")
    fraction_case = _with_item(base, fraction)
    stale = seal(
        a.model_copy(
            update={
                "provenance": a.provenance.model_copy(
                    update={
                        "source_files": (
                            a.provenance.source_files[0].model_copy(update={"sha256": "f" * 64}),
                        )
                    }
                )
            }
        )
    )
    fresh_drift = _item(a.label, 101, run_id=_OPEN, sign="liability_positive")
    # A fresh closing value 131 would give a recomputed movement of 31, not 30.
    wrong_delta = seal(
        delta.model_copy(
            update={
                "value": 31.0,
                "provenance": delta.provenance.model_copy(
                    update={"result_sha256": result_sha256(value=31.0)}
                ),
            }
        )
    )
    error = ToolError(code="not_found", message="Synthetic missing source")
    runs = base.verifier.runs
    failed_run = runs[_CLOSE].model_copy(update={"status": "failed"})
    build_change = runs[_CLOSE].model_copy(update={"engine_build": "f" * 64})
    kernel_change = runs[_CLOSE].model_copy(update={"kernel_identities": {"TERM": "e" * 64}})
    old_passage = base.passages[_PASSAGE].model_copy(update={"commit": "a" * 40})
    old_case = replace(
        base,
        passages={_PASSAGE: old_passage},
        verifier=replace(base.verifier, passages={_PASSAGE: old_passage}),
    )
    missing_parent = {key: item for key, item in base.evidence.items() if key != a.evidence_id}

    return (
        _text(base, "wrong direction", "A5", text.replace("increased", "decreased")),
        _text(
            release,
            "negative release direction",
            "A5",
            release.draft.markdown.replace("fell", "rose"),
        ),
        _text(
            release,
            "magnitude without a direction word",
            "A5",
            f"The CSM is {_token(release_item, 'money:abs')}.",
        ),
        _text(base, "free digit", "A1", text + " Another result was 3."),
        _text(base, "written number", "A1", text + " The movement was ten."),
        _text(base, "written fraction", "A1", text + " The position was half the size."),
        _text(base, "multiple", "A1", text + " The result was double."),
        _text(base, "free percentage", "A1", text + " The return was 2%."),
        _text(base, "free currency", "A1", text + " The charge was $500."),
        _text(base, "invalid format grammar", "A1", text.replace("|money}}", "|date}}", 1)),
        _text(base, "unknown evidence", "A2", text.replace(delta_id, "ev_" + "f" * 12)),
        replace(
            base,
            name="scope mismatch",
            expected="A2",
            scope=base.scope.model_copy(update={"allowed_run_ids": frozenset({_CLOSE})}),
        ),
        replace(
            base,
            name="missing run",
            expected="A3",
            verifier=replace(base.verifier, runs={_CLOSE: runs[_CLOSE]}),
        ),
        replace(
            base,
            name="failed run",
            expected="A3",
            verifier=replace(base.verifier, runs={**runs, _CLOSE: failed_run}),
        ),
        replace(
            base,
            name="stale source digest",
            expected="A3",
            verifier=replace(base.verifier, overrides={a.evidence_id: stale}),
        ),
        replace(
            base,
            name="refetch drift",
            expected="A3",
            verifier=replace(base.verifier, overrides={a.evidence_id: fresh_drift}),
        ),
        replace(
            base,
            name="refetch tool error",
            expected="A3",
            verifier=replace(base.verifier, overrides={a.evidence_id: error}),
        ),
        replace(
            base,
            name="refetch exception",
            expected="A3",
            verifier=replace(base.verifier, broken=frozenset({"refetch"})),
        ),
        replace(
            base,
            name="recomputation drift",
            expected="A4",
            verifier=replace(base.verifier, overrides={delta_id: wrong_delta}),
        ),
        replace(base, name="unknown parent", expected="A4", evidence=missing_parent),
        replace(
            base,
            name="recompute exception",
            expected="A4",
            verifier=replace(base.verifier, broken=frozenset({"recompute"})),
        ),
        _text(base, "wrong primary driver", "A5", text.replace(top_id, other_id)),
        _text(
            fraction_case,
            "percentage formatted as money",
            "A5",
            text + f" The share was {_token(fraction)}.",
        ),
        replace(
            base,
            name="missing reproduction",
            expected="A6",
            scope=base.scope.model_copy(update={"reproduction_kind": "aoc"}),
        ),
        replace(
            base,
            name="failed reproduction",
            expected="A6",
            scope=base.scope.model_copy(
                update={
                    "run_ids": {"official_base": _OPEN, "closing": _CLOSE},
                    "reproduction_kind": "shock",
                    "chain_run_ids": (_CLOSE,),
                    "reproduction_pairs": ((_CLOSE, _OPEN),),
                    "reproduction": (
                        ReproductionProof(candidate=_CLOSE, official=_OPEN, verdict="different"),
                    ),
                }
            ),
        ),
        _text(disclosed, "undisclosed residual", "A7", text),
        replace(
            base,
            name="same version different build",
            expected="A8",
            verifier=replace(base.verifier, runs={**runs, _CLOSE: build_change}),
        ),
        replace(
            base,
            name="kernel drift",
            expected="A8",
            verifier=replace(base.verifier, runs={**runs, _CLOSE: kernel_change}),
        ),
        replace(
            base,
            name="template lineage drift",
            expected="A8",
            scope=base.scope.model_copy(
                update={"template_lineages": {_OPEN: "demo-term", _CLOSE: "different-template"}}
            ),
        ),
        _text(base, "policy-number leak", "A9", text + " Policy number TERM000007 appeared."),
        _text(base, "email leak", "A9", text + " Contact user@example.test."),
        replace(
            base,
            name="small cell",
            expected="A9",
            scope=base.scope.model_copy(update={"cell_sizes": {top_id: 4}}),
        ),
        replace(
            base,
            name="missing cell attestation",
            expected="A9",
            scope=base.scope.model_copy(update={"grouped_evidence_ids": frozenset({top_id})}),
        ),
        _text(base, "uncited method", "A10", text.replace(f" [[C:{_PASSAGE}]]", "")),
        _text(base, "unknown citation", "A10", text.replace(_PASSAGE, "ps_" + "f" * 12)),
        replace(old_case, name="wrong citation revision", expected="A10"),
        _text(base, "malformed citation", "A10", text.replace(f"[[C:{_PASSAGE}]]", "[[C:bad]]")),
        replace(
            base,
            name="citation resolution raised",
            expected="A10",
            verifier=replace(base.verifier, broken=frozenset({"passage"})),
        ),
        # WP17: an answer that cites an AoC chain and a shock ladder audits both.
        _second_chain(
            two_chains,
            "second chain reproduction failed",
            ladder.model_copy(
                update={
                    "reproduction": (
                        ReproductionProof(
                            candidate=_LADDER_BASE, official=_CLOSE, verdict="different"
                        ),
                    )
                }
            ),
        ),
        _second_chain(
            two_chains,
            "second chain official run differs",
            ladder.model_copy(update={"officials": {"official_base": _OPEN}}),
        ),
        _second_chain(two_chains, "second chain not audited", None),
    )
