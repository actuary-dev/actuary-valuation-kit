"""WP2 boundary and evidence contracts (plan sections 5 and 6.2)."""

from pathlib import Path

import polars as pl
import pytest

from avk_agents.catalog.evidence_cache import EvidenceCache
from avk_agents.config import Settings
from avk_agents.mcp_servers.actuarial_data.analytic_runner import dispatch
from avk_agents.mcp_servers.actuarial_data.evidence import make_evidence
from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
from avk_agents.schemas.data import IdentityResult, Waterfall
from avk_agents.schemas.provenance import canonical_json, sha256_hex
from avk_agents.schemas.tools import (
    AnalyticResult,
    ComparisonResult,
    Principal,
    QueryResult,
    ToolError,
)
from avk_agents.semantic.registry import load
from tests.conftest import REPOSITORY, SavedStore


def test_effective_duration_evidence_has_a_duration_unit(tmp_path: Path) -> None:
    """Plan §9.3: (99 - 101) / (2 * 0.01 * 100) is a signed duration of -1."""
    inputs = [make_evidence("get_measure", "Invented reserve", value=v) for v in (99, 100, 101)]
    (duration,) = dispatch(
        "sensitivity.effective_duration", inputs, {"h": 0.01}, EvidenceCache(tmp_path)
    )
    assert duration.value == -1.0
    assert duration.unit == "duration"


def test_evidence_replays_through_another_service(tmp_path: Path, saved_store: SavedStore) -> None:
    who = Principal(user_id="viewer", products=("UNIT_LINKED",))
    settings = Settings(tmp_path, REPOSITORY, who, "offline")
    service = ActuarialDataService(settings, who, catalog=saved_store.catalog)
    run = saved_store.run_id("UNIT_LINKED", "valuation")
    result = service.get_measure(run, "ul.total_reserve")
    assert isinstance(result, list)
    (source,) = result
    restarted = ActuarialDataService(settings, who, catalog=saved_store.catalog)
    output = restarted.run_analytic("attribution.delta", [source.evidence_id] * 2)
    assert isinstance(output, AnalyticResult)
    (change,) = output.evidence
    assert change.value == 0.0  # The same amount less itself.
    assert change.provenance.parents == (source.evidence_id,) * 2
    assert change.provenance.arguments_sha256 == sha256_hex(
        canonical_json(change.provenance.arguments)
    )
    assert restarted.get_evidence(change.evidence_id) == change
    restricted = ActuarialDataService(
        settings, Principal(user_id="other", products=("TERM",)), catalog=saved_store.catalog
    )
    error = restricted.get_evidence(change.evidence_id)
    assert isinstance(error, ToolError) and error.code == "not_entitled"


def test_query_persists_full_result(tmp_path: Path, saved_store: SavedStore) -> None:
    settings = Settings(tmp_path, REPOSITORY, Principal(user_id="viewer"), "offline")
    service = ActuarialDataService(settings, settings.principal, catalog=saved_store.catalog)
    run = saved_store.run_id("UNIT_LINKED", "rollforward")
    view = saved_store.catalog.view(run, "IFRS17_rollforward")
    # One output per product and portfolio, with the preview capped at one.
    sql = f'SELECT Product, portfolio, count(*) AS groups FROM "{view}" GROUP BY 1, 2'
    result = service.query_sql(sql, [run], "Count groups by portfolio", max_rows=1)
    assert isinstance(result, QueryResult)
    assert len(result.rows) == 1
    assert result.truncated == (result.row_count > 1)
    assert service.get_evidence(result.evidence.evidence_id) == result.evidence
    assert (tmp_path / "evidence-cache.duckdb").is_file()
    assert len(list(tmp_path.rglob("*.parquet"))) == 1
    stored = service.cache.read_table(result.evidence)
    assert stored.height == result.row_count > 1
    assert stored["groups"].sum() == 240  # The saved roll-forward has 240 group rows.
    again = service.query_sql(sql, [run], "Count groups by portfolio", max_rows=2)
    assert isinstance(again, QueryResult) and again.evidence == result.evidence
    parity = service.run_analytic("parity_bridge.reproduces", [result.evidence.evidence_id] * 2)
    assert isinstance(parity, AnalyticResult) and parity.parity == "bitwise"


def test_saved_rollforward_comparison_identity_and_scope(
    tmp_path: Path, saved_store: SavedStore
) -> None:
    principal = Principal(user_id="ulf", products=("UNIT_LINKED",))
    settings = Settings(tmp_path, REPOSITORY, principal, "offline")
    service = ActuarialDataService(settings, principal, catalog=saved_store.catalog)
    valuation = saved_store.run_id("UNIT_LINKED", "valuation")
    identity = service.check_identity(valuation, "ul.total_reserve")
    assert isinstance(identity, IdentityResult) and identity.holds
    assert service.get_evidence(identity.components[0].evidence_id) == identity.components[0]
    comparison = service.compare_runs(valuation, valuation, ["ul.total_reserve"])
    assert isinstance(comparison, ComparisonResult) and not comparison.comparable
    (row,) = comparison.rows
    assert row.parity.verdict == "identical" and row.delta.value == 0.0
    assert row.delta.provenance.parents == (row.a.evidence_id, row.b.evidence_id)
    rollforward = saved_store.run_id("UNIT_LINKED", "rollforward")
    waterfall = service.get_rollforward(rollforward, "csm", ["Product", "portfolio"])
    assert isinstance(waterfall, Waterfall) and waterfall.closes
    # The saved opening plus new business, interest, experience, and release is closing.
    assert waterfall.steps[-1].value == pytest.approx(1_401_088_519.81, abs=0.01)

    measurement = saved_store.run_id("UNIT_LINKED", "measurement")
    bel = service.get_measure(measurement, "ifrs.bel_current", group_by=["Product", "portfolio"])
    assert isinstance(bel, list) and bel
    assert all(item.filters["Product"] == "UNIT_LINKED" for item in bel)

    other = saved_store.run_id("TERM", "valuation")
    denied = service.describe_run(other)
    assert isinstance(denied, ToolError) and denied.code == "not_entitled"
    denied_query = service.query_sql("SELECT 1", [valuation, other], "Check entitlements")
    assert isinstance(denied_query, ToolError) and denied_query.code == "not_entitled"


def test_saved_bridge_is_readable_via_the_tool(tmp_path: Path, saved_store: SavedStore) -> None:
    settings = Settings(tmp_path, REPOSITORY, Principal(user_id="viewer"), "offline")
    service = ActuarialDataService(settings, settings.principal, catalog=saved_store.catalog)
    ifrs = service.get_rollforward(saved_store.run_id("UNIT_LINKED", "rollforward"), "csm")
    sii = service.get_measure(saved_store.run_id("UNIT_LINKED", "capital"), "capital.total")
    assert isinstance(ifrs, Waterfall) and isinstance(sii, list)
    evidence = [i.evidence_id for i in (*ifrs.steps, *sii, *sii)]
    labels = [i.measure for i in ifrs.steps] + ["opening", "closing"]
    result = service.run_analytic("crossbasis.bridge", evidence, {"labels": labels})
    assert isinstance(result, AnalyticResult), result
    (table,) = result.tables
    (table_item,) = [item for item in result.evidence if item.shape == "table"]
    assert table.evidence_id == table_item.evidence_id
    assert "Unexplained" in {row[0] for row in table.rows}
    bridge = service.cache.read_table(table_item)
    assert bridge.filter(pl.col("line") == "Unexplained")["sii"][0] == 0.0
    residual = next(
        item
        for item in result.evidence
        if item.filters.get("step") == "Unexplained" and item.filters.get("basis") == "sii"
    )
    assert residual.value == 0.0


def test_saved_capital_identity_and_diversification(
    tmp_path: Path, saved_store: SavedStore
) -> None:
    """Plan 6.2 and 9.2 (WP17), the saved UNIT_LINKED capital row at step 1.

    total_capital 700,351,292.85 = combined 700,351,292.85 + operational risk 0, exactly.
    Modules: mortality 7,662,150.65 + lapse 514,667,757.62 + expense 33,967,798.21 +
    catastrophe 13,695,564.79 + equity 316,027,111.16 + interest 20,665,433.63 =
    906,685,816.05, so diversification is 700,351,292.85 - 906,685,816.05 = -206,334,523.20.
    PARTICIPATING at step 0: its five modules add to its undiversified 1,728,006,329.18.
    """
    settings = Settings(tmp_path, REPOSITORY, Principal(user_id="viewer"), "offline")
    service = ActuarialDataService(settings, settings.principal, catalog=saved_store.catalog)
    capital = saved_store.run_id("UNIT_LINKED", "capital")
    identity = service.check_identity(capital, "capital.total")
    assert isinstance(identity, IdentityResult) and identity.holds
    assert [c.measure for c in identity.components] == [
        "capital.combined",
        "capital.operational_risk",
    ]
    found = service.get_measure(capital, "capital.diversification_ul")
    assert isinstance(found, list), found
    (derived,) = found
    assert derived.measure == "capital.diversification_ul"
    assert derived.sign_convention == "diversification_effect"
    assert derived.value == pytest.approx(-206_334_523.20, abs=0.01)
    inputs = []
    for key in load().measure("capital.diversification_ul").inputs:
        items = service.get_measure(capital, key)
        assert isinstance(items, list), items
        inputs.append(items[0])
    result = service.run_analytic("crossbasis.diversification", [i.evidence_id for i in inputs])
    assert isinstance(result, AnalyticResult), result
    (item,) = result.evidence
    assert item.measure == "capital.diversification_ul" and item.value == derived.value
    par = saved_store.run_id("PARTICIPATING", "capital")
    undiversified = service.check_identity(par, "capital.undiversified")
    assert isinstance(undiversified, IdentityResult) and undiversified.holds
    assert undiversified.total.value == pytest.approx(1_728_006_329.18, abs=0.01)
