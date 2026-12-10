"""Build invented offline fixtures using the wire schemas and renderer (§§8.5, 8.6, 9)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from avk_agents.analytics.attribution import delta
from avk_agents.analytics.sensitivity import asymmetry_ratio
from avk_agents.analytics.tolerance import allowed, scale_of
from avk_agents.analytics.waterfall import check_rollforward
from avk_agents.governance.answer_record import build_answer_record
from avk_agents.governance.render import render_sha256
from avk_agents.schemas.data import BridgeStep, Waterfall, WaterfallGroup
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.plan import AuditReport, Draft, Plan, PlanTask
from avk_agents.schemas.provenance import (
    EvidenceItem,
    InputDigest,
    Provenance,
    RunRef,
    RunType,
    canonical_json,
    result_sha256,
    seal,
    sha256_hex,
    unsealed_id,
)
from avk_agents.schemas.service import (
    JobView,
    PendingInterrupt,
    ServiceInfo,
    ThreadEvent,
    ThreadSummary,
    ThreadView,
)
from avk_agents.schemas.tools import ComparisonResult, RunDescription
from avk_agents.semantic.registry import capabilities, load

ROOT = Path(__file__).resolve().parents[1] / "src/mocks/fixtures"
AT = datetime(2025, 7, 1, 9, 0, tzinfo=UTC)
USER = "demo-actuary"
PRODUCT = "UNIT_LINKED"
TEMPLATE = "ul-demo-official@1"
RESERVE = "ul.total_reserve"
Q1 = "What is the primary driver behind the increased reserves in the Unit-Linked (UL) block?"
Q2 = "Why is capital decreasing under IFRS 17 while increasing under Solvency II?"
Q3 = "Why are sensitivities less sensitive on a downward shock compared to an upward shock?"
Q4 = "Can we run the full Unit-Linked analysis of change?"
Q5 = "What is the full Solvency II own-funds movement for the Unit-Linked block?"


def digest(value: str) -> str:
    return sha256_hex(value.encode())


def run(label: str, day: str, run_type: RunType, *, curve: str | None = None) -> RunRef:
    spec = digest(label)
    file = InputDigest(
        logical_name="demo_curve", path="assumptions/curve.csv", sha256=digest(curve or day)
    )
    return RunRef(
        run_id="run_" + spec[:16],
        run_type=run_type,
        products=(PRODUCT,),
        valuation_date=date.fromisoformat(day),
        status="completed",
        engine_version="0.1.0",
        engine_build=digest("demo AVK wheel"),
        engine_commit=None,
        kernel_identities={PRODUCT: digest(f"demo {run_type} kernel")},
        spec_sha256=spec,
        config_sha256=digest(label + " config"),
        assumption_set_id=f"ul-demo-{day}@1",
        inputs=(file,),
        cases=("Base",),
        stresses=(),
        purpose=label,
        created_at=AT,
    )


OPENING = run("Opening official valuation", "2024-12-31", "Valuation")
CLOSING = run("Closing official valuation", "2025-06-30", "Valuation")
IFRS = run("Closing IFRS measurement", "2025-06-30", "IFRS17")
CAPITAL = run("Closing stress capital", "2025-06-30", "StressCapital")
IFRS_OPEN = run("Opening IFRS measurement", "2024-12-31", "IFRS17")
CAPITAL_OPEN = run("Opening stress capital", "2024-12-31", "StressCapital")
DOWN_RUN = run("Interest down-shock valuation", "2025-06-30", "Valuation", curve="closing -100 bp")
UP_RUN = run("Interest up-shock valuation", "2025-06-30", "Valuation", curve="closing +100 bp")
RUNS = {
    ref.run_id: ref
    for ref in (OPENING, CLOSING, IFRS, CAPITAL, IFRS_OPEN, CAPITAL_OPEN, DOWN_RUN, UP_RUN)
}
TEMPLATES: dict[RunType, str] = {
    "Valuation": TEMPLATE,
    "IFRS17": "ul-demo-ifrs@1",
    "StressCapital": "ul-demo-capital@1",
}


def evidence(
    label: str,
    value: float,
    refs: tuple[RunRef, ...],
    measure: str = RESERVE,
    *,
    basis: Any = "reserving",
    unit: Any = "currency",
    parents: tuple[EvidenceItem, ...] = (),
    function: str | None = None,
    arguments: dict[str, Any] | None = None,
    sign: str = "liability_positive",
) -> EvidenceItem:
    sql = None if function else "SELECT sum(amount) FROM demo_aggregate WHERE measure = ?"
    arguments = arguments if function else {"measure": measure, "label": label}
    return seal(
        EvidenceItem(
            evidence_id=unsealed_id(),
            label=label,
            measure=measure,
            basis=basis,
            step=1,
            unit=unit,
            sign_convention=sign,
            shape="scalar",
            value=value,
            provenance=Provenance(
                run_ids=tuple(ref.run_id for ref in refs),
                source_files=tuple(
                    InputDigest(
                        logical_name="aggregate_output",
                        path=f"{ref.run_id}/aggregate.csv",
                        sha256=digest(ref.run_id + " invented aggregate"),
                    )
                    for ref in refs
                ),
                query_sql=sql,
                query_sha256=digest(sql) if sql else None,
                function=function,
                function_version="0.0.1" if function else None,
                arguments_sha256=sha256_hex(canonical_json(arguments)),
                arguments=arguments,
                parents=tuple(p.evidence_id for p in parents),
                tool="actuarial-data/" + ("run_analytic" if function else "get_measure") + "@1.0.0",
                computed_at=AT,
                result_sha256=result_sha256(value=value),
            ),
        )
    )


def passage(path: str, anchor: str, heading: str, text: str, kind: Any) -> Passage:
    commit = digest("invented methodology revision")[:40]
    return Passage(
        passage_id="ps_" + sha256_hex(canonical_json([path, anchor, commit, text]))[:12],
        doc_id=path,
        path=path,
        anchor=anchor,
        commit=commit,
        heading=heading,
        text=text,
        doc_type=kind,
        product=PRODUCT,
        score=1.0,
    )


RESERVES = passage(
    "demo/methodology/unit-linked.md",
    "reserve-components",
    "Unit-linked reserve components",
    "In this invented walkthrough, the statutory total reserve comprises the unit reserve and "
    "the non-unit reserve. The sequential reserve bridge switches the valuation inputs in the "
    "recorded order. Its contributions describe that sequence.",
    "product",
)
BASIS = passage(
    "demo/methodology/reporting-bases.md",
    "measurement-perimeter",
    "Measurement perimeter",
    "The IFRS 17 insurance contract liability and the Solvency II stress capital measure have "
    "different purposes and scopes. A difference in direction does not provide a capital "
    "reconciliation.",
    "engine",
)
SHOCK = passage(
    "demo/methodology/sensitivities.md",
    "directional-interest-shocks",
    "Directional interest shocks",
    "Measure both directional changes from the same base and compare their absolute magnitudes. "
    "A floor can mute the movement, but isolating its effect requires a controlled rerun.",
    "product",
)

START = 125_000_000.0
END = 133_450_000.0
BASE = evidence("Opening statutory reserve", START, (OPENING,))
CLOSE = evidence("Closing statutory reserve", END, (CLOSING,))
AOC_STEPS = (
    ("Opening", START),
    ("Data roll-forward", 1_250_000.0),
    ("Economic assumptions", 6_200_000.0),
    ("Demographic assumptions", 1_450_000.0),
    ("Expenses", -450_000.0),
    ("Closing", END),
)


def waterfall(
    ref: RunRef,
    balance: str,
    measure: str,
    steps: tuple[tuple[str, float], ...],
    basis: Any,
    source_runs: tuple[RunRef, ...],
) -> Waterfall:
    check = check_rollforward(steps[0][1], steps[1:-1], steps[-1][1])
    assert check.closes and check.residual == 0
    csm = balance == "csm"
    return Waterfall(
        run_id=ref.run_id,
        measure=measure,
        balance=balance,
        group_by=("Product",) if csm else (),
        steps=tuple(
            evidence(
                label,
                value,
                source_runs,
                measure,
                basis=basis,
                sign="negative_movement" if label == "Release" else "signed_movement",
                arguments={"step": label},
                function="attribution.sequential" if balance == "aoc" else "waterfall.rollforward",
            )
            for label, value in steps
        ),
        groups=(
            WaterfallGroup(
                keys={"Product": PRODUCT},
                rows=1,
                steps=tuple(BridgeStep(name=label, value=value) for label, value in steps),
                residual=check.residual,
                allowed=check.allowed,
                closes=check.closes,
            ),
        )
        if csm
        else (),
        closes=check.closes,
        max_residual=abs(check.residual),
        rows=1,
        max_row_residual=abs(check.residual),
        release_sign="negative_movement",
        release_sign_holds=True,
        release_sign_violations=0,
    )


AOC = waterfall(CLOSING, "aoc", RESERVE, AOC_STEPS, "reserving", (OPENING, CLOSING))
CSM = waterfall(
    IFRS,
    "csm",
    "ifrs.csm_bridge",
    (
        ("Opening", 51_000_000.0),
        ("New business", 4_100_000.0),
        ("Interest accretion", 900_000.0),
        ("Experience", 200_000.0),
        ("Assumption changes", 0.0),
        ("Release", -3_200_000.0),
        ("Closing", 53_000_000.0),
    ),
    "ifrs_locked",
    (IFRS,),
)
IFRS_FIRST = evidence(
    "Opening best estimate liability",
    65_200_000.0,
    (IFRS_OPEN,),
    "ifrs.bel_current",
    basis="ifrs_current",
    sign="ifrs_bel",
)
IFRS_LAST = evidence(
    "Closing best estimate liability",
    62_050_000.0,
    (IFRS,),
    "ifrs.bel_current",
    basis="ifrs_current",
    sign="ifrs_bel",
)
CAP_FIRST = evidence(
    "Opening total stress capital",
    30_000_000.0,
    (CAPITAL_OPEN,),
    "capital.total",
    basis="none",
    sign="capital_requirement",
)
CAP_LAST = evidence(
    "Closing total stress capital",
    32_400_000.0,
    (CAPITAL,),
    "capital.total",
    basis="none",
    sign="capital_requirement",
)
LOW = 131_650_000.0
HIGH = 136_450_000.0
DOWN_LEVEL = evidence("Down-shock statutory reserve", LOW, (DOWN_RUN,))
UP_LEVEL = evidence("Up-shock statutory reserve", HIGH, (UP_RUN,))


def movement_item(a: EvidenceItem, b: EvidenceItem, label: str) -> EvidenceItem:
    assert a.value is not None and b.value is not None and b.measure is not None
    return evidence(
        label,
        delta(a.value, b.value),
        (RUNS[a.provenance.run_ids[0]], RUNS[b.provenance.run_ids[0]]),
        b.measure,
        basis=b.basis,
        parents=(a, b),
        sign="signed_movement",
        function="avk_agents.analytics.attribution.delta",
        arguments={"a": {"evidence_id": a.evidence_id}, "b": {"evidence_id": b.evidence_id}},
    )


IFRS_CHANGE = movement_item(IFRS_FIRST, IFRS_LAST, "IFRS 17 liability movement")
CAP_CHANGE = movement_item(CAP_FIRST, CAP_LAST, "Solvency II stress capital movement")
DOWN = movement_item(CLOSE, DOWN_LEVEL, "Down-shock change in statutory reserve")
UP = movement_item(CLOSE, UP_LEVEL, "Up-shock change in statutory reserve")
ASYMMETRY = asymmetry_ratio(LOW, END, HIGH)
assert ASYMMETRY is not None
RATIO = evidence(
    "Absolute down-to-up movement ratio",
    ASYMMETRY,
    (DOWN_RUN, CLOSING, UP_RUN),
    "sensitivity.asymmetry",
    unit="ratio",
    parents=(DOWN_LEVEL, CLOSE, UP_LEVEL),
    function="avk_agents.analytics.sensitivity.asymmetry_ratio",
    arguments={
        "v_minus": {"evidence_id": DOWN_LEVEL.evidence_id},
        "v0": {"evidence_id": CLOSE.evidence_id},
        "v_plus": {"evidence_id": UP_LEVEL.evidence_id},
    },
    sign="ratio_nonnegative",
)


def token(item: EvidenceItem, fmt: str = "money_m") -> str:
    return "{{E:" + item.evidence_id + "|" + fmt + "}}"


def citation(item: Passage) -> str:
    return "[[C:" + item.passage_id + "]]"


def comparison(a: EvidenceItem, b: EvidenceItem) -> ComparisonResult:
    assert a.value is not None and b.value is not None
    run_a, run_b = a.provenance.run_ids[0], b.provenance.run_ids[0]
    movement = movement_item(a, b, "Statutory reserve movement")
    difference = abs(delta(a.value, b.value))
    limit = allowed("value", a.value, scale_of((a.value, b.value)))
    verdict = {
        "verdict": "identical"
        if difference == 0
        else "within_tolerance"
        if difference <= limit
        else "different",
        "tolerance_class": "value",
        "max_abs_diff": difference,
        "allowed": limit,
    }
    return ComparisonResult(
        run_a=run_a,
        run_b=run_b,
        comparable=True,
        rows=[
            {
                "measure": RESERVE,
                "a": a,
                "b": b,
                "delta": movement,
                "parity": verdict,
            }
        ],
    )


def thread(
    key: str,
    question: str,
    interpretation: str,
    agent: Any,
    headline: str,
    body: str,
    figures: tuple[EvidenceItem, ...],
    source: Passage,
    *,
    caveat: str = "",
    failed: bool = False,
) -> ThreadView:
    verdict: Any = "fail" if failed else "qualified" if caveat else "pass"
    status: Any = "insufficient_evidence" if failed else "answered"
    draft = Draft(markdown=f"## {headline}\n\n{body}", caveats=(caveat,) if caveat else ())
    items = {item.evidence_id: item for item in figures}
    passages = {source.passage_id: source}
    details = (
        "All figures in the draft resolve to placeholders.",
        "Placeholders resolve to evidence in this thread.",
        "Stored sources and results match the demo snapshot.",
        "Derived figures reconcile to their recorded parents.",
        "Units, signs and direction agree with the claims.",
        "Required reproduction checks are recorded.",
        "Recorded movements close within tolerance.",
        "Comparison scope is stated in the answer.",
        "The answer uses aggregate demo evidence.",
        "Methodology citations resolve to the recorded revision.",
    )
    checks = [
        {"check": f"A{i}", "passed": True, "detail": detail} for i, detail in enumerate(details, 1)
    ]
    if failed:
        checks[7] = {
            "check": "A8",
            "passed": False,
            "detail": "Own funds evidence is unavailable for the requested scope.",
            "offending": ["own funds"],
        }
    checks.append(
        {
            "check": "critic",
            "passed": not (failed or caveat),
            "detail": "Skipped after a deterministic check failed."
            if failed
            else caveat or "The claim follows from the evidence.",
        }
    )
    report = AuditReport.model_validate(
        {
            "verdict": verdict,
            "checks": checks,
            "caveats": (caveat,) if caveat else (),
            "attempt": 2 if failed else 1,
            "render_sha256": None if failed else render_sha256(draft, items, passages),
        }
    )
    record = build_answer_record(
        thread_id=key,
        question=question,
        user_id=USER,
        audit=report,
        status=status,
        created_at=AT,
        draft=None if failed else draft,
        markdown=draft.markdown if failed else "",
        evidence=items,
        passages=passages,
        runs=RUNS,
        templates={run_id: TEMPLATES[ref.run_type] for run_id, ref in RUNS.items()},
        extra={"aoc_waterfall": AOC.model_dump(mode="json")} if key == "reserve-movement" else {},
    )
    plan = Plan(
        interpretation=interpretation,
        tasks=(
            PlanTask(
                id="t1",
                agent=agent,
                objective="Resolve and compare the reporting measures",
                expected_evidence=tuple(
                    dict.fromkeys(item.measure for item in figures if item.measure)
                ),
            ),
            PlanTask(id="t2", agent="methodology", objective="Retrieve the supporting methodology"),
            PlanTask(
                id="t3",
                agent="data_analyst",
                objective="Check the evidence and reconcile results",
                depends_on=("t1", "t2"),
            ),
        ),
        stop_conditions=("Check comparability and report the limits of the evidence.",),
    )
    return ThreadView.model_validate(
        {
            "summary": ThreadSummary(
                thread_id=key,
                question=question,
                status=status,
                verdict=verdict,
                created_at=AT,
                updated_at=AT,
                user_id=USER,
            ),
            "scope": {"product": PRODUCT, "interpretation": interpretation},
            "plan": plan,
            "evidence": figures,
            "answer": record,
            "audit": report,
            "draft": draft,
            "task_results": [
                {
                    "task_id": task.id,
                    "agent": task.agent,
                    "status": "failed" if failed and task.id == "t3" else "done",
                }
                for task in plan.tasks
            ],
        }
    )


def pending(
    key: str,
    question: str,
    kind: Any,
    title: str,
    payload: dict[str, Any],
    decisions: tuple[str, ...],
    role: Any = "requester",
) -> ThreadView:
    item = PendingInterrupt(
        interrupt_id=f"{key}-review",
        thread_id=key,
        kind=kind,
        title=title,
        payload=payload,
        allowed_decisions=decisions,
        required_role=role,
        created_at=AT,
    )
    return ThreadView(
        summary=ThreadSummary(
            thread_id=key,
            question=question,
            status="awaiting_human",
            created_at=AT,
            updated_at=AT,
            user_id=USER,
        ),
        pending=(item,),
    )


def events(view: ThreadView) -> list[ThreadEvent]:
    entries = [
        ("node_started", "intake", "Question received", "Interpreting the reporting question"),
        ("scope", "scope_resolver", "Scope resolved", "Unit-Linked block · Demo data"),
        ("plan", "planner", "Plan validated", "Ready tasks can run in parallel"),
        ("node_started", "dispatch", "Specialists dispatched", "Data analysis and methodology"),
        ("tool_call", "data_analyst", "Catalogue queried", "actuarial-data · recorded measures"),
        (
            "tool_result",
            "methodology",
            "Methodology retrieved",
            "methodology-docs · recorded passage",
        ),
    ]
    if view.pending:
        entries.append(("interrupt", "approval", view.pending[0].title, "Human decision required"))
    else:
        if view.summary.thread_id == "reserve-movement":
            entries.append(("job", "job_waiter", "Demo AoC job completed", "Sequential run chain"))
        entries.extend(
            (
                ("audit", "audit", "Audit complete", f"Verdict · {view.summary.verdict}"),
                (
                    "answer",
                    "render",
                    "Answer record available",
                    "Evidence and methodology attached",
                ),
            )
        )
    return [
        ThreadEvent.model_validate(
            {
                "seq": i,
                "thread_id": view.summary.thread_id,
                "at": AT.replace(second=i * 2),
                "kind": kind,
                "node": node,
                "message": message,
                "payload": {"detail": detail},
            }
        )
        for i, (kind, node, message, detail) in enumerate(entries, 1)
    ]


def main() -> None:
    movement = comparison(BASE, CLOSE).rows[0].delta
    aoc = thread(
        "reserve-movement",
        Q1,
        "Statutory total reserve on the reserving basis",
        "aoc",
        "Economic assumptions drove the reserve increase",
        f"The Unit-Linked statutory reserve moved from {token(BASE)} to {token(CLOSE)}, "
        f"an increase of {token(movement)}. The economic assumptions step contributed "
        f"{token(AOC.steps[2])}, the largest movement in the sequential bridge. "
        f"{citation(RESERVES)}"
        "\n\nThe bridge uses the reserving basis and measures the change at the reporting step. "
        "The result depends on the recorded order in which inputs were switched.",
        (BASE, CLOSE, movement, *AOC.steps),
        RESERVES,
    )
    qualified = thread(
        "capital-bases",
        Q2,
        "Insurance contract liabilities and stress capital",
        "cross_basis",
        "The reporting measures moved in opposite directions",
        "| Reporting measure | Movement |\n"
        "| --- | ---: |\n"
        f"| IFRS 17 liability | {token(IFRS_CHANGE)} |\n"
        f"| Solvency II stress capital | {token(CAP_CHANGE)} |\n\n"
        "The two measures reflect different reporting perimeters. "
        f"{citation(BASIS)}",
        (IFRS_CHANGE, CAP_CHANGE, IFRS_FIRST, IFRS_LAST, CAP_FIRST, CAP_LAST),
        BASIS,
        caveat=(
            "The evidence supports the observed direction only. An own-funds bridge is unavailable."
        ),
    )
    sensitivity = thread(
        "directional-shocks",
        Q3,
        "Equal-sized directional interest shocks",
        "sensitivity",
        "The downward shock moved the reserve less",
        f"The downward shock changed the reserve by {token(DOWN)}, compared with {token(UP)} "
        f"under the upward shock. The ratio of the absolute changes was {token(RATIO, 'ratio')}. "
        "An isolated floor counterfactual would be needed to attribute that asymmetry. "
        f"{citation(SHOCK)}",
        (DOWN, UP, RATIO, DOWN_LEVEL, CLOSE, UP_LEVEL),
        SHOCK,
    )
    insufficient = thread(
        "missing-own-funds",
        Q5,
        "Solvency II own funds",
        "cross_basis",
        "The own funds bridge is unavailable",
        "The available stress capital extracts cover the risk charge. A Solvency II balance sheet "
        "with assets and technical provisions is needed to explain the own funds movement.",
        (),
        BASIS,
        failed=True,
    )
    compute = pending(
        "compute-review",
        Q4,
        "approve_compute",
        "Approve the reserve AoC run chain",
        {
            "purpose": "Isolate the economic and demographic reserve movements.",
            "spec": {
                "template_id": TEMPLATE,
                "product": PRODUCT,
                "run_type": "Valuation",
                "output_detail": "seriatim",
            },
            "spec_diff": "+ output_detail: seriatim\n+ assumption_set_id: ul-demo-2025-06-30@1",
            "cost_estimate": {
                "compute_class": "standard",
                "projections": 5,
                "policy_months": 120_000,
                "estimated_seconds": 75.0,
                "cold_compile_risk": False,
                "requires_approval_by": "requester",
                "basis": "Invented demo estimate",
            },
            "artefact_digests": {"interest_rates": digest("demo closing curve")},
            "assumption_set": "ul-demo-2025-06-30@1",
            "assumption_approval": "approved",
        },
        ("approve", "edit", "reject"),
    )
    clarify = pending(
        "scope-review",
        "What drove the reserve movement?",
        "clarify_scope",
        "Choose the reserve basis",
        {
            "interpretations": [
                "Statutory total reserve",
                "IFRS 17 insurance contract liabilities",
            ],
            "default": "Statutory total reserve",
        },
        ("choice",),
    )
    override = pending(
        "override-review",
        "Can we rerun with an unapproved lapse assumption?",
        "approve_override",
        "Review the lapse override",
        {
            "assumption_diff": {
                "logical_name": "lapse_rates_ul",
                "sha256_a": digest("demo approved lapse"),
                "sha256_b": digest("demo override"),
                "changed_cells": 3,
            }
        },
        ("approve", "reject"),
        "reviewer",
    )
    release = pending(
        "release-review",
        "Release the qualified cross-basis answer?",
        "release_answer",
        "Release the qualified answer",
        {
            "answer": qualified.answer.markdown if qualified.answer else "",
            "audit": qualified.audit.model_dump(mode="json") if qualified.audit else None,
        },
        ("release", "return_for_rework"),
        "reviewer",
    )
    views = [aoc, compute, qualified, sensitivity, insufficient, clarify, override, release]
    measures = load().measures
    measure_keys = (RESERVE, "ifrs.csm_bridge", "ifrs.bel_current", "capital.total")
    demo_measures = [measures[key] for key in measure_keys]
    descriptions = [
        RunDescription.model_validate(
            {
                "run_id": ref.run_id,
                "kind": "engine_run",
                "run_type": ref.run_type,
                "products": ref.products,
                "valuation_date": ref.valuation_date,
                "status": ref.status,
                "settings": {
                    "template_id": TEMPLATES[ref.run_type],
                    "assumption_set_id": ref.assumption_set_id,
                },
                "tables": [
                    {
                        "name": {
                            IFRS.run_id: "IFRS17_rollforward",
                            IFRS_OPEN.run_id: "IFRS17_measurement",
                        }.get(ref.run_id, "aggregate_output"),
                        "view": ref.run_id + "__aggregate_output",
                        "rows": 1,
                        "sha256": digest(ref.run_id + " invented aggregate"),
                        "columns": [
                            {
                                "name": column,
                                "dtype": "DOUBLE",
                                "tolerance_class": "value",
                                "unit": measure.unit,
                                "sign_convention": measure.sign,
                                "measures": [measure.key],
                            }
                            for measure in demo_measures
                            if ref.run_type in measure.run_types
                            and (measure.kind != "bridge" or ref.run_id == IFRS.run_id)
                            for column in measure.columns()
                        ],
                    }
                ],
            }
        )
        for ref in RUNS.values()
    ]
    info = ServiceInfo.model_validate(
        {
            "version": "0.0.1",
            "engine_version": "0.1.0",
            "engine_build": OPENING.engine_build,
            "model_provider": "offline",
            "models": {},
            "runs": len(RUNS),
            "capabilities": capabilities(),
            "servers": [
                {"name": name, "version": "1.0.0", "tools": tools, "transport": "in_process"}
                for name, tools in (
                    (
                        "actuarial-data",
                        ["list_runs", "get_measure", "compare_runs", "get_rollforward"],
                    ),
                    ("valuation-engine", ["get_job", "estimate_cost", "describe_capabilities"]),
                    ("methodology-docs", ["search_methodology", "get_passage", "explain_formula"]),
                )
            ],
            "user": {"user_id": USER, "role": "requester"},
        }
    )
    jobs = [
        JobView(
            job_id="demo-aoc-job",
            task_id="t3",
            state="completed",
            stage="ingesting",
            run_ids=(CLOSING.run_id,),
            elapsed_seconds=67.2,
            estimate_seconds=75,
        ),
        JobView(
            job_id="demo-ifrs-job",
            task_id=None,
            state="completed",
            stage="ingesting",
            run_ids=(IFRS.run_id,),
            elapsed_seconds=38.6,
            estimate_seconds=42,
        ),
    ]
    fixtures: dict[str, Any] = {
        "threads": {
            "suggestions": [Q1, Q2, Q3],
            "threads": views,
            "events": {view.summary.thread_id: events(view) for view in views},
        },
        "catalogue": {
            "info": info,
            "runs": list(RUNS.values()),
            "descriptions": descriptions,
            "measures": demo_measures,
            "measure_values": [
                BASE,
                CLOSE,
                IFRS_FIRST,
                IFRS_LAST,
                CAP_FIRST,
                CAP_LAST,
                DOWN_LEVEL,
                UP_LEVEL,
            ],
            "waterfalls": [CSM],
            "comparisons": [comparison(a, b) for a in (BASE, CLOSE) for b in (BASE, CLOSE)],
            "jobs": jobs,
        },
        "passages": [RESERVES, BASIS, SHOCK],
    }
    for name, fixture in fixtures.items():
        data = TypeAdapter(Any).dump_python(fixture, mode="json")
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        filename = ROOT / f"{name}.json"
        if "--check" in sys.argv:
            if filename.read_text(encoding="utf-8") != text:
                raise SystemExit(f"Fixture drift: {filename.name}")
        else:
            ROOT.mkdir(parents=True, exist_ok=True)
            filename.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
