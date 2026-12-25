"""Run the tests behind the M2 and M3 test criteria and record their outcomes (plan section 11).

    uv run python scripts/record_test_evidence.py            # run, then write the record
    uv run python scripts/record_test_evidence.py --dry-run  # run, print, write nothing

The criteria and their tests:

- derived-curve equivalence: the native TERM interest case is bitwise the derived curve, and a
  UNIT_LINKED ladder runs on derived curves (engine);
- cancellation and hard timeout: a cancelled and a timed-out engine run (engine), and the queue's
  timeout and cancel rules;
- trace redaction: every test of the redacting exporter and of the redaction rules.

Engine-marked tests run in one pytest process under the machine's engine lock
(`AVK_AGENTS_ENGINE_LOCK`; the tests take no lock of their own), the others in a second one.
The record (`evals/reports/test_evidence.json`) holds each node id and its outcome, the commit,
the date and the files each criterion depends on (its tests and the agent-layer code they
exercise). It refuses to record while any of those files differs from HEAD, so the commit names
exactly what was tested. `scripts/evidence_report.py` shows a criterion as passed only while
that commit is an ancestor of HEAD and the files are unchanged since.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from avk_agents.config import Settings
from avk_agents.jobs.lock import engine_lock

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "evals" / "reports" / "test_evidence.json"
ENGINE_TESTS = "tests/valuation_engine/test_engine.py"


@dataclass(frozen=True)
class Criterion:
    key: str
    label: str
    tests: tuple[str, ...]  # node ids, or whole test files
    engine: bool  # the tests run the engine (marked `engine`)
    files: tuple[str, ...]  # paths under agentic/ the evidence depends on


CRITERIA = (
    Criterion(
        "derived_curve",
        "Derived-curve equivalence",
        (
            f"{ENGINE_TESTS}::test_native_interest_ladder_matches_the_derived_curve",
            f"{ENGINE_TESTS}::test_derived_curve_ladder_on_unit_linked",
        ),
        True,
        (
            ENGINE_TESTS,
            "tests/valuation_engine/conftest.py",
            "src/avk_agents/transforms/derive_shocked_curve.py",
            "src/avk_agents/analytics/parity_bridge.py",
            "src/avk_agents/jobs",
            "src/avk_agents/mcp_servers/valuation_engine",
            "src/avk_agents/catalog/templates.py",
            "src/avk_agents/catalog/artefacts.py",
        ),
    ),
    Criterion(
        "cancellation_timeout",
        "Cancellation and timeout",
        (
            f"{ENGINE_TESTS}::test_cancel_stops_the_run_and_quarantines_it",
            f"{ENGINE_TESTS}::test_hard_timeout_cancels_the_run",
        ),
        True,
        (
            ENGINE_TESTS,
            "tests/valuation_engine/conftest.py",
            "src/avk_agents/jobs",
            "src/avk_agents/mcp_servers/valuation_engine",
        ),
    ),
    Criterion(
        "cancellation_timeout",
        "Cancellation and timeout",
        (
            "tests/valuation_engine/test_jobs.py::test_timeouts",
            "tests/storage/test_queue_contract.py::test_cancel_before_and_after_claim[sqlite]",
        ),
        False,
        (
            "tests/valuation_engine/test_jobs.py",
            "tests/storage/test_queue_contract.py",
            "src/avk_agents/jobs",
        ),
    ),
    Criterion(
        "trace_redaction",
        "Trace redaction",
        ("tests/observability/test_tracing.py", "tests/governance/test_redaction.py"),
        False,
        (
            "tests/observability/test_tracing.py",
            "tests/governance/test_redaction.py",
            "src/avk_agents/observability",
            "src/avk_agents/governance/redaction.py",
        ),
    ),
)


def git(*args: str) -> str:
    found = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
    return found.stdout.strip()


def node_id(case: ElementTree.Element) -> str:
    """The pytest node id of a junit (xunit1) test case."""
    file = case.attrib["file"].replace("\\", "/")
    module = file.removesuffix(".py").replace("/", ".")
    classname = case.attrib.get("classname", module)
    inner = classname[len(module) + 1 :].replace(".", "::") if classname != module else ""
    return f"{file}::{inner + '::' if inner else ''}{case.attrib['name']}"


def outcome(case: ElementTree.Element) -> str:
    for tag, name in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
        if case.find(tag) is not None:
            return name
    return "passed"


def run_pytest(nodes: list[str], *, engine: bool) -> dict[str, str]:
    """Run the nodes in one pytest process; node id -> outcome."""
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "junit.xml"
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-o",
            "junit_family=xunit1",
            f"--junitxml={report}",
            *(["-m", "engine"] if engine else []),
            *nodes,
        ]
        environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        if engine:
            with engine_lock(Settings.from_env().engine_lock):
                subprocess.run(command, cwd=ROOT, env=environment, check=False)
        else:
            subprocess.run(command, cwd=ROOT, env=environment, check=False)
        if not report.is_file():
            raise SystemExit("pytest wrote no report")
        cases = ElementTree.parse(report).getroot().iter("testcase")
        return {node_id(case): outcome(case) for case in cases}


def selected(results: dict[str, str], test: str) -> dict[str, str]:
    if "::" in test:
        return {test: results.get(test, "not run")}
    return {node: state for node, state in results.items() if node.startswith(f"{test}::")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=RECORD)
    parser.add_argument("--dry-run", action="store_true", help="print the record only")
    args = parser.parse_args(argv)
    files = sorted({path for criterion in CRITERIA for path in criterion.files})
    dirty = git("status", "--porcelain", "--", *files)
    if dirty and not args.dry_run:
        raise SystemExit(f"commit these files before recording their evidence:\n{dirty}")
    commit = git("rev-parse", "HEAD")
    results: dict[str, str] = {}
    for engine in (True, False):
        nodes = [t for c in CRITERIA if c.engine == engine for t in c.tests]
        results |= run_pytest(list(dict.fromkeys(nodes)), engine=engine)
    record: dict[str, Any] = {
        "schema": 1,
        "commit": commit,
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "criteria": {},
    }
    for criterion in CRITERIA:
        entry = record["criteria"].setdefault(
            criterion.key, {"label": criterion.label, "selected": [], "files": [], "tests": []}
        )
        entry["files"] = sorted({*entry["files"], *criterion.files})
        entry["selected"] += criterion.tests
        for test in criterion.tests:
            found = selected(results, test)
            if not found:
                found = {test: "not run"}
            entry["tests"] += [{"node": node, "outcome": state} for node, state in found.items()]
    text = json.dumps(record, indent=2) + "\n"
    print(text)
    failed = [
        t["node"]
        for entry in record["criteria"].values()
        for t in entry["tests"]
        if t["outcome"] != "passed"
    ]
    if not args.dry_run:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8", newline="\n")
        print(f"record: {args.out}")
    for node in failed:
        print(f"not passed: {node}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
