"""The test-evidence recorder (plan section 11): junit test cases become pytest node ids with
their outcomes, and a whole test file selects every test recorded in it."""

import importlib.util
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "record_test_evidence.py"

JUNIT = """<testsuites><testsuite>
<testcase classname="tests.valuation_engine.test_jobs" name="test_timeouts"
  file="tests\\valuation_engine\\test_jobs.py" line="10"/>
<testcase classname="tests.observability.test_tracing.TestExport" name="test_drop[input]"
  file="tests/observability/test_tracing.py" line="20"><skipped/></testcase>
<testcase classname="tests.observability.test_tracing" name="test_scrub"
  file="tests/observability/test_tracing.py" line="30"><failure message="x"/></testcase>
</testsuite></testsuites>"""


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("record_test_evidence", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def test_junit_cases_become_node_ids_with_outcomes() -> None:
    module = _module()
    cases = list(ElementTree.fromstring(JUNIT).iter("testcase"))
    found = {module.node_id(case): module.outcome(case) for case in cases}
    assert found == {
        "tests/valuation_engine/test_jobs.py::test_timeouts": "passed",
        "tests/observability/test_tracing.py::TestExport::test_drop[input]": "skipped",
        "tests/observability/test_tracing.py::test_scrub": "failed",
    }
    # A node id selects itself (or records that it did not run); a file selects its tests.
    tracing = module.selected(found, "tests/observability/test_tracing.py")
    assert sorted(tracing.values()) == ["failed", "skipped"]
    missing = module.selected(found, "tests/valuation_engine/test_jobs.py::test_cancel")
    assert missing == {"tests/valuation_engine/test_jobs.py::test_cancel": "not run"}


def test_every_named_test_belongs_to_a_criterion_with_its_files() -> None:
    module = _module()
    root = SCRIPT.parents[1]
    keys = {criterion.key for criterion in module.CRITERIA}
    assert keys == {"derived_curve", "cancellation_timeout", "trace_redaction"}
    for criterion in module.CRITERIA:
        for test in criterion.tests:
            file, _, name = test.partition("::")
            assert f"def {name.partition('[')[0]}(" in (root / file).read_text("utf-8") or not name
        assert all((root / path).exists() for path in criterion.files)
