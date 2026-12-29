"""Plan 5, 6.2 and 9. Compare data-tool evidence with the saved demo's headline rows."""

import json
from pathlib import Path

import polars as pl
import pytest
from avk.api import version, with_column_names

from avk_agents.analytics.tolerance import scale_of, within
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.ingest import ingest_run
from avk_agents.catalog.run_store import file_sha256
from avk_agents.config import Settings
from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
from avk_agents.schemas.tools import Principal
from avk_agents.semantic.classes import column_class
from avk_agents.semantic.registry import capabilities
from tests.conftest import REPOSITORY, SAVED, WITHOUT_SAVED_TABLES, SavedStore

PROTECTION = ("protection.net_reserve_pp", "CASHFLOWS_NET_RESERVE_PP_RESERVING", 1)
HEADLINES = {
    "TERM": PROTECTION,
    "CREDIT_LIFE": PROTECTION,
    "ACCIDENTAL_DEATH_RIDER": PROTECTION,
    "CRITICAL_ILLNESS_RIDER": PROTECTION,
    "DISABILITY_RIDER": PROTECTION,
    "UNIT_LINKED": ("ul.total_reserve", "CASHFLOWS_TOTAL_RESERVE_RESERVING", 1),
    "PARTICIPATING": ("participating.reserve", "CASHFLOWS_RES_HELD_IF_RESERVING", 1),
    "UNIVERSAL_LIFE": ("universal_life.net_reserve_pp", "CASHFLOWS_NET_RESERVE_PP_RESERVING", 1),
    "NONPAR_SAVINGS": ("nonpar_savings.net_reserve_pp", "CASHFLOWS_NET_RESERVE_PP_RESERVING", 1),
    "DEFERRED_ANNUITY": ("deferred_annuity.reserve", "CASHFLOWS_RESERVE_RESERVING", 0),
    "IMMEDIATE_ANNUITY": ("immediate_annuity.reserve", "CASHFLOWS_RESERVE_RESERVING", 0),
}


@pytest.mark.parametrize(
    "product",
    [p for p in capabilities().products if p not in (WITHOUT_SAVED_TABLES | {"US_UNIVERSAL_LIFE"})],
)
def test_saved_headline_matches_data_tool(
    tmp_path: Path, saved_store: SavedStore, product: str
) -> None:
    """Hand calculation: select the single aggregate row at the stated step and read its
    amount or published book ratio. For example, TERM step 1 gives 362.12256 per policy.
    """
    key, column, step = HEADLINES[product]
    principal = Principal(user_id="reader", products=(product,))
    settings = Settings(tmp_path, REPOSITORY, principal, "offline")
    service = ActuarialDataService(settings, principal, catalog=saved_store.catalog)
    run = saved_store.run_id(product, "valuation")
    frame = with_column_names(
        pl.read_parquet(SAVED / product / "valuation" / f"{product}_Base_aggregate_output.parquet")
    )
    expected = frame.filter(pl.col("Projection_Step") == step)[column].item()
    result = service.get_measure(run, key)
    assert isinstance(result, list), result
    (item,) = result
    assert (item.shape, item.basis, item.step) == ("scalar", "reserving", step)
    assert item.provenance.run_ids == (run,)
    assert item.value is not None
    assert within(column_class(column), item.value, expected, scale_of((expected,)), monetary=True)


@pytest.mark.parametrize("minimum", [None, 12.5])
def test_vm22_measures_read_combined_amounts_and_preserve_absence(
    tmp_path: Path, minimum: float | None
) -> None:
    products = ("US_FIXED_ANNUITY", "US_INCOME_ANNUITY")
    output = tmp_path / "output"
    output.mkdir()
    config = tmp_path / "reserves.json"
    build = EngineBuild(
        version=version(), wheel="test-fixture.whl", wheel_sha256="a" * 64, commit=None
    )
    settings = {
        "Valuation_Date": "2026-12-31",
        "Run_Type": "USAnnuityReserves",
        "Products_to_run": products,
        "US_Annuity_Reserves": {"Aggregate": True},
    }
    config.write_text(json.dumps(settings), encoding="utf-8")
    (output / "run_record.json").write_text(
        json.dumps(
            {
                "engine_version": build.version,
                "settings": settings,
                "status": "completed",
                "started_at": "2026-12-31T00:00:00+00:00",
                "finished_at": "2026-12-31T00:00:01+00:00",
                "inputs": {"config": {"path": str(config), "sha256": file_sha256(config)}},
                "kernel_identities": {product: "b" * 64 for product in products},
                "cases": [],
            }
        ),
        encoding="utf-8",
    )
    group = " + ".join(products)
    amount = "" if minimum is None else str(minimum)
    (output / "us_reserves.csv").write_text(
        "Product,Item,Amount,Note\n,NOT_COVERED,,Notice\n"
        f"{group},MINIMUM_RESERVE,{amount},Combined portfolio\n"
        f"{products[1]},DETERMINISTIC_RESERVE,0,Scenario 12\n",
        encoding="utf-8",
    )
    (output / f"{products[1]}_reserve_by_policy.csv").write_text(
        "Policy_Number,Minimum_Reserve,Rule\n001,0,DETERMINISTIC_RESERVE\n", encoding="utf-8"
    )
    principal = Principal(user_id="reader", products=products)
    service = ActuarialDataService(
        Settings(tmp_path / "home", REPOSITORY, principal, "offline"), principal
    )
    ref = ingest_run(service.store, output, build, purpose="Demo US", catalog=service.catalog)
    minimum_items = service.get_measure(ref.run_id, "us_annuity.minimum_reserve")
    assert isinstance(minimum_items, list)
    assert [(item.filters["Product"], item.value) for item in minimum_items] == (
        [] if minimum is None else [(group, minimum)]
    )
    assert (
        service.get_measure(
            ref.run_id, "us_annuity.minimum_reserve", filters={"Product": products[0]}
        )
        == []
    )
    assert service.get_measure(ref.run_id, "us_annuity.stochastic_reserve") == []
    items = service.get_measure(ref.run_id, "us_annuity.deterministic_reserve")
    assert isinstance(items, list)
    (actual,) = items
    assert (actual.filters["Product"], actual.value) == (products[1], 0.0)
