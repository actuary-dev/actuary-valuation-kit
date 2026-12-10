"""Hand-calculated movement checks, plus two invented engine books (plan section 9.1)."""

import json
from pathlib import Path

import avk.api
import polars as pl
import pytest

from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.ingest import ingest_run
from avk_agents.config import Settings
from avk_agents.mcp_servers.actuarial_data.movement import AMOUNT, DIMENSION, POLICY, attribute
from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
from avk_agents.schemas.tools import AttributionResult, Principal
from tests.conftest import REPOSITORY


def _frame(ids: list[str], groups: list[str], amounts: list[float]) -> pl.DataFrame:
    return pl.DataFrame({POLICY: ids, DIMENSION: groups, AMOUNT: amounts})


def test_new_exit_and_stayers_reconcile_and_rank() -> None:
    a = _frame(["a", "b", "c"], ["A", "A", "old"], [3.0, 7.0, 10.0])
    b = _frame(["a", "b", "d"], ["A", "A", "new"], [4.0, 8.0, 11.0])
    result = attribute(a, b, 20.0, 23.0, top_n=10, min_cell=2)
    assert result.reconciles
    # Stayers gain 1 + 1. The two small exit/new cells merge as -10 + 11.
    assert [(c.key, c.status, c.movement) for c in result.cells] == [
        ("A", "stayer", 2.0),
        ("other", "all", 1.0),
    ]
    assert result.unexplained == 0.0
    top = attribute(a, b, 20.0, 23.0, top_n=1, min_cell=2)
    assert top.unexplained == 1.0


def test_failed_reconciliation_has_no_ranked_cells() -> None:
    before = _frame(["a"], ["A"], [10.0])
    after = _frame(["a"], ["A"], [12.0])
    # Stored aggregate moved by 13 - 10, but seriatim sums to 12 rather than 13.
    result = attribute(before, after, 10.0, 13.0, top_n=10, min_cell=1)
    assert not result.reconciles and result.cells == () and result.unexplained == 3.0


@pytest.mark.engine
def test_ul_movement_reconciles_two_invented_books_at_seriatim_step(tmp_path: Path) -> None:
    """Orchestrator runs under the machine-wide engine lock."""
    principal = Principal(user_id="test", products=("UNIT_LINKED",))
    settings = Settings(tmp_path / "home", REPOSITORY, principal, "offline")
    service = ActuarialDataService(settings, principal)
    build = EngineBuild(
        version=avk.api.version(), wheel="test-fixture.whl", wheel_sha256="a" * 64, commit=None
    )
    run_ids = []
    for name, count in (("opening", 24), ("closing", 42)):
        config = avk.api.generate_demo(tmp_path / name, "UNIT_LINKED", count, seed=209)
        payload = json.loads(config.read_text(encoding="utf-8"))
        payload["Output_seriatim_cf_flag"] = 1
        config.write_text(json.dumps(payload), encoding="utf-8")
        output = tmp_path / f"{name}-output"
        avk.api.run(config, output=output)
        ref = ingest_run(service.store, output, build, purpose=name, catalog=service.catalog)
        run_ids.append(ref.run_id)
    a, b = run_ids
    result = service.attribute_movement(a, b, "ul.total_reserve", "portfolio")
    assert isinstance(result, AttributionResult), result
    assert result.seriatim_reconciles and result.total.step == 0
    assert result.contributions
    assert all(c.policies >= 10 for c in result.contributions)
    # All cells fit in the preview. Their signed movement should exhaust the aggregate delta.
    assert result.unexplained.value == pytest.approx(0.0, abs=1e-5)
