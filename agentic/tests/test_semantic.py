"""The semantic layer resolves to real columns and documented conventions."""

from __future__ import annotations

import json
import re

import polars as pl
import pytest
from avk import api
from avk.api import with_column_names
from avk.testing.parity import ToleranceClass

from avk_agents.schemas.names import ROW_LABELS, column_name
from avk_agents.semantic.classes import classes_for, column_class
from avk_agents.semantic.registry import Measure, capabilities, load
from avk_agents.service.explorer import BASIS_LABELS, _measure_groups
from tests.conftest import MANIFEST, REPOSITORY, SAVED, WITHOUT_SAVED_TABLES

# Which saved mode holds a run type's tables in the demo (a Sensitivities run writes the
# tables of a Valuation run with Cases).
MODES = {
    "Valuation": "valuation",
    "Sensitivities": "cases",
    "StressCapital": "capital",
    "IFRS17": "measurement",
}
PROJECTION_TABLE = "{product}_{case}_aggregate_output"
WRITER_TABLES = {
    "{product}_StressCapital_aggregate_output",
    "{product}_IFRS17_group_output",
    "IFRS17_rollforward",
    "technical_provisions",
    "us_reserves",
}


@pytest.fixture(scope="module")
def aggregate_columns() -> dict[tuple[str, str], set[str]]:
    """The formula output dictionary's aggregate columns, without running a projection."""
    columns: dict[tuple[str, str], set[str]] = {}
    for run_type in {r for caps in capabilities().products.values() for r in caps.run_types}:
        products = [p for p, caps in capabilities().products.items() if run_type in caps.run_types]
        rows = api.output_dictionary(products, run_type=run_type).filter(
            pl.col("Table").str.contains("aggregate")
        )
        for (product,), group in rows.group_by("Product"):
            columns[(product, run_type)] = set(group["Output"])
    return columns


@pytest.mark.parametrize("measure", load().measures.values(), ids=lambda m: m.key)
def test_measure_columns_match_engine_listing(
    measure: Measure, aggregate_columns: dict[tuple[str, str], set[str]]
) -> None:
    """Plan 6.2. Writer-produced tables have separate saved-output or engine coverage."""
    if measure.kind == "derived":
        assert all(key in load().measures for key in measure.inputs)
        return
    if measure.table in WRITER_TABLES:
        return
    assert measure.table == PROJECTION_TABLE
    for product in capabilities().products:
        if measure.applies_to(product):
            for run_type in measure.run_types:
                assert set(measure.columns()) <= aggregate_columns[(product, run_type)], (
                    product,
                    run_type,
                    measure.key,
                )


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
    reference: dict[str, ToleranceClass] = {"A": "rate", "B": "value"}
    assert classes_for(["A", "B"], reference) == reference
    # A saved manifest written before the names were in capitals classes the same columns.
    assert classes_for(["A", "B"], {"a": "rate", "b": "value"}) == reference
    assert classes_for(["A", "Policy_Number"], reference)["Policy_Number"] == "text"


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
    return with_column_names(pl.read_parquet(path)) if path.is_file() else None


@pytest.mark.parametrize("key", sorted(load().measures))
def test_measure_columns_exist_in_saved_outputs(key: str) -> None:
    measure = load().measure(key)
    if measure.kind == "derived":
        assert all(k in load().measures for k in measure.inputs)
        return
    if measure.run_types == ("TechnicalProvisions",):
        # The runtime-writer contract is exercised by the TechnicalProvisions engine test.
        assert measure.table == "technical_provisions"
        return
    if set(measure.products) <= (WITHOUT_SAVED_TABLES | {"US_UNIVERSAL_LIFE"}):
        assert not [product for product in measure.products if (SAVED / product).exists()]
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


@pytest.mark.parametrize("product", capabilities().products)
def test_product_bases_have_explorer_measures(product: str) -> None:
    """Plan 6.2 and 9. Each supported valuation basis has a labelled currency measure."""
    caps = capabilities().product(product)
    groups = _measure_groups(product)
    for basis in caps.bases:
        assert basis in BASIS_LABELS, (product, basis)
        assert any(
            "reserve" in measure.key or (basis == "mc" and "bel" in measure.key)
            for measure in groups[basis]
        ), (product, basis)
    for measure in load().measures.values():
        if measure.applies_to(product):
            assert set(measure.run_types) <= set(caps.run_types), measure.key


@pytest.mark.parametrize("product", capabilities().products)
def test_product_reporting_run_types_have_measures(product: str) -> None:
    """Plan 6.2 and 9.2. Run-specific measures cover the supported reporting frameworks."""
    run_types = capabilities().product(product).run_types
    layer = load()
    required = {
        "IFRS17": (
            "ifrs.bel_current",
            "ifrs.ra_current",
            "ifrs.csm_at_recognition",
            "ifrs.csm_bridge",
        ),
        "StressCapital": ("capital.total", "capital.risk_margin_proxy"),
        "TechnicalProvisions": ("sii.technical_provisions", "sii.risk_margin"),
        "USReserves": ("us.minimum_reserve", "us.deterministic_reserve", "us.stochastic_reserve"),
        "USAnnuityReserves": (
            "us_annuity.minimum_reserve",
            "us_annuity.deterministic_reserve",
            "us_annuity.stochastic_reserve",
        ),
    }
    for run_type, keys in required.items():
        for key in keys:
            measure = layer.measure(key)
            assert measure.applies_to(product) == (run_type in run_types), (product, key)
            assert run_type in measure.run_types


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


def test_column_names_follow_the_engine() -> None:
    """The agent package may not import the engine's rule, so its copy is held to it here."""
    files = json.loads(MANIFEST.read_text())["files"].values()
    names = ROW_LABELS | {name for entry in files for name in entry["classes"]}
    names |= {name.upper() for name in names} - {name.upper() for name in ROW_LABELS}
    for name in sorted(names):
        assert with_column_names(pl.DataFrame(schema=[name])).columns == [column_name(name)]
