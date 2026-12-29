"""M0 exit criteria on the saved demo (tests/saved/demo/10000), through the measure resolver.

- The roll-forward closes through get_rollforward-equivalent logic: about 7.5e-9 on the UL
  demo, with the release stored as a negative movement.
- UL identities hold at step 1: total = unit + non-unit; non-unit = gf_reserve_held +
  revival_provision.
- Every measure of the four account and annuity products (plan section 6.2, WP1) resolves on
  their saved Valuation and Cases runs, and every identity of the semantic layer closes on
  every saved run and case it applies to.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import polars as pl
import pytest
from avk.api import with_column_names

from avk_agents.analytics.ratios import book_ratio
from avk_agents.analytics.tolerance import within
from avk_agents.catalog.ingest import DEMO_MODE_RUN_TYPES
from avk_agents.catalog.measures import MeasureError, Resolver
from avk_agents.semantic.registry import capabilities, load
from tests.conftest import SAVED, WITHOUT_SAVED_TABLES, SavedStore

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
NEW_PRODUCTS = ("UNIVERSAL_LIFE", "NONPAR_SAVINGS", "DEFERRED_ANNUITY", "IMMEDIATE_ANNUITY")
NEW_MEASURES = sorted(
    key
    for key, m in load().measures.items()
    if m.products != "any" and set(m.products) & set(NEW_PRODUCTS)
)
IDENTITIES = sorted(
    key
    for key, m in load().measures.items()
    if m.identity and m.run_types != ("TechnicalProvisions",)
)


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
    frame = with_column_names(
        pl.read_parquet(SAVED / "UNIT_LINKED" / "rollforward" / "IFRS17_rollforward.parquet")
    )
    naive = max(
        abs(row[0] + row[1] + row[2] + row[3] + row[4] + row[5] - row[6])
        for row in frame.select(f"csm_{s}".upper() for s in STEPS).iter_rows()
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
    frame = with_column_names(
        pl.read_parquet(
            SAVED / "UNIT_LINKED" / "valuation" / "UNIT_LINKED_Base_aggregate_output.parquet"
        )
    )
    expected = frame.filter(pl.col("Projection_Step") == 1)["CASHFLOWS_TOTAL_RESERVE_RESERVING"][0]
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


# Measures of the account and annuity products ----------------------------------------------


def _saved_runs(
    saved_store: SavedStore, product: str, run_types: tuple[str, ...]
) -> Iterator[tuple[str, str, str]]:
    """(run id, mode, case) of every saved run and case of `product` of these run types."""
    for ref in saved_store.refs:
        if ref.products == (product,) and DEMO_MODE_RUN_TYPES[ref.mode] in run_types:
            if ref.mode == "rollforward":
                continue  # its sub-folders are roll-forward stages, not cases
            for case in ref.cases:
                yield ref.run_id, ref.mode, case


@pytest.mark.parametrize("key", NEW_MEASURES)
def test_new_measures_resolve_on_the_saved_demo(
    saved_store: SavedStore, resolver: Resolver, key: str
) -> None:
    """Each measure resolves, for every product it lists, on the saved Valuation run and on
    every case of the Cases run, to the value written at its step, with the measure's unit,
    basis and step, and a value its sign convention admits."""
    layer = load()
    measure = layer.measure(key)
    assert measure.products != "any" and measure.column is not None
    checked = 0
    for product in measure.products:
        for run, mode, case in _saved_runs(saved_store, product, measure.run_types):
            item = resolver.get_measure(run, key, product=product, case=case)
            folder = SAVED / product / mode / ("" if case == "Base" else case)
            frame = with_column_names(
                pl.read_parquet(folder / f"{product}_{case}_aggregate_output.parquet")
            )
            written = frame.filter(pl.col("Projection_Step") == measure.step)[measure.column][0]
            assert item.value == written, (product, mode, case)
            assert (item.step, item.unit, item.basis) == (measure.step, measure.unit, measure.basis)
            assert item.value is not None and layer.signs[measure.sign].admits(item.value)
            checked += 1
    # A Valuation run plus a Cases run with Base and two cases, for each product listed.
    assert checked >= 4 * len(set(measure.products) - WITHOUT_SAVED_TABLES)


@pytest.mark.parametrize("key", IDENTITIES)
def test_every_identity_closes_on_the_saved_demo(
    saved_store: SavedStore, resolver: Resolver, key: str
) -> None:
    """Under the value class, on every saved run and case the identity's measure applies to."""
    measure = load().measure(key)
    checked = 0
    for product in capabilities().products:
        if not measure.applies_to(product):
            continue
        for run, _, case in _saved_runs(saved_store, product, measure.run_types):
            result = resolver.check_identity(run, key, product=product, case=case)
            assert result.holds, (product, case, result.residual, result.allowed)
            # Capital measures name the product's capital step (WP17: capital.total).
            step = (
                capabilities().product(product).capital_step
                if measure.step == "capital_step"
                else measure.step
            )
            assert result.total.step == step
            checked += 1
    assert checked > 0


def test_deferred_annuity_reserve_is_deferral_plus_payout(
    saved_store: SavedStore, resolver: Resolver
) -> None:
    """Hand calculation at step 0, reserving basis (docs/products/savings.md): deferral
    -148,096,785.8227 + payout 790,964,719.1462 = 642,867,933.3235; written 642,867,933.3234."""
    run = saved_store.run_id("DEFERRED_ANNUITY", "valuation")
    result = resolver.check_identity(run, "deferred_annuity.reserve")
    assert result.holds and result.total.step == 0
    assert result.total.value == pytest.approx(642_867_933.3234, abs=1e-3)
    assert [c.value for c in result.components] == pytest.approx(
        [-148_096_785.8227, 790_964_719.1462], abs=1e-3
    )
    assert abs(result.residual) < 1e-6 < result.allowed


def test_universal_life_account_ledger_closes(saved_store: SavedStore, resolver: Resolver) -> None:
    """Hand calculation at step 1, best-estimate basis: 347,507,069.00 + deposits 2,844,790.50 +
    credits 773,186.65 - charges 376,165.22 - withdrawals 0 - exits 2,541,164.02 =
    348,207,716.91, the written closing account."""
    run = saved_store.run_id("UNIVERSAL_LIFE", "valuation")
    result = resolver.check_identity(run, "account.end_in_force")
    assert result.holds and result.total.step == 1
    assert [c.measure for c in result.components] == [
        "account.begin_in_force",
        "account.deposits",
        "account.credits",
    ]
    assert [c.measure for c in result.subtracted] == [
        "account.charges",
        "account.withdrawals",
        "account.exits",
    ]
    assert result.total.value == pytest.approx(348_207_716.91, abs=0.01)
    assert abs(result.residual) < 1e-6


@pytest.mark.parametrize(
    "key", sorted(k for k in NEW_MEASURES if load().measure(k).denominator is not None)
)
def test_annuity_book_ratios_recompute_from_their_amounts(
    saved_store: SavedStore, resolver: Resolver, key: str
) -> None:
    """reserve_pp = reserve / in_force_end at the same step (value class). Hand calculation for
    IMMEDIATE_ANNUITY, best estimate, step 0: 1,101,013,294.577 / 10,000 = 110,101.3295."""
    measure = load().measure(key)
    assert measure.numerator is not None and measure.denominator is not None
    for product in measure.products:
        run = saved_store.run_id(product, "valuation")
        ratio = resolver.get_measure(run, key)
        frame = with_column_names(
            pl.read_parquet(
                SAVED / product / "valuation" / f"{product}_Base_aggregate_output.parquet"
            )
        )
        row = frame.filter(pl.col("Projection_Step") == measure.step)
        recomputed = book_ratio([row[measure.numerator][0]], [row[measure.denominator][0]])
        assert recomputed is not None and ratio.value is not None
        assert within("value", recomputed, ratio.value, abs(ratio.value))
    if key == "immediate_annuity.be_reserve_pp":
        assert ratio.value == pytest.approx(110_101.3295, abs=1e-4)


def test_new_products_have_no_capital_or_ifrs17_runs(
    saved_store: SavedStore, resolver: Resolver
) -> None:
    """Capital and IFRS 17 measures do not apply where the product has no such run type."""
    run = saved_store.run_id("IMMEDIATE_ANNUITY", "valuation")
    for key in ("capital.total", "ifrs.csm_at_recognition"):
        assert not load().measure(key).applies_to("IMMEDIATE_ANNUITY")
        with pytest.raises(MeasureError, match="not defined for IMMEDIATE_ANNUITY"):
            resolver.get_measure(run, key)
    with pytest.raises(MeasureError, match="not an IFRS 17 run"):
        resolver.get_rollforward(run, "csm")
