"""Check the generated milestone evidence with hand-scored inputs (plan sections 11 and 14)."""

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "evidence_report.py"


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
    payload = {
        "commit": "demo-revision",
        "generated_at": "2026-12-01T12:00:00+00:00",
        "target": "all",
        "planted_books": False,
        "metrics": metrics,
        "examples": [],
    }
    report.write_text(json.dumps(payload), encoding="utf-8")
    command = [sys.executable, str(SCRIPT), "--report", str(report), "--out", str(out)]

    subprocess.run(command, check=True)
    generated = out.read_text(encoding="utf-8")
    assert "`demo-revision`" in generated and "2026-12-01T12:00:00+00:00" in generated
    assert "| Numeric fidelity | 100% | 100% (2/2) | Pass |" in generated
    assert "| Traceability | 100% | 50% (1/2) | Fail |" in generated
    assert "| Median read-only time | < 60 s | 60.0 s (3 workspace answers) | Fail |" in generated
    assert "| Citation validity | 100% | No observations | Fail (unverified) |" in generated
    assert (
        "| Actuarial reviewer sign-off | 30 answers | No sign-offs in report | Fail (unverified) |"
        in generated
    )

    subprocess.run([*command, "--check"], check=True)
    # A changed report must fail the check and leave the generated file alone.
    metrics["numeric_fidelity"]["passed"] = 1
    report.write_text(json.dumps(payload), encoding="utf-8")
    stale = subprocess.run([*command, "--check"], check=False, capture_output=True, text=True)
    assert stale.returncode == 1 and "stale" in stale.stderr
    assert out.read_text(encoding="utf-8") == generated
