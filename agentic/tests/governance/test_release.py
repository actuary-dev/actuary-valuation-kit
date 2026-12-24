"""Rendering, answer records and policy-data boundaries (plan §§8.5–8.6 and R9)."""

import asyncio
import hashlib
import hmac
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest

from avk_agents.config import Settings
from avk_agents.governance.answer_record import build_answer_record
from avk_agents.governance.audit import Critique, audit
from avk_agents.governance.ledger_store import DuckDBLedger
from avk_agents.governance.planted import clean_case
from avk_agents.governance.pseudonymise import pseudonymise, pseudonymise_policy_number
from avk_agents.governance.redaction import contains_private_data, redact, scrub_text
from avk_agents.governance.render import format_value, render
from avk_agents.schemas.plan import Draft
from avk_agents.schemas.provenance import Unit


@pytest.mark.parametrize(
    ("unit", "value", "fmt", "expected"),
    [
        ("currency", 1234567.0, "money", "1,234,567.00"),
        ("currency", 1234567.0, "money_k", "1,234.57k"),  # 1234567 / 1000 = 1234.567
        ("currency", 1234567.0, "money_m", "1.23m"),  # 1234567 / 1000000 = 1.234567
        ("fraction", 0.0125, "pct", "1.25%"),  # 100 x 0.0125
        ("percent_points", 1.25, "pct", "1.25%"),
        ("basis_points", 125.0, "pct", "1.25%"),  # 125 bp / 100 pp per bp
        ("fraction", -0.0125, "bp", "-125.00 bp"),
        ("ratio", 0.5, "ratio", "0.50×"),
        ("lives", 1200.0, "count", "1,200"),
        ("months", 18.5, "count", "18.50 months"),
        ("fraction", 1.25, "raw", "1.25"),
        ("currency", -4773133.01, "money:abs", "4,773,133.01"),  # Magnitude of the fall.
        ("currency", -1234.0, "money_k:abs", "1.23k"),  # 1234 / 1000 = 1.234.
        ("fraction", -0.0125, "pct:abs", "1.25%"),  # 0.0125 x 100.
        ("fraction", -0.0125, "bp:abs", "125.00 bp"),  # 0.0125 x 10000.
        ("ratio", -0.5, "ratio:abs", "0.50×"),
        ("currency", -0.004, "money", "0.00"),  # Magnitude under half a cent.
        ("currency", -4999.0, "money_m", "0.00m"),  # -0.004999 million rounds to zero.
        ("fraction", -0.00004, "pct", "0.00%"),  # -0.004 percentage points.
        ("fraction", -0.0000004, "bp", "0.00 bp"),  # -0.004 basis points.
        ("ratio", -0.004, "ratio", "0.00×"),
        ("count", -0.25, "count", "0"),  # Nearest whole count is zero.
        ("duration", -0.067, "number", "-0.07"),  # Keep the sign and round to hundredths.
    ],
)
def test_format(unit: Unit, value: float, fmt: str, expected: str) -> None:
    item = next(iter(clean_case().evidence.values())).model_copy(
        update={"unit": unit, "value": value},
    )
    assert format_value(item, fmt) == expected


@pytest.mark.integration
def test_audited_answer_roundtrips_with_sources(tmp_path: Path) -> None:
    case = clean_case()
    draft = Draft(
        markdown=case.draft.markdown,
        finding_ids=case.draft.finding_ids,
        caveats=("The mix effect remains uncertain.",),
    )
    with DuckDBLedger(tmp_path / "ledger.duckdb") as ledger:
        ledger.record("thread", case.evidence.values())
        ledger.record_passages("thread", case.passages.values())
        passage = next(iter(case.passages.values()))
        ledger.record_passages("thread", [passage.model_copy(update={"score": 0.9})])
        with pytest.raises(ValueError):
            ledger.record_passages(
                "different thread", [passage.model_copy(update={"text": "Edited"})]
            )
        evidence, passages = ledger.items("thread"), ledger.passages("thread")
        report = asyncio.run(
            audit(draft, case.findings, evidence, passages, case.verifier, case.scope)
        )
        assert report.verdict == "pass", report
        markdown, citations, appendix = render(
            draft,
            evidence,
            passages,
            runs=case.verifier.runs,
            templates=case.scope.template_lineages,
        )
        assert "30.00" in markdown and "20.00" in markdown and "uncertain" in markdown
        assert citations == ("docs/reserves.md#discounting@" + "c" * 40,)
        assert appendix[0].valuation_dates == ("2025-01-01", "2026-01-01")
        assert appendix[0].templates == ("demo-term", "demo-term")
        answer = build_answer_record(
            thread_id="thread",
            question="Explain the result for policy number TERM000007",
            user_id="demo",
            draft=draft,
            evidence=evidence,
            passages=passages,
            runs=case.verifier.runs,
            templates=case.scope.template_lineages,
            audit=report,
            created_at=datetime(2026, 1, 2, tzinfo=UTC),
        )
        assert "TERM000007" not in answer.question
        assert answer.evidence_ids == tuple(row.evidence_id for row in appendix)
        assert answer.markdown == markdown
        assert answer.citations == citations
        ledger.record_answer(answer)
        ledger.record_answer(answer)
        assert ledger.answers() == (answer,)
        assert ledger.answers("other") == ()
        assert ledger.verify_chain()


def test_builder_binds_release_to_the_audited_draft_and_evidence() -> None:
    case = clean_case()
    report = asyncio.run(
        audit(
            case.draft,
            case.findings,
            case.evidence,
            case.passages,
            case.verifier,
            case.scope,
            critic=lambda _: Critique(caveats=("The mix effect remains uncertain.",)),
        )
    )
    answer = build_answer_record(
        thread_id="thread",
        question="Explain the movement",
        user_id="demo",
        draft=case.draft,
        evidence=case.evidence,
        passages=case.passages,
        audit=report,
    )
    assert answer.verdict == "qualified"
    assert "The mix effect remains uncertain." in answer.markdown
    with pytest.raises(ValueError, match="audited"):
        build_answer_record(
            thread_id="thread",
            question="Explain the movement",
            user_id="demo",
            draft=Draft(markdown="An unaudited amount of 123."),
            evidence=case.evidence,
            passages=case.passages,
            audit=report,
        )
    evidence = case.evidence.copy()
    key = case.findings[0].evidence_ids[0]
    evidence[key] = evidence[key].model_copy(update={"value": 999.0})
    with pytest.raises(ValueError, match="audited"):
        build_answer_record(
            thread_id="thread",
            question="Explain the movement",
            user_id="demo",
            draft=case.draft,
            evidence=evidence,
            passages=case.passages,
            audit=report,
        )


def test_redaction_and_pseudonyms(tmp_path: Path) -> None:
    settings = Settings.from_env(tmp_path / "first")
    another = Settings.from_env(tmp_path / "another")
    with ThreadPoolExecutor(max_workers=4) as workers:
        results = set(
            workers.map(lambda _: pseudonymise_policy_number("012345", settings), range(8))
        )
    [pseudonym] = results
    key = (settings.keys / "policy-pseudonyms.key").read_bytes()
    assert pseudonym == "pn_" + hmac.new(key, b"012345", hashlib.sha256).hexdigest()[:10]
    assert pseudonym != pseudonymise_policy_number("012345", another)
    assert pseudonymise("policy number 012345", settings) == f"policy number {pseudonym}"
    assert pseudonymise("Another count is 012345", settings) == "Another count is 012345"
    private = {
        "notes": ["RuntimeError: DOB: 1990-01-01", "Contact fake@mail.test"],
        "profile": {"Smoking Status": "Never", "keep": "TERM000003"},
    }
    assert contains_private_data(private)
    assert redact(private) == {
        "notes": ["RuntimeError: DOB: [REDACTED]", "Contact [REDACTED]"],
        "profile": {"keep": "[REDACTED]"},
    }
    assert scrub_text("DATE: 2026-01-01") == "DATE: 2026-01-01"
