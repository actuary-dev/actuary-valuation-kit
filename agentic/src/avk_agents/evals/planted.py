"""Planted drafts (plan section 14): errors planted into real, released answers, each of
which the audit gate must block at its own check, and the gate cases of governance.planted.

Every answered thread yields, where its draft allows it:

- `free figure` (A1): the first placeholder replaced by its own formatted value, so the
  figure is right but no longer traceable;
- `unknown evidence` (A2): the first placeholder pointing at an evidence id nobody stored;
- `tampered evidence` (A3): the first placeholder's ledger item with a changed value under
  its old id and digest;
- `wrong direction` (A5): a direction word beside a figure reversed (rose and fell,
  increased and decreased);
- `fabricated citation` (A10): the first citation pointing at a passage nobody retrieved.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from avk_agents.governance.audit import audit
from avk_agents.governance.planted import AuditCase, clean_cases, planted_cases
from avk_agents.governance.render import CITATION_TOKEN, EVIDENCE_TOKEN, format_value
from avk_agents.schemas.plan import AuditReport, CheckId

from .driver import AuditInputs, ExampleRun
from .evaluators import Score

UNKNOWN_EVIDENCE = "ev_" + "0" * 12
UNKNOWN_PASSAGE = "ps_" + "0" * 12
_FLIPS = {"rose": "fell", "fell": "rose", "increased": "decreased", "decreased": "increased"}
_DIRECTION = re.compile(r"\b(rose|fell|increased|decreased)\b")


@dataclass(frozen=True)
class PlantedDraft:
    name: str
    check: CheckId
    inputs: AuditInputs


def _with_text(inputs: AuditInputs, markdown: str) -> AuditInputs:
    draft = inputs.draft.model_copy(update={"markdown": markdown})
    return AuditInputs(
        draft, inputs.findings, inputs.evidence, inputs.passages, inputs.verifier,
        inputs.scope, inputs.owner,
    )  # fmt: skip


def _flip_direction(markdown: str) -> str | None:
    """Reverse the first direction word in a sentence that also holds a figure."""
    offset = 0
    for sentence in re.split(r"(?<=[.\n])", markdown):
        word = _DIRECTION.search(sentence)
        if word and EVIDENCE_TOKEN.search(sentence):
            start = offset + word.start()
            return markdown[:start] + _FLIPS[word.group(1)] + markdown[offset + word.end() :]
        offset += len(sentence)
    return None


def planted_drafts(inputs: AuditInputs) -> list[PlantedDraft]:
    markdown = inputs.draft.markdown
    planted: list[PlantedDraft] = []
    token = EVIDENCE_TOKEN.search(markdown)
    if token is not None:
        key, fmt = token.group(1), token.group(2)
        item = inputs.evidence[key]
        literal = format_value(item, fmt)
        free = markdown[: token.start()] + literal + markdown[token.end() :]
        planted.append(PlantedDraft("free figure", "A1", _with_text(inputs, free)))
        unknown = markdown.replace(token.group(0), f"{{{{E:{UNKNOWN_EVIDENCE}|{fmt}}}}}", 1)
        planted.append(PlantedDraft("unknown evidence", "A2", _with_text(inputs, unknown)))
        if item.value is not None:
            changed = item.model_copy(update={"value": item.value * 1.01 + 1.0})
            tampered = AuditInputs(
                inputs.draft, inputs.findings, {**inputs.evidence, key: changed},
                inputs.passages, inputs.verifier, inputs.scope, inputs.owner,
            )  # fmt: skip
            planted.append(PlantedDraft("tampered evidence", "A3", tampered))
    flipped = _flip_direction(markdown)
    if flipped is not None:
        planted.append(PlantedDraft("wrong direction", "A5", _with_text(inputs, flipped)))
    citation = CITATION_TOKEN.search(markdown)
    if citation is not None:
        fabricated = markdown.replace(citation.group(0), f"[[C:{UNKNOWN_PASSAGE}]]", 1)
        planted.append(PlantedDraft("fabricated citation", "A10", _with_text(inputs, fabricated)))
    return planted


def _blocked(report: AuditReport, check: CheckId | None) -> bool:
    failed = {c.check for c in report.checks if not c.passed}
    return report.verdict == "fail" and (check is None or check in failed)


async def _case(case: AuditCase) -> AuditReport:
    return await audit(
        case.draft, case.findings, case.evidence, case.passages, case.verifier, case.scope
    )


async def gate_cases() -> tuple[Score, Score]:
    """(block rate, clean pass rate) over the gate cases of governance.planted."""
    blocked, clean = Score("gate_block_rate"), Score("clean_pass_rate")
    for case in planted_cases():
        report = await _case(case)
        failed = sorted(c.check for c in report.checks if not c.passed)
        blocked.add(_blocked(report, case.expected), f"gate case {case.name}: failed {failed}")
    for case in clean_cases():
        report = await _case(case)
        clean.add(report.verdict != "fail", f"gate case {case.name}: {report.verdict}")
    return blocked, clean


async def answer_drafts(runs: Iterable[ExampleRun], blocked: Score, clean: Score) -> None:
    """Plant errors into every answered thread's draft; its unchanged draft must pass."""
    for run in runs:
        if run.inputs is None or run.reaudit is None:
            continue
        label = f"{run.target}:{run.example.id}"
        clean.add(run.reaudit.verdict != "fail", f"{label}: re-audit {run.reaudit.verdict}")
        for planted in planted_drafts(run.inputs):
            report = await planted.inputs.audit()
            failed = sorted(c.check for c in report.checks if not c.passed)
            blocked.add(
                _blocked(report, planted.check),
                f"{label}: {planted.name} ({planted.check}) failed {failed}",
            )
