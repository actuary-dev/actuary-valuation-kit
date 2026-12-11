"""Audit checks and planted-error evaluation (plan §8.6 and §14)."""

import asyncio
from dataclasses import replace

import pytest

from avk_agents.governance.audit import Critique, ReproductionProof, audit
from avk_agents.governance.planted import AuditCase, clean_case, clean_cases, planted_cases
from avk_agents.schemas.plan import Draft
from avk_agents.schemas.provenance import EvidenceItem, result_sha256, seal, sha256_hex


@pytest.mark.parametrize("case", planted_cases(), ids=lambda case: case.name)
def test_planted_error(case: AuditCase) -> None:
    report = asyncio.run(
        audit(case.draft, case.findings, case.evidence, case.passages, case.verifier, case.scope, 1)
    )
    assert report.verdict == "fail"
    assert case.expected in {check.check for check in report.checks if not check.passed}


@pytest.mark.parametrize("case", clean_cases(), ids=lambda case: case.name)
def test_clean_control(case: AuditCase) -> None:
    report = asyncio.run(
        audit(case.draft, case.findings, case.evidence, case.passages, case.verifier, case.scope)
    )
    assert report.verdict == "pass", report


def test_numeral_exceptions() -> None:
    case = clean_case()
    draft = Draft(
        markdown=(
            "As at 2026-01-15, Q1 discussed IFRS 17, Solvency II, Article 77(5), "
            "S0, and registered Variant 7."
        )
    )
    scope = case.scope.model_copy(update={"variant_names": ("Variant 7",)})
    report = asyncio.run(audit(draft, (), case.evidence, case.passages, case.verifier, scope))
    assert report.verdict == "pass", report


@pytest.mark.parametrize(
    "measure,drift,expected",
    [
        ("cashflows_reserves", 0.00005, "pass"),
        ("decrements_deaths", 0.00005, "fail"),
    ],
)
def test_fresh_result_uses_the_existing_tolerance_classes(
    measure: str, drift: float, expected: str
) -> None:
    case = clean_case()
    original = next(iter(case.evidence.values()))

    def stamp(item: EvidenceItem, value: float) -> EvidenceItem:
        provenance = item.provenance.model_copy(
            update={"result_sha256": result_sha256(value=value)}
        )
        return seal(
            item.model_copy(update={"provenance": provenance, "measure": measure, "value": value})
        )

    saved = stamp(original, 100.0)
    current = stamp(original, 100.0 + drift)
    evidence = {saved.evidence_id: saved}
    draft = Draft(markdown="Opening reserve {{E:" + saved.evidence_id + "|money}}.")
    verifier = replace(case.verifier, evidence=evidence, overrides={saved.evidence_id: current})
    report = asyncio.run(audit(draft, (), evidence, {}, verifier, case.scope))
    # At 100, the value tolerance exceeds 0.0001 and decrement tolerance is 0.00000011.
    assert report.verdict == expected, report


def test_critic_cannot_approve_or_add_numbers() -> None:
    def critic(draft: Draft) -> Critique:
        assert draft.markdown
        return Critique(caveats=("The effect is larger by 25%.",))

    case = clean_case()
    args = (case.findings, case.evidence, case.passages, case.verifier, case.scope)
    report = asyncio.run(audit(case.draft, *args, critic=critic))
    assert report.verdict == "qualified"
    assert report.caveats == ("The advisory review could not be verified.",)

    def never_called(_: Draft) -> Critique:
        pytest.fail("The critic ran on a deterministic failure")

    bad = Draft(markdown="A free digit 3.")
    assert asyncio.run(audit(bad, *args, critic=never_called)).verdict == "fail"


def test_scope_roles_bound_evidence_without_an_explicit_allowlist() -> None:
    case = clean_case()
    scope = {"run_ids": {"opening": case.scope.run_ids["opening"]}}
    report = asyncio.run(
        audit(case.draft, case.findings, case.evidence, case.passages, case.verifier, scope)
    )
    assert any(check.check == "A2" and not check.passed for check in report.checks)


def test_shock_proof_matches_the_consumed_chain() -> None:
    case = clean_case()
    opening, closing = case.scope.run_ids["opening"], case.scope.run_ids["closing"]
    run = case.verifier.runs[closing].model_copy(update={"parent_run_ids": (opening,)})
    verifier = replace(case.verifier, runs={**case.verifier.runs, closing: run})
    current = next(item for item in case.evidence.values() if item.label == "Closing reserve")
    draft = Draft(markdown="The shocked reserve was {{E:" + current.evidence_id + "|money}}.")
    args = (draft, (), case.evidence, case.passages, verifier)
    assert any(
        check.check == "A6" and not check.passed
        for check in asyncio.run(audit(*args, case.scope)).checks
    )

    proof = ReproductionProof(candidate=closing, official=opening, verdict="bitwise")
    scope = case.scope.model_copy(
        update={
            "run_ids": {"official_base": opening},
            "allowed_run_ids": frozenset({opening, closing}),
            "reproduction_kind": "shock",
            "chain_run_ids": (closing,),
            "reproduction_pairs": ((closing, opening),),
            "reproduction": (proof,),
        }
    )
    report = asyncio.run(audit(*args, scope))
    assert report.verdict == "pass", report

    unrelated = scope.model_copy(
        update={
            "reproduction_pairs": ((opening, closing),),
            "reproduction": (
                ReproductionProof(candidate=opening, official=closing, verdict="bitwise"),
            ),
        }
    )
    failure = asyncio.run(audit(*args, unrelated))
    assert any(check.check == "A6" and not check.passed for check in failure.checks)


def test_sql_projection_cannot_expose_personal_fields() -> None:
    case = clean_case()
    original = next(iter(case.evidence.values()))
    sql = 'SELECT "Date of Birth" FROM demo'
    p = original.provenance.model_copy(
        update={"query_sql": sql, "query_sha256": sha256_hex(sql.encode())}
    )
    item = seal(original.model_copy(update={"provenance": p}))
    evidence = {item.evidence_id: item}
    draft = Draft(markdown="Amount {{E:" + item.evidence_id + "|money}}.")
    verifier = replace(case.verifier, evidence=evidence)
    report = asyncio.run(audit(draft, (), evidence, {}, verifier, case.scope))
    assert any(check.check == "A9" and not check.passed for check in report.checks)


def test_unbacked_movement_fails_without_a_free_number() -> None:
    case = clean_case()
    report = asyncio.run(
        audit(Draft(markdown="Reserves decreased."), (), {}, {}, case.verifier, case.scope)
    )
    assert any(check.check == "A5" and not check.passed for check in report.checks)


def test_trailing_citation_cannot_support_the_next_sentence() -> None:
    case = clean_case()
    citation = "[[C:" + next(iter(case.passages)) + "]]"
    draft = Draft(
        markdown=f"The review was filed. {citation} The balance is calculated by discounting."
    )
    report = asyncio.run(
        audit(
            draft,
            (),
            case.evidence,
            case.passages,
            case.verifier,
            case.scope,
        )
    )
    assert any(check.check == "A10" and not check.passed for check in report.checks)


def test_clean_draft_and_advisory_critic() -> None:
    case = clean_case()

    async def critic(draft: Draft) -> Critique:
        assert draft == case.draft
        return Critique(caveats=("The mix effect remains uncertain.",))

    args = (case.draft, case.findings, case.evidence, case.passages, case.verifier, case.scope, 2)
    report = asyncio.run(audit(*args))
    assert report.verdict == "pass"
    assert len(report.checks) == 10
    assert report.attempt == 2
    qualified = asyncio.run(audit(*args, critic=critic))
    assert qualified.verdict == "qualified"
    assert qualified.caveats == ("The mix effect remains uncertain.",)


def _a9(draft: Draft, evidence: dict[str, EvidenceItem]) -> bool:
    case = clean_case()
    verifier = replace(case.verifier, evidence=evidence)
    report = asyncio.run(audit(draft, (), evidence, case.passages, verifier, case.scope))
    return next(check.passed for check in report.checks if check.check == "A9")


def _relabel(item: EvidenceItem, filters: dict[str, str]) -> EvidenceItem:
    return seal(item.model_copy(update={"filters": filters}))


def test_analytic_row_labels_are_not_policy_groupings() -> None:
    """A non-closing identity residual can be cited (WP8 seam 2), while groupings still need
    their cell sizes.

    The clean case's movement is derived from the opening and closing reserves (130 - 100).
    Labelled as an identity's residual that does not hold, it is a row of the analytic's
    result, so A9 passes with no cell attestation. The same labels on a source item, or a
    derived item whose input is a variant cell with no attested size, still fail A9.
    """
    case = clean_case()
    by_label = {item.label: item for item in case.evidence.values()}
    opening, closing = by_label["Opening reserve"], by_label["Closing reserve"]
    delta = by_label["Reserve movement"]
    labels = {"component": "residual", "holds": "false"}

    residual = _relabel(delta, labels)
    evidence = {opening.evidence_id: opening, closing.evidence_id: closing}
    evidence[residual.evidence_id] = residual
    draft = Draft(markdown="Unexplained {{E:" + residual.evidence_id + "|money}}.")
    assert _a9(draft, evidence)

    labelled_source = _relabel(closing, labels)
    draft = Draft(markdown="Amount {{E:" + labelled_source.evidence_id + "|money}}.")
    assert not _a9(draft, {labelled_source.evidence_id: labelled_source})

    cell = _relabel(closing, {"variant_id": "V1"})
    provenance = residual.provenance.model_copy(
        update={"parents": (opening.evidence_id, cell.evidence_id)}
    )
    over_cell = seal(residual.model_copy(update={"provenance": provenance}))
    evidence = {item.evidence_id: item for item in (opening, cell, over_cell)}
    draft = Draft(markdown="Unexplained {{E:" + over_cell.evidence_id + "|money}}.")
    assert not _a9(draft, evidence)


def test_deduplicated_endpoints_reproduce_by_identity() -> None:
    """The engine runs S0 and Sn of a chain as the official runs themselves when the
    computation is the same (one content-addressed run id), so a two-run chain whose
    endpoints are the official opening and closing runs passes A6 with bitwise proofs. A
    self-proof that is only within tolerance cannot be an identity and still fails."""
    case = clean_case()
    opening, closing = case.scope.run_ids["opening"], case.scope.run_ids["closing"]
    scope = case.scope.model_copy(
        update={
            "run_ids": {"official_opening": opening, "official_closing": closing},
            "reproduction_kind": "aoc",
            "chain_run_ids": (opening, closing),
            "reproduction_pairs": ((opening, opening), (closing, closing)),
            "reproduction": (
                ReproductionProof(candidate=opening, official=opening, verdict="bitwise"),
                ReproductionProof(candidate=closing, official=closing, verdict="bitwise"),
            ),
        }
    )
    args = (case.draft, case.findings, case.evidence, case.passages, case.verifier)
    report = asyncio.run(audit(*args, scope))
    assert report.verdict == "pass", report

    loose = scope.model_copy(
        update={
            "reproduction": (
                ReproductionProof(candidate=opening, official=opening, verdict="bitwise"),
                ReproductionProof(candidate=closing, official=closing, verdict="within_tolerance"),
            )
        }
    )
    report = asyncio.run(audit(*args, loose))
    assert any(check.check == "A6" and not check.passed for check in report.checks)


def test_counterfactual_children_need_a_declaration() -> None:
    """A run with a parent is part of the audited chain, unless the facts declare it a run
    of an approved override counterfactual, which reproduces no official run by design. A
    declared counterfactual run may not also stand in the chain."""
    case = clean_case()
    opening, closing = case.scope.run_ids["opening"], case.scope.run_ids["closing"]
    run = case.verifier.runs[closing].model_copy(update={"parent_run_ids": (opening,)})
    verifier = replace(case.verifier, runs={**case.verifier.runs, closing: run})
    current = next(item for item in case.evidence.values() if item.label == "Closing reserve")
    draft = Draft(
        markdown="Without the floor the reserve was {{E:" + current.evidence_id + "|money}}."
    )
    args = (draft, (), case.evidence, case.passages, verifier)
    assert any(
        check.check == "A6" and not check.passed
        for check in asyncio.run(audit(*args, case.scope)).checks
    )
    declared = case.scope.model_copy(update={"counterfactual_run_ids": frozenset({closing})})
    report = asyncio.run(audit(*args, declared))
    assert report.verdict == "pass", report
    in_chain = declared.model_copy(
        update={
            "run_ids": {"official_base": opening},
            "reproduction_kind": "shock",
            "chain_run_ids": (closing,),
            "reproduction_pairs": ((closing, opening),),
            "reproduction": (
                ReproductionProof(candidate=closing, official=opening, verdict="bitwise"),
            ),
        }
    )
    failure = asyncio.run(audit(*args, in_chain))
    assert any(check.check == "A6" and not check.passed for check in failure.checks)
