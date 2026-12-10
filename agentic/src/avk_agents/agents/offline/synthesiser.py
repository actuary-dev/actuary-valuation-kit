"""Template synthesiser for the offline deterministic mode (plan sections 8.3 and 9).

Assembles the `Draft` from the findings: the interpretation first, then the answer, the
supporting evidence and the mechanisms, then caveats and what was considered and ruled out. Every
figure is a placeholder that a finding already carries, and the template adds no digit of its
own (P1): the result is checked before it leaves the synthesiser.
"""

from __future__ import annotations

from collections.abc import Sequence

from avk_agents.agents.text import assert_no_free_digits
from avk_agents.schemas.plan import Draft, Finding

RULED_OUT = "-ruled-out"

_SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Answer", ("movement", "driver")),
    ("Evidence", ("identity", "asymmetry")),
    ("Mechanisms", ("mechanism", "definition")),
)


def ruled_out(finding: Finding) -> bool:
    return finding.finding_id.endswith(RULED_OUT)


def synthesise(
    interpretation: str,
    findings: Sequence[Finding],
    *,
    caveats: Sequence[str] = (),
    family: str | None = None,
) -> Draft:
    """A digit-free narrative template from the findings, in plan 9's order."""
    lines: list[str] = []
    if interpretation:
        lines += ["**Interpretation.** " + interpretation.strip(), ""]
    used: list[str] = []
    for heading, kinds in _SECTIONS:
        chosen = [f for f in findings if f.kind in kinds and not ruled_out(f)]
        if heading == "Answer":
            chosen.sort(key=lambda f: (f.kind != "movement", f.rank or 0))
        if not chosen:
            continue
        lines.append(f"### {heading}")
        lines.append("")
        for finding in chosen:
            lines.append(finding.statement.strip())
            lines.append("")
            used.append(finding.finding_id)
    excluded = [f for f in findings if ruled_out(f)]
    if excluded:
        lines += ["### Considered and ruled out", ""]
        for finding in excluded:
            lines.append(f"- {finding.statement.strip()}")
            used.append(finding.finding_id)
        lines.append("")
    caveat_text = [f.statement.strip() for f in findings if f.kind == "caveat"]
    caveat_text += [c.strip() for c in caveats if c.strip()]
    caveat_text = list(dict.fromkeys(caveat_text))
    for finding in findings:
        if finding.kind == "caveat":
            used.append(finding.finding_id)
    # Caveats travel in `Draft.caveats`: the renderer lists them after the answer, with any the
    # audit's advisory review added (governance.render).
    if not used:
        lines.append("The analysis produced no finding that the evidence supports.")
    markdown = "\n".join(lines).strip() + "\n"
    assert_no_free_digits(markdown, f"offline draft ({family or 'question'})")
    return Draft(
        markdown=markdown,
        finding_ids=tuple(dict.fromkeys(used)),
        caveats=tuple(caveat_text),
    )


def topics(finding: Finding) -> set[str]:
    """Topics a finding's id carries after `f<attempt>-<task>-<n>` (see specialists.base)."""
    parts = finding.finding_id.split("-")[3:]
    return {part for part in parts if part not in ("ruled", "out")}


def attach_citations(findings: Sequence[Finding]) -> list[Finding]:
    """Give each uncited claim the citations of the definitions on its topic (A10).

    The methodology researcher cites passages for a topic ("floor", "x1", ...); a numeric
    finding on the same topic then cites them too, inserted before its closing full stop.
    """
    by_topic: dict[str, list[str]] = {}
    for finding in findings:
        if finding.kind == "definition" and finding.citations:
            for topic in topics(finding):
                by_topic.setdefault(topic, []).extend(finding.citations)
    out: list[Finding] = []
    for finding in findings:
        wanted = [c for t in sorted(topics(finding)) for c in by_topic.get(t, [])]
        wanted = [c for c in dict.fromkeys(wanted) if c not in finding.citations]
        if finding.kind == "definition" or not wanted:
            out.append(finding)
            continue
        marks = " ".join(f"[[C:{c}]]" for c in wanted)
        statement = finding.statement.rstrip()
        if statement.endswith("."):
            statement = f"{statement[:-1]} {marks}."
        else:
            statement = f"{statement} {marks}"
        out.append(
            finding.model_copy(
                update={
                    "statement": statement,
                    "citations": (*finding.citations, *wanted),
                }
            )
        )
    return out
