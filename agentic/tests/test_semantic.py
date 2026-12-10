"""The semantic layer resolves to real columns and documented conventions."""

from __future__ import annotations

import json
import re

import polars as pl
import pytest
from avk.testing.parity import ToleranceClass

from avk_agents.semantic.classes import classes_for, column_class
from avk_agents.semantic.registry import capabilities, load
from tests.conftest import MANIFEST, REPOSITORY, SAVED

# Which saved mode holds a run type's tables in the demo (a Sensitivities run writes the
# tables of a Valuation run with Cases).
MODES = {
    "Valuation": "valuation",
    "Sensitivities": "cases",
    "StressCapital": "capital",
    "IFRS17": "measurement",
}
NEW_PRODUCTS = ("UNIVERSAL_LIFE", "NONPAR_SAVINGS", "DEFERRED_ANNUITY", "IMMEDIATE_ANNUITY")


def test_column_classes_reproduce_the_saved_manifest() -> None:
    manifest = json.loads(MANIFEST.read_text())["files"]
    mismatches = [
        (path, column, expected, column_class(column))
        for path, entry in manifest.items()
        for column, expected in entry["classes"].items()
        if column_class(column) != expected
    ]
    assert mismatches == []
    assert sum(len(e["classes"]) for e in manifest.values()) > 10_000


def test_classes_for_uses_a_matching_reference() -> None:
    reference: dict[str, ToleranceClass] = {"a": "rate", "b": "value"}
    assert classes_for(["a", "b"], reference) == reference
    assert classes_for(["a", "Policy_Number"], reference)["Policy_Number"] == "text"


def test_layer_loads_and_signs_are_known() -> None:
    layer = load()
    assert len(layer.measures) >= 30
    for key in (
        "liability_positive",
        "mcev_bel",
        "ifrs_bel",
        "held_ri_bel",
        "negative_movement",
        "book_ratio",
    ):
        assert key in layer.signs
    assert not layer.signs["book_ratio"].additive
    assert layer.signs["negative_movement"].admits(-1.0)
    assert not layer.signs["negative_movement"].admits(1.0)


def test_plan_section_9_measures_are_present() -> None:
    layer = load()
    for key in (
        "ul.total_reserve",
        "ul.unit_reserve",
        "ul.non_unit_reserve",
        "ul.gf_reserve_held",
        "ul.gf_reserve_dcf",
        "ul.revival_provision",
        "ul.gf_reserve_floor_bite",
        "ul.total_reserve_pp",
        "ul.mc_bel",
        "ul.maturity_top_up_outgo_active",
        "ul.dpf_guarantee_outgo",
        "capital.total",
        "capital.risk_margin_proxy",
        "ifrs.csm_bridge",
        "ifrs.loss_component_bridge",
    ):
        assert key in layer.measures
    assert layer.measure("ul.total_reserve").identity == ("ul.unit_reserve", "ul.non_unit_reserve")
    assert layer.measure("ifrs.csm_bridge").release_sign == "negative_movement"


def _saved_table(product: str, mode: str, template: str) -> pl.DataFrame | None:
    name = template.format(product=product, case="Base")
    path = SAVED / product / mode / f"{name}.parquet"
    if not path.is_file() and mode == "measurement":
        path = SAVED / product / "rollforward" / f"{name}.parquet"
    return pl.read_parquet(path) if path.is_file() else None


@pytest.mark.parametrize("key", sorted(load().measures))
def test_measure_columns_exist_in_saved_outputs(key: str) -> None:
    measure = load().measure(key)
    if measure.kind == "derived":
        assert all(k in load().measures for k in measure.inputs)
        return
    assert measure.table is not None
    checked = 0
    for product in capabilities().products:
        if not measure.applies_to(product):
            continue
        for run_type in measure.run_types:
            frame = _saved_table(product, MODES[run_type], measure.table)
            if frame is None:
                continue
            missing = [c for c in measure.columns() if c not in frame.columns]
            assert missing == [], f"{product} {run_type}: {missing}"
            checked += 1
    assert checked > 0, f"no saved table to check {key} against"


@pytest.mark.parametrize("key", sorted(load().measures))
def test_measure_docs_exist(key: str) -> None:
    path, _, anchor = load().measure(key).doc.partition("#")
    text = (REPOSITORY / path).read_text(encoding="utf-8")
    if anchor:
        headings = {
            re.sub(r"[^a-z0-9 -]", "", line.lstrip("#").strip().lower()).replace(" ", "-")
            for line in text.splitlines()
            if line.startswith("#")
        }
        assert anchor in headings, f"{path} has no heading #{anchor}"


@pytest.mark.parametrize("product", NEW_PRODUCTS)
def test_new_products_have_reserves_on_each_basis(product: str) -> None:
    """Each new product has a reserve measure on every basis it reports, read from a Valuation
    run; capital and IFRS 17 measures apply only where the product has those run types."""
    layer, caps = load(), capabilities().product(product)
    mine = [m for m in layer.measures.values() if m.applies_to(product) and m.products != "any"]
    for basis in caps.bases:
        assert any(
            m.basis == basis and "Valuation" in m.run_types and "reserve" in m.key for m in mine
        ), basis
    for measure in layer.measures.values():
        if measure.applies_to(product):
            assert set(measure.run_types) <= set(caps.run_types), measure.key


def test_identities_name_known_measures_and_close_over_one_table() -> None:
    """Identity components are measures of the same products, run types, step and table, so
    one row of one table holds every term (the resolver checks them under the value class)."""
    layer = load()
    for measure in layer.measures.values():
        for key in (*measure.identity, *measure.identity_subtract):
            part = layer.measure(key)
            assert part.products == measure.products, (measure.key, key)
            assert part.run_types == measure.run_types, (measure.key, key)
            assert (part.step, part.table) == (measure.step, measure.table), (measure.key, key)
