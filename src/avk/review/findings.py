"""What a reviewer must look at, and the decisions that are still open.

Findings come from facts in the runs. A pack never closes a decision: every one is written
as open, with no name against it.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import polars as pl

from avk.outputs.labels import product_label
from avk.review.controls import FAILS, UNKNOWN, ControlTotal
from avk.review.figures import (
    Difference,
    Figure,
    dictionary,
    measure_label,
    proposed_definitions,
)
from avk.review.finished import PATH, STEP, FinishedRun, names_policy
from avk.runs.operator.kinds import CLOSING
from avk.runs.pairing import PairCheck

BLOCKER = "blocker"
REVIEW = "review"
INFO = "info"
_STANDARD_LOG = ("Run started", "Run completed", "Read input table")


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    message: str
    remedy: str
    where: str


@dataclass(frozen=True)
class Decision:
    """A question for a person. `state` is always open when a pack is written."""

    id: str
    question: str
    why: str
    role: str
    finding: str | None
    state: str = "open"
    by: str | None = None
    at: str | None = None
    note: str | None = None


def control_findings(controls: Iterable[ControlTotal]) -> list[Finding]:
    found = [
        Finding(
            "control total",
            BLOCKER,
            f"{control.name} does not tie. {control.note}",
            "Find the cause and value again, or explain the difference.",
            control.name,
        )
        for control in controls
        if control.status == FAILS
    ]
    missing = sorted({c.name for c in controls if c.status == UNKNOWN})
    if missing:
        found.append(
            Finding(
                "control not available",
                INFO,
                ("1 control total" if len(missing) == 1 else f"{len(missing)} control totals")
                + f" could not be checked: {'; '.join(missing)}.",
                "Check them against the original files.",
                "control totals",
            )
        )
    return found


def _still_in_force(run: FinishedRun) -> Iterable[Finding]:
    """The projection ends before the book does: later cashflows are in no result."""
    meanings = dictionary(run, seriatim=False)
    for table in run.named("aggregate"):
        names = [
            name
            for name in table.columns
            if (row := meanings.get((table.product or "", name), {})).get("Kind") == CLOSING
            and row.get("Units") == "lives"
        ]
        if not names or STEP not in table.columns or table.case != run.cases[0]:
            continue
        last = table.scan().filter(pl.col(STEP) == pl.col(STEP).max()).select(names).collect()
        values = [value for row in last.iter_rows() for value in row if value is not None]
        lives = max((float(value) for value in values if value == value), default=0.0)
        if lives > 1e-9:
            yield Finding(
                "projection horizon",
                REVIEW,
                f"{table.product}: {lives:,.4f} lives are still in force when the projection ends. "
                "Cashflows after that month are in no result.",
                "Confirm the projection term, or lengthen it and value again.",
                str(table.product),
            )


def _missing_tables(run: FinishedRun, whose: str) -> Iterable[Finding]:
    """A product or a case that was valued but whose tables are not all in the folder."""
    kinds: dict[tuple[str | None, str | None], set[str]] = {}
    for table in run.tables:
        kinds.setdefault((table.product, table.case), set()).add(table.kind)
    run_type = run.settings.get("Run_Type")
    if run_type not in ("Valuation", "Sensitivities", "IFRS17"):
        return  # the capital runs write one table for the whole run, not one for each case
    options = (run.record.get("scope") or {}).get("outputs") or {}
    always = {"aggregate"} | ({"seriatim"} if options.get("aggregate_only") is False else set())
    if options.get("per_policy_month"):
        always.add("policy months")
    if run_type == "IFRS17":
        always |= {"IFRS 17 groups", "IFRS 17 policies"}
    gone = []
    for code in run.codes:
        # A case writes what every other case of its product writes.
        expected = always.union(*(kinds.get((code, case), ()) for case in run.cases))
        for case in run.cases:
            absent = expected - kinds.get((code, case), set())
            if absent:
                gone.append(f"{product_label(code)}, {case} ({', '.join(sorted(absent))})")
    rolled = "Roll_Forward" in (run.settings.get("IFRS17") or {})
    if rolled and not run.named("IFRS 17 roll-forward"):
        gone.append("IFRS 17 roll-forward")
    if len(run.cases) > 1 and not run.named("case impact"):
        gone.append("the changes by case")
    if gone:
        yield Finding(
            "output missing",
            BLOCKER,
            f"{whose}The run valued this, but its folder does not hold the tables: "
            f"{'; '.join(gone)}.",
            "Restore the output folder, or value again.",
            "results",
        )


def output_findings(run: FinishedRun, side: str = "") -> list[Finding]:
    """Whether the output folder still holds what the run wrote. `side` names one run of a pair."""
    kept, found = run.outputs_kept, []
    whose = f"{side}: " if side else ""
    for state, severity, text, remedy in (
        (
            "changed",
            BLOCKER,
            "changed after the run wrote them",
            "Restore the files of the run, or value again. Do not use the figures shown here.",
        ),
        (
            "missing",
            BLOCKER,
            "written by the run and no longer in its folder",
            "Restore the output folder, or value again.",
        ),
        (
            "added",
            REVIEW,
            "in the folder of the run but not written by it, so they are left out",
            "Confirm that they do not belong to this run.",
        ),
    ):
        names = kept.get(state, ())
        if names:
            shown = ", ".join(names[:10]) + (f" and {len(names) - 10} more" if names[10:] else "")
            message = f"{whose}{len(names)} file(s) {text}: {shown}."
            found.append(Finding(f"output {state}", severity, message, remedy, "results"))
    return found if kept.get("missing") else [*found, *_missing_tables(run, whose)]


def run_findings(run: FinishedRun, figures: Sequence[Figure]) -> list[Finding]:
    """What the run itself shows, on this computer and at this moment."""
    found = [*output_findings(run), *_still_in_force(run)]
    for state, severity, text in (
        ("changed", REVIEW, "changed since the run read it"),
        ("missing", INFO, "no longer where the run read it"),
    ):
        names = [item.name for item in run.inputs if item.state == state]
        if names:
            found.append(
                Finding(
                    f"input {state}",
                    severity,
                    f"{len(names)} input(s) {text}: {', '.join(names)}.",
                    "Keep the file with the recorded SHA-256: rebuilding the run needs it.",
                    "inputs",
                )
            )
    undefined = [f for f in figures if f.headline and f.value is None]
    for reason in dict.fromkeys(f.reason for f in undefined):
        names = list(
            dict.fromkeys(measure_label(f.measure) for f in undefined if f.reason == reason)
        )
        found.append(
            Finding(
                "undefined result",
                REVIEW,
                f"{len(names)} headline measure(s) have no value: {', '.join(names)}. {reason}",
                "Confirm that an undefined value is expected for this book.",
                "results",
            )
        )
    proposed = proposed_definitions(figures)
    if proposed:
        found.append(
            Finding(
                "proposed definition",
                REVIEW,
                f"{proposed} headline figure(s) use a measure definition that awaits review by the "
                "model's actuarial owner.",
                "Confirm the definitions shown with the results.",
                "results",
            )
        )
    log = run.folder / "main.log"
    if log.is_file():
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        notes = [line for line in dict.fromkeys(lines) if not line.startswith(_STANDARD_LOG)]
        notes = [note for note in notes if note.strip()]
        # A note is free text of the run: it is shown only when it surely names no policy.
        shown = [n for n in notes if run.identifiers_known and not names_policy(n, run.identifiers)]
        found.extend(Finding("run note", INFO, note, "", "run log") for note in shown[:20])
        if len(shown) < len(notes):
            why = "they name a policy" if run.identifiers_known else "they could name a policy"
            found.append(
                Finding(
                    "run note",
                    INFO,
                    f"{len(notes) - len(shown)} note(s) of the run are left out because {why}.",
                    "Read main.log in the folder of the run.",
                    "run log",
                )
            )
    for code in run.codes:
        if any(PATH in t.columns for t in run.named("aggregate") if t.product == code) and (
            run.paths(code) is None
        ):
            found.append(
                Finding(
                    "path probabilities",
                    REVIEW,
                    f"{code} has a table with economic paths but no recorded probabilities.",
                    "Value again so that the mean over the paths can be shown.",
                    code,
                )
            )
    return found


def pair_findings(
    checks: Iterable[PairCheck], differences: Iterable[Difference], *, currency: bool
) -> list[Finding]:
    """The aspects on which the two runs differ. `currency` says that both are known to be in one
    currency even if a run does not record it."""
    known = "Currency" if currency else None
    found = []
    for check in checks:
        if not check.effect or (check.status == "unknown" and check.aspect == known):
            continue
        sides = f" A: {check.a}. B: {check.b}." if check.a or check.b else ""
        found.append(
            Finding(
                f"pair: {check.aspect.lower()}",
                {"block": BLOCKER, "review": REVIEW}.get(check.effect, INFO),
                f"{check.aspect} {check.status}.{sides} {check.detail}".strip(),
                "Confirm it from the source of each run."
                if check.status == "unknown"
                else "Value both runs on one basis before comparing them."
                if check.effect == "block"
                else "Accept the difference as part of the movement, or value again on one basis.",
                check.aspect,
            )
        )
    shown = [d for d in differences if d.headline]
    for status, side in (("new", "B"), ("gone", "A")):
        books = {(d.product, d.case) for d in shown if d.status == status}
        whole = [
            book
            for book in dict.fromkeys((d.product, d.case) for d in shown)
            if book in books
            and all(d.status == status for d in shown if (d.product, d.case) == book)
        ]
        if whole:
            names = ", ".join(" ".join(book) for book in whole)
            found.append(
                Finding(
                    f"pair: only in {side}",
                    REVIEW,
                    f"Only run {side} has results for: {names}.",
                    "Confirm that the runs were meant to differ in scope.",
                    "differences",
                )
            )
            shown = [d for d in shown if (d.product, d.case) not in whole]
    odd = [d for d in shown if d.status not in ("ok", "zero reference")]
    if odd:
        names = ", ".join(
            f"{product_label(d.product)}, {d.case}: {measure_label(d.measure)} ({d.status})"
            for d in odd
        )
        found.append(
            Finding(
                "pair: no difference",
                REVIEW,
                f"{len(odd)} headline measure(s) cannot be subtracted: {names}.",
                "Read each side on its own.",
                "differences",
            )
        )
    return found


def import_findings(record: Mapping[str, Any]) -> list[Finding]:
    """Open points the import recorded, and the rows it left out."""
    found = [
        Finding(
            f"import: {item.get('rule')}",
            str(item.get("severity")),
            str(item.get("message")),
            str(item.get("remedy") or ""),
            "policy import",
        )
        for item in record.get("findings") or ()
        if item.get("severity") in (BLOCKER, REVIEW)
    ]
    rejected = int(record["rows"]["rejected"])
    if rejected:
        reason = record.get("accept_rejected") or "none recorded"
        found.append(
            Finding(
                "import: rejected rows",
                REVIEW,
                f"{rejected} source row(s) were rejected and are not valued. "
                f"Reason given: {reason}.",
                "Confirm that valuing without them is acceptable.",
                "policy import",
            )
        )
    excluded = int(record["rows"]["excluded"])
    if excluded:
        found.append(
            Finding(
                "import: rows left out",
                REVIEW,
                f"{excluded} source row(s) were left out by a stated rule.",
                "Confirm the rule.",
                "policy import",
            )
        )
    return found


def currency_finding() -> Finding:
    return Finding(
        "currency",
        REVIEW,
        "The run does not record the currency of its amounts, so they are shown in $.",
        "State the currency wherever these results are used.",
        "scope",
    )


def ordered(findings: Iterable[Finding]) -> list[Finding]:
    rank = {BLOCKER: 0, REVIEW: 1, INFO: 2}
    return sorted(dict.fromkeys(findings), key=lambda finding: rank[finding.severity])


def open_decisions(findings: Iterable[Finding]) -> list[Decision]:
    """One decision for each point that needs a person, then the three sign-offs."""
    rows: list[tuple[str, str, str, str | None]] = [
        (
            "Is this acceptable for the stated use?",
            finding.message,
            "preparer and independent reviewer",
            f"{finding.rule}: {finding.where}",
        )
        for finding in findings
        if finding.severity in (BLOCKER, REVIEW)
    ]
    rows += [
        ("Are the scope and basis right?", "Only the preparer can confirm them.", "preparer", None),
        (
            "Are the results accepted?",
            "A second person checks the controls, findings and differences.",
            "independent reviewer",
            None,
        ),
        (
            "Are the results released for their stated use?",
            "Release is separate from review.",
            "person accountable for the results",
            None,
        ),
    ]
    return [
        Decision(f"D{number:02}", question, why, role, finding)
        for number, (question, why, role, finding) in enumerate(rows, 1)
    ]
