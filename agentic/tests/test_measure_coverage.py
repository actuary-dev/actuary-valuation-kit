"""Plan 5, 6.2 and 9. Compare data-tool evidence with the saved demo's headline rows."""

from pathlib import Path

import polars as pl
import pytest
from avk.api import with_column_names

from avk_agents.analytics.tolerance import scale_of, within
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
    "product", [p for p in capabilities().products if p not in WITHOUT_SAVED_TABLES]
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
