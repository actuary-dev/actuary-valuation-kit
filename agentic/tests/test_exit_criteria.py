"""M0 exit criteria on the saved demo (tests/saved/demo/10000), through the measure resolver.

- The roll-forward closes through get_rollforward-equivalent logic: about 7.5e-9 on the UL
  demo, with the release stored as a negative movement.
- UL identities hold at step 1: total = unit + non-unit; non-unit = gf_reserve_held +
  revival_provision.
"""

from __future__ import annotations

from datetime import UTC, datetime

import polars as pl
import pytest

from avk_agents.catalog.measures import MeasureError, Resolver
from tests.conftest import SAVED, SavedStore

WHEN = datetime(2026, 1, 1, tzinfo=UTC)
STEPS = ("opening", "new_business", "interest", "experience", "assumptions", "release", "closing")
ROLLFORWARD_PRODUCTS = (
    "TERM",
    "ACCIDENTAL_DEATH_RIDER",
    "CRITICAL_ILLNESS_RIDER",
    "DISABILITY_RIDER",
    "CREDIT_LIFE",
    "UNIT_LINKED",
)
BALANCES = ("csm", "loss_component", "ri_csm", "loss_recovery_component")


@pytest.fixture(scope="module")
def resolver(saved_store: SavedStore) -> Resolver:
    return Resolver(saved_store.catalog, computed_at=WHEN)


def test_ul_csm_rollforward_closes_with_release_negative(
    saved_store: SavedStore, resolver: Resolver
) -> None:
    run = saved_store.run_id("UNIT_LINKED", "rollforward")
    waterfall = resolver.get_rollforward(run, "csm")
    assert waterfall.closes
    assert waterfall.rows == 240
    assert [s.measure for s in waterfall.steps] == [f"ifrs.csm_bridge.{s}" for s in STEPS]
    # Per roll-forward row, the exactly rounded residual is 5.6e-9 ...
    assert waterfall.max_row_residual == pytest.approx(5.587935447692871e-09, rel=1e-12)
    # ... and left-to-right float addition, as the plan measured it, gives 7.45e-9.
    frame = pl.read_parquet(SAVED / "UNIT_LINKED" / "rollforward" / "IFRS17_rollforward.parquet")
    naive = max(
        abs(row[0] + row[1] + row[2] + row[3] + row[4] + row[5] - row[6])
        for row in frame.select(f"csm_{s}" for s in STEPS).iter_rows()
    )
    assert naive == pytest.approx(7.450580596923828e-09, rel=1e-12)
    # Release is stored as a negative movement on every row, as the sign registry says.
    assert waterfall.release_sign == "negative_movement"
    assert waterfall.release_sign_holds and waterfall.release_sign_violations == 0
    values = {str(s.measure).rsplit(".", 1)[1]: s.value for s in waterfall.steps}
    assert values["release"] is not None and values["release"] < 0
    # G1: the demo's prior and closing assumptions are identical, so that step is zero.
    assert values["assumptions"] == 0.0
    assert all(s.sign_convention for s in waterfall.steps)


def test_ul_rollforward_groups_close(saved_store: SavedStore, resolver: Resolver) -> None:
    run = saved_store.run_id("UNIT_LINKED", "rollforward")
    keys = ["Product", "portfolio", "cohort", "profitability"]
    waterfall = resolver.get_rollforward(run, "csm", keys)
    assert len(waterfall.groups) == 240 and waterfall.closes
    assert [tuple(g.keys.values()) for g in waterfall.groups] == sorted(
        tuple(g.keys.values()) for g in waterfall.groups
    )
    assert max(abs(g.residual) for g in waterfall.groups) == waterfall.max_row_residual
    with pytest.raises(MeasureError):
        resolver.get_rollforward(run, "csm", ["Policy_Number"])


@pytest.mark.parametrize("product", ROLLFORWARD_PRODUCTS)
@pytest.mark.parametrize("balance", BALANCES)
def test_every_saved_rollforward_closes(
    saved_store: SavedStore, resolver: Resolver, product: str, balance: str
) -> None:
    waterfall = resolver.get_rollforward(saved_store.run_id(product, "rollforward"), balance)
    assert waterfall.closes, waterfall.groups
    assert waterfall.release_sign_holds
    assert waterfall.max_row_residual < 1e-6


def test_ul_reserve_identities_hold_at_step_1(saved_store: SavedStore, resolver: Resolver) -> None:
    run = saved_store.run_id("UNIT_LINKED", "valuation")
    total = resolver.check_identity(run, "ul.total_reserve")
    assert total.holds and total.total.step == 1
    assert [c.measure for c in total.components] == ["ul.unit_reserve", "ul.non_unit_reserve"]
    assert abs(total.residual) == pytest.approx(2.0712614059448242e-06, rel=1e-9)
    non_unit = resolver.check_identity(run, "ul.non_unit_reserve")
    assert non_unit.holds and non_unit.total.step == 1
    assert [c.measure for c in non_unit.components] == [
        "ul.gf_reserve_held",
        "ul.revival_provision",
    ]
    assert abs(non_unit.residual) == pytest.approx(2.60770320892334e-08, rel=1e-9)


def test_measures_are_sealed_evidence(saved_store: SavedStore, resolver: Resolver) -> None:
    run = saved_store.run_id("UNIT_LINKED", "valuation")
    item = resolver.get_measure(run, "ul.total_reserve")
    assert item.step == 1 and item.unit == "currency" and item.basis == "reserving"
    assert item.provenance.run_ids == (run,)
    assert item.provenance.query_sql is not None and "\"Projection_Step\" = '1'" in (
        item.provenance.query_sql
    )
    (source,) = item.provenance.source_files
    assert source.path.startswith(f"runs/{run}/tables/")
    assert resolver.get_measure(run, "ul.total_reserve").evidence_id == item.evidence_id
    frame = pl.read_parquet(
        SAVED / "UNIT_LINKED" / "valuation" / "UNIT_LINKED_Base_aggregate_output.parquet"
    )
    expected = frame.filter(pl.col("Projection_Step") == 1)["cashflows_total_reserve_reserving"][0]
    assert item.value == expected


def test_derived_vector_and_capital_measures(saved_store: SavedStore, resolver: Resolver) -> None:
    valuation = saved_store.run_id("UNIT_LINKED", "valuation")
    held = resolver.get_measure(valuation, "ul.gf_reserve_held")
    dcf = resolver.get_measure(valuation, "ul.gf_reserve_dcf")
    bite = resolver.get_measure(valuation, "ul.gf_reserve_floor_bite")
    assert held.value is not None and dcf.value is not None
    assert bite.value == held.value - dcf.value
    assert bite.provenance.function == "avk_agents.analytics.floors.bite"
    outgo = resolver.get_measure(valuation, "ul.maturity_top_up_outgo_active")
    assert outgo.shape == "vector" and outgo.vector is not None and len(outgo.vector) == 372
    capital = resolver.get_measure(saved_store.run_id("PARTICIPATING", "capital"), "capital.total")
    assert capital.step == 0  # PARTICIPATING reports capital at step 0
    group = resolver.get_measure(
        saved_store.run_id("UNIT_LINKED", "measurement"), "ifrs.csm_at_recognition"
    )
    assert group.value is not None and group.value > 0


def test_measures_refuse_what_a_run_does_not_report(
    saved_store: SavedStore, resolver: Resolver
) -> None:
    with pytest.raises(MeasureError, match="not defined for TERM"):
        resolver.get_measure(saved_store.run_id("TERM", "valuation"), "ul.total_reserve")
    with pytest.raises(MeasureError, match="IFRS17 run"):
        resolver.get_measure(saved_store.run_id("UNIT_LINKED", "rollforward"), "ul.total_reserve")
    with pytest.raises(MeasureError, match="bridge"):
        resolver.get_measure(saved_store.run_id("UNIT_LINKED", "rollforward"), "ifrs.csm_bridge")
    with pytest.raises(MeasureError, match="not an IFRS 17 run"):
        resolver.get_rollforward(saved_store.run_id("UNIT_LINKED", "valuation"), "csm")
