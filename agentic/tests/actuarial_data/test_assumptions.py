"""Invented assumption versions, axis changes and approval state (plan section 6.2)."""

import json
from datetime import date
from pathlib import Path

import avk.api

from avk_agents.catalog.assumption_registry import AssumptionRegistry
from avk_agents.config import Settings
from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
from avk_agents.schemas.tools import AssumptionDiff, AssumptionTable, Principal, ToolError
from tests.conftest import REPOSITORY


def test_snapshots_and_diff_are_independent_of_mutable_source(tmp_path: Path) -> None:
    run_file = avk.api.generate_demo(tmp_path / "book", "TERM", 2, seed=209)
    settings = Settings(tmp_path / "home", REPOSITORY, Principal(user_id="test"), "offline")
    registry = AssumptionRegistry(settings.approval_register)
    payload = json.loads(run_file.read_text(encoding="utf-8"))
    curve = run_file.parent / "test_curve.csv"
    payload["Inputs"]["Replace"]["test_curve"] = {"Path": curve.name}
    run_file.write_text(json.dumps(payload), encoding="utf-8")

    curve.write_text("year,rate\n1,0.01\n2,0.02\n", encoding="utf-8")
    first = registry.register_from_run_file(run_file, "invented-term")
    # Diff aligns by year even after the rows are reordered.
    curve.write_text("year,rate\n2,0.04\n1,0.02\n", encoding="utf-8")
    second = registry.register_from_run_file(run_file, "invented-term")
    assert (first.assumption_set_id, second.assumption_set_id) == (
        "invented-term@1",
        "invented-term@2",
    )
    decision = registry.approve_assumption_set(
        run_file,
        "invented-term",
        by="reviewer",
        products=["TERM"],
        bases=["be"],
        effective_from=date(2025, 12, 31),
    )
    assert registry.approval_history() == [decision]
    service = ActuarialDataService(settings, settings.principal, assumptions=registry)
    refs = service.list_assumption_sets()
    assert isinstance(refs, list) and refs[-1].approval == "approved"
    diff = service.diff_assumptions(
        first.assumption_set_id, second.assumption_set_id, ["test_curve"]
    )
    assert isinstance(diff, AssumptionDiff)
    (table,) = diff.tables
    assert table.changed_cells == 2
    # 1 and 2 percentage points have a mean of 1.5 points and maximum of 2.
    assert table.summary["mean_change"] == 0.015
    assert table.summary["max_abs_change"] == 0.02
    old = service.get_assumption_table(first.assumption_set_id, "test_curve", {"year": 1})
    assert isinstance(old, AssumptionTable) and old.rows == ((1, 0.01),)
    denied = ActuarialDataService(settings, Principal(user_id="other", products=("UNIT_LINKED",)))
    error = denied.get_assumption_table(first.assumption_set_id, "test_curve")
    assert isinstance(error, ToolError) and error.code == "not_entitled"
