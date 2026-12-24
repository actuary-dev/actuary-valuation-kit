"""The three walkthroughs end to end through the real audit gate and release (plan 9, 8.6).

Every run here uses the default runtime: `governance.audit.audit` (checks A1 to A10, with the
gateway verifier re-reading each item), `governance.render.render` and
`governance.answer_record.build_answer_record`, over the invented demo world
(`agents/fixtures/world.py`) or the fixtures recorded from it. No model, network or engine.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path

import pytest

from avk_agents.agents.fixtures import world
from avk_agents.agents.gateway import FakeGateway, load_fixture
from avk_agents.agents.text import evidence_ids
from avk_agents.governance._language import lint_numbers
from avk_agents.governance.answer_record import build_answer_record
from avk_agents.governance.audit import audit
from avk_agents.governance.render import render

from . import support

pytestmark = pytest.mark.integration

# Figures the renderer must show, worked by hand from the invented book (fixtures/world.py):
FIGURES = {
    # Q1: closing total reserve 905,118,000 + 15,430,000 + 1,310,000 = 921,858,000 less the
    # opening 841,235,000 + 14,960,000 + 1,240,000 = 857,435,000 is a rise of 64,423,000,
    # which is 64,423,000 / 857,435,000 = 7.51 % of the opening. The chained economic step
    # moves the reserve by 48,000,000, the largest step (the primary driver).
    "q1_movement": ("64,423,000.00", "7.51%", "48,000,000.00", "**Economic**"),
    # Q2: the CSM movements 7,800,000 + 2,950,000 - 1,450,000 + 3,900,000 - 13,600,000 sum to
    # -400,000 (a fall); the release, -13,600,000, is the largest of them. On the Solvency II
    # side the bridge maps market risk, equity (24,100,000 - 21,400,000 = 2,700,000) plus
    # interest (6,900,000 - 6,200,000 = 700,000), 3,400,000; life underwriting, mortality
    # +50,000, lapse -400,000, expense +50,000 and catastrophe 0, -300,000; diversification,
    # (27,700,000 - 40,200,000) - (24,850,000 - 37,100,000) = -250,000; operational risk
    # 3,300,000 - 3,100,000 = 200,000. They add to 3,050,000, the capital movement
    # 31,000,000 - 27,950,000, so nothing is unexplained; market risk is the largest line.
    "q2_cross_basis": (
        "CSM fell by 400,000.00",
        "-13,600,000.00",
        "life underwriting risk -300,000.00, market risk 3,400,000.00, diversification "
        "-250,000.00 and operational risk 200,000.00, with 0.00 unexplained",
        "The largest Solvency II line of the bridge is market risk, 3,400,000.00",
    ),
    # Q3: the market-consistent BEL of 893,640,000 moves by the factor
    # 1 - 2.5 s - 45 s^2: at s = -0.01 by +2.05 % (+18,319,620) and at s = +0.01 by -2.95 %
    # (-26,362,380); the asymmetry ratio |down| / |up| is 18,319,620 / 26,362,380 = 0.69.
    # Effective duration: (18,319,620 + 26,362,380) / (2 * 0.01 * 893,640,000) = 2.50.
    # Floor off: (2.5% - 0.1%) / (2.5% + 0.1%) = 0.9231, so the change is about -0.23.
    "q3_asymmetry": (
        "18,319,620.00",
        "-26,362,380.00",
        "0.69×",
        "its effective duration 2.50 [",
        "the floor accounts for -0.23× of the ratio",
    ),
}
INTERRUPTS = {
    "q1_movement": ["approve_compute"],
    "q2_cross_basis": [],
    # The floor-off counterfactual overrides a parameter (reviewer), and its heavy estimate is
    # over the long-job threshold, so the thread waits for a decision to keep waiting.
    "q3_asymmetry": ["approve_compute", "approve_override", "job_running"],
}


def draft_text(outcome: support.Outcome) -> str:
    draft = outcome.state["draft"]
    return "\n\n".join((draft.markdown, *draft.caveats))


@pytest.mark.parametrize("name", list(support.WALKTHROUGHS))
def test_walkthrough_passes_the_real_audit(tmp_path: Path, name: str) -> None:
    question, _ = support.WALKTHROUGHS[name]
    rt = support.runtime(tmp_path)
    assert rt.auditor is audit and rt.renderer is render
    assert rt.recorder is build_answer_record
    outcome = asyncio.run(support.ask(rt, question))

    assert outcome.status == "answered", outcome.state.get("reason")
    assert [i["kind"] for i in outcome.interrupts] == INTERRUPTS[name]
    report = outcome.state["audit"]
    assert report.verdict == "pass" and report.attempt == 1
    assert [c.check for c in report.checks] == [f"A{n}" for n in range(1, 11)]
    assert all(c.passed for c in report.checks)
    assert outcome.state["tool_calls"] <= 40

    # The released record is the audited snapshot, rendered: no placeholder survives.
    (record,) = rt.ledger.answers("thread-1")
    assert record.status == "answered" and record.verdict == "pass"
    assert record.answer_id == outcome.state["answer_id"]
    assert record.draft == outcome.state["draft"]
    assert "{{E:" not in record.markdown and "[[C:" not in record.markdown
    assert "### Evidence appendix" in record.markdown
    assert record.appendix and record.citations
    for figure in FIGURES[name]:
        assert figure in record.markdown
    # P1: the draft carries no figure outside a placeholder, digits or words.
    assert not lint_numbers(draft_text(outcome))


@pytest.mark.parametrize("name", list(support.WALKTHROUGHS))
def test_recorded_fixture_replays_to_the_same_answer(tmp_path: Path, name: str) -> None:
    """FakeGateway serves the committed fixture: same tool results, same audited answer."""
    question, _ = support.WALKTHROUGHS[name]
    gateway = FakeGateway(load_fixture(name), name=name)
    rt = support.runtime(tmp_path, gateway)
    outcome = asyncio.run(support.ask(rt, question))
    assert outcome.status == "answered", outcome.state.get("reason")
    assert not gateway.missing
    replayed = outcome.state["markdown"]

    live = asyncio.run(support.ask(support.runtime(tmp_path / "live"), question))
    assert replayed == live.state["markdown"]
    assert outcome.state["answer_id"] == live.state["answer_id"]


@pytest.mark.parametrize("shift", [0.0, 0.1])
def test_inert_floor_parameter_is_reported_in_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shift: float
) -> None:
    """Plan §9.3: with the same ladder, the ratio difference is zero. Adding 0.10 only
    to the floor-off down point changes the ratio by 0.10 / 26,362,380, about 3.8e-9.
    That is below the absolute parity term 1e-8 times the ratio scale, about 6.9e-9.
    """
    ladder_values = world.ladder_values

    def inert_floor(
        base: Mapping[str, float], shock: float, *, floor: bool = True
    ) -> dict[str, float]:
        values = ladder_values(base, shock, floor=floor)
        if not floor:
            values["ul.mc_bel"] = ladder_values(base, shock)["ul.mc_bel"]
            if shock < 0:
                values["ul.mc_bel"] += shift
        return values

    monkeypatch.setattr(world, "ladder_values", inert_floor)
    outcome = asyncio.run(support.ask(support.runtime(tmp_path), support.Q3))
    assert outcome.status == "answered", outcome.state.get("reason")
    markdown = outcome.state["markdown"]
    claim = next(line for line in markdown.splitlines() if "does not drive the asymmetry" in line)
    assert "the days-based floor parameter does not drive the asymmetry" in claim
    assert "×" not in claim
    assert "the floor accounts for" not in markdown
    assert "non-negativity floor itself is code and cannot be switched off" in markdown


def test_chosen_shock_family_appears_in_the_interpretation(tmp_path: Path) -> None:
    """Plan §§8.5 and 9.3: an unnamed shock family prompts a choice. The selected interest
    reading defines the analysis scope and places no limitation on the evidence.
    """
    question = "Why is the unit-linked sensitivity asymmetric?"
    outcome = asyncio.run(support.ask(support.runtime(tmp_path), question))
    assert outcome.status == "answered", outcome.state.get("reason")
    assert outcome.interrupts[0]["kind"] == "clarify_scope"
    markdown = outcome.state["markdown"]
    assert "**Interpretation.** Interest-rate shocks, as chosen." in markdown
    assert all("Interest-rate shocks" not in c for c in outcome.state["draft"].caveats)


@pytest.mark.parametrize("name", list(support.WALKTHROUGHS))
def test_committed_fixtures_are_current(tmp_path: Path, name: str) -> None:
    """Re-recording the demo world gives the committed fixture (regenerate with
    `uv run python -m tests.agents.support`)."""
    document, outcome = asyncio.run(support.record(name, tmp_path))
    assert outcome.status == "answered"
    committed = [(c.server, c.tool, c.arguments, c.responses) for c in load_fixture(name)]
    assert [
        (c["server"], c["tool"], c["arguments"], c["responses"]) for c in document["calls"]
    ] == committed


VARIANTS = {
    # A basis other than the headline: the chain's intermediate runs must carry the measure,
    # and the chain is audited only when the draft cites it (A6).
    "Why did the unit-linked best-estimate reserves increase?": ("ul.be_reserve",),
    # Own funds net a valuation figure against a capital figure: with no verified cross-basis
    # bridge the two parts are reported apart (A8), and the premise is left untested.
    "Why did unit-linked own funds fall under Solvency II while the CSM rose under IFRS 17?": (
        "ul.vif",
        "capital.risk_margin_proxy",
    ),
    "How do the unit-linked technical provisions compare between Solvency II and IFRS 17?": (
        "ul.mc_bel",
    ),
    "Why did the unit-linked SCR rise while the CSM fell?": ("capital.total",),
    "Why did unit-linked reserves fall?": ("ul.total_reserve",),
    "What drives the unit-linked reserve movement by portfolio?": ("ul.total_reserve",),
}


@pytest.mark.parametrize("question", list(VARIANTS))
def test_question_variants_pass_the_real_audit(tmp_path: Path, question: str) -> None:
    """Rephrasings and other measures reach the same audited release on the first attempt."""
    outcome = asyncio.run(support.ask(support.runtime(tmp_path), question))
    assert outcome.status == "answered", outcome.state.get("reason")
    report = outcome.state["audit"]
    assert report.verdict == "pass" and report.attempt == 1
    evidence = outcome.state["evidence"]
    queue = list(evidence_ids(outcome.state["draft"].markdown))
    cited: set[str] = set()
    while queue:
        item = evidence[queue.pop()]
        cited.add(item.measure)
        queue.extend(item.provenance.parents)
    assert set(VARIANTS[question]) <= cited
    assert not lint_numbers(draft_text(outcome))
