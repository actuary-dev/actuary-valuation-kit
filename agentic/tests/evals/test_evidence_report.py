"""Check the generated milestone evidence with hand-scored inputs (plan sections 11 and 14)."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "evidence_report.py"
COMMIT = "a" * 40


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("evidence_report", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _report(metrics: dict[str, Any], **fields: Any) -> str:
    payload = {
        "commit": "demo-revision",
        "generated_at": "2026-12-01T12:00:00+00:00",
        "target": "all",
        "planted_books": False,
        "metrics": metrics,
        "examples": [],
        **fields,
    }
    return json.dumps(payload)


def test_generate_and_check_evidence(tmp_path: Path) -> None:
    """Two exact figures pass, one missing trace fails, and 60 s is outside a strict limit."""
    report = tmp_path / "latest.json"
    out = tmp_path / "evidence.md"
    metrics: dict[str, dict[str, object]] = {
        "numeric_fidelity": {"passed": 2, "total": 2, "threshold": 1.0, "met": True},
        "traceability": {"passed": 1, "total": 2, "threshold": 0.5, "met": True},
        "citation_validity": {"passed": 0, "total": 0, "threshold": 1.0, "met": None},
        "median_read_only_seconds": {"median": 60.0, "count": 3, "target": "workspace"},
    }
    report.write_text(_report(metrics), encoding="utf-8")
    absent = tmp_path / "no-test-evidence.json"
    command = [sys.executable, str(SCRIPT), "--report", str(report), "--out", str(out)]
    command += ["--evidence", str(absent)]

    subprocess.run(command, check=True)
    generated = out.read_text(encoding="utf-8")
    assert "`demo-revision`" in generated and "2026-12-01T12:00:00+00:00" in generated
    assert "| Numeric fidelity | 100% | 100% (2/2) | Pass |" in generated
    assert "| Traceability | 100% | 50% (1/2) | Fail |" in generated
    assert "| Median read-only time | < 60 s | 60.0 s (3 workspace answers) | Fail |" in generated
    assert "| Citation validity | 100% | No observations | Fail (unverified) |" in generated
    assert (
        "| Actuarial reviewer sign-off | 30 answers | No sign-offs in reviews.json "
        "(0 review records) | Fail (unverified, needs a person) |" in generated
    )
    assert (
        "| Derived-curve equivalence | Equivalence test passes | No recorded test result "
        "| Fail (unverified) |" in generated
    )
    assert "- No recorded test evidence" in generated

    subprocess.run([*command, "--check"], check=True)
    # A changed report must fail the check and leave the generated file alone.
    metrics["numeric_fidelity"]["passed"] = 1
    report.write_text(_report(metrics), encoding="utf-8")
    stale = subprocess.run([*command, "--check"], check=False, capture_output=True, text=True)
    assert stale.returncode == 1 and "stale" in stale.stderr
    assert out.read_text(encoding="utf-8") == generated


def _evidence(*outcomes: str) -> dict[str, Any]:
    ids = ("test_engine.py::test_a", "test_engine.py::test_b")
    tests = [
        {"node": f"tests/x/{node}", "outcome": state}
        for node, state in zip(ids, outcomes, strict=True)
    ]
    redaction = [{"node": f"tests/r/test_redaction.py::t{n}", "outcome": "passed"} for n in "123"]
    return {
        "commit": COMMIT,
        "recorded_at": "2026-12-12T10:00:00+00:00",
        "criteria": {
            "derived_curve": {
                "selected": [f"tests/x/{node}" for node in ids],
                "files": ["tests/x/test_engine.py", "src/avk_agents/jobs"],
                "tests": tests,
            },
            "trace_redaction": {
                "selected": ["tests/r/test_redaction.py"],
                "files": ["tests/r/test_redaction.py"],
                "tests": redaction,
            },
        },
    }


def test_recorded_tests_pass_only_while_fresh() -> None:
    """Pass needs every recorded test passed, the commit an ancestor of HEAD and the tested
    files unchanged since; a moved history or a changed file makes the same record stale."""
    module = _module()
    calls: list[tuple[str, ...]] = []

    def git(*args: str, ancestor: bool = True, unchanged: bool = True) -> bool:
        calls.append(args)
        return ancestor if args[0] == "merge-base" else unchanged

    record = _evidence("passed", "passed")
    row = module.evidence_row(record, "derived_curve", "Derived curve", "Passes", git)
    assert row == (
        "Derived curve",
        "Passes",
        "2 passed at `aaaaaaaaaaaa` on 2026-12-12: `test_engine.py::test_a`, "
        "`test_engine.py::test_b`",
        "Pass",
    )
    assert calls == [
        ("merge-base", "--is-ancestor", COMMIT, "HEAD"),
        ("diff", "--quiet", COMMIT, "HEAD", "--", "tests/x/test_engine.py", "src/avk_agents/jobs"),
    ]
    whole = module.evidence_row(record, "trace_redaction", "Redaction", "Passes", git)
    assert whole[2].endswith(": `test_redaction.py` (3 tests)") and whole[3] == "Pass"

    def moved(*args: str) -> bool:
        return git(*args, ancestor=False)

    def edited(*args: str) -> bool:
        return git(*args, unchanged=False)

    assert module.evidence_row(record, "derived_curve", "D", "P", moved)[3] == "Fail (stale)"
    assert module.evidence_row(record, "derived_curve", "D", "P", edited)[3] == "Fail (stale)"
    failed = module.evidence_row(_evidence("passed", "failed"), "derived_curve", "D", "P", git)
    note = "Not passed at `aaaaaaaaaaaa` on 2026-12-12: `test_engine.py::test_b`"
    assert failed[2:] == (note, "Fail")
    missing = module.evidence_row(record, "cancellation_timeout", "C", "P", git)
    assert missing[2:] == ("No recorded test result", "Fail (unverified)")
    assert module.evidence_row(None, "derived_curve", "D", "P", git)[3] == "Fail (unverified)"


def test_class_budgets_cold_compiles_and_trace_privacy_rows() -> None:
    module = _module()
    classes = {
        "read_only": {"count": 4, "target": "workspace", "median_seconds": 12.25,
                      "budget_seconds": 60.0, "median_model_tokens": None,
                      "budget_model_tokens": 30000, "met": True},
        "on_demand_compute": {"count": 2, "target": "workspace", "median_seconds": 700.0,
                              "budget_seconds": 600.0, "median_model_tokens": None,
                              "budget_model_tokens": None, "met": False},
        "cross_basis": {"count": 0, "target": None, "median_seconds": None,
                        "budget_seconds": 120.0, "met": None},
    }  # fmt: skip
    cold: dict[str, Any] = {
        "observed": 9, "observed_in_business_hours": 5, "misses": 2, "unknown": 0,
        "in_business_hours": 0, "business_hours": [9, 18], "met": True,
    }  # fmt: skip
    metrics = {
        "cost_latency_by_class": {"classes": classes, "met": False},
        "trace_privacy": {"passed": 3368, "total": 3368, "threshold": 1.0, "met": True},
        "cold_compiles": cold,
    }
    text = module.render(_report(metrics, asymmetry_books=True), None, lambda *a: True)
    assert (
        "| Cost and latency: read-only | Median ≤ 60 s; ≤ 30,000 model tokens where recorded "
        "| 12.2 s median (4 workspace answers); tokens not recorded (offline models) | Pass |"
    ) in text
    assert (
        "| Cost and latency: on-demand compute | Median ≤ 600 s | 700.0 s median "
        "(2 workspace answers); tokens not recorded (offline models) | Fail |"
    ) in text
    assert (
        "| Cost and latency: cross-basis | Median ≤ 120 s | No answers in this class "
        "| Fail (unverified) |"
    ) in text
    assert (
        "| Cost and latency: clarification or refusal | No budget "
        "| No per-class result in report | Fail (unverified) |"
    ) in text
    assert "| Privacy in exported traces | 100% | 100% (3368/3368) | Pass |" in text
    assert (
        "| Cold compilation in business hours | 0 cold compiles, 09:00–18:00 local, Monday to "
        "Friday | 0 cold compiles among 5 runs started in business hours (9 runs logged, 2 cache "
        "misses) | Pass |"
    ) in text
    assert "asymmetry books enabled" in text
    weekend: dict[str, Any] = {**cold, "observed_in_business_hours": 0, "met": None}
    row = module.cold_compile_row({"cold_compiles": weekend})
    note = "No run of 9 started in business hours (2 cache misses)"
    assert row[2:] == (note, "Fail (unverified)")
