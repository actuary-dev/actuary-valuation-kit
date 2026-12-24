"""Official run templates and the analysis-of-change groups (plan section 6.1, gap G11).

The demo pair per product is built from one invented book: the opening run file reads the
book's opening tapes at the roll-forward opening date; the closing one reads the closing tapes
at the book's valuation date with the demo closing basis (interest curve 25 bp lower, lapse
rates 10% higher). Hand calculations use the first row of each table.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import date
from pathlib import Path

import avk.api
import pytest

from avk_agents.catalog.templates import (
    CLOSING_INTEREST_SHIFT,
    CLOSING_LAPSE_MULTIPLIER,
    LAPSE_TABLES,
    TemplateError,
    TemplateRegistry,
    template_lineage,
    template_slug,
)
from avk_agents.config import Settings
from avk_agents.mcp_servers.valuation_engine.capabilities import AOC_GROUPS, aoc_config
from avk_agents.schemas.provenance import sha256_hex

from .conftest import POLICIES, SEED, Templates

DATES = {
    "TERM": (date(2025, 12, 31), date(2026, 6, 30)),
    "UNIT_LINKED": (date(2025, 6, 30), date(2025, 12, 31)),
}
DIFFERING = {
    "TERM": {"interest_rates", "lapse_rates_term", "policies_term"},
    "UNIT_LINKED": {"interest_rates", "lapse_rates_ul", "policies_ul", "policy_funds_ul"},
}


def first_value(path: Path) -> float:
    rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))
    return float(rows[0]["value"])


@pytest.mark.parametrize("product", ["TERM", "UNIT_LINKED"])
def test_demo_pair(product: str, demo_templates: Templates, settings: Settings) -> None:
    registry = TemplateRegistry(settings.templates)
    opening = registry.get(demo_templates.opening(product))
    closing = registry.get(demo_templates.closing(product))
    assert opening.template_id == f"{template_slug(product, POLICIES, SEED, 'opening')}@1"
    assert (opening.valuation_date, closing.valuation_date) == DATES[product]
    assert opening.products == closing.products == (product,)
    # One book, one lineage: the pair's runs are comparable (A8).
    assert (
        opening.template_lineage
        == closing.template_lineage
        == template_lineage(product, POLICIES, SEED)
    )
    assert opening.run_type == closing.run_type == "Valuation"
    assert opening.settings["Projection_Term"] == closing.settings["Projection_Term"]
    differing = {
        name
        for name in opening.inputs.keys() | closing.inputs.keys()
        if opening.inputs[name].sha256 != closing.inputs[name].sha256
    }
    assert differing == DIFFERING[product]
    # Closing curve: opening value - 0.0025 (e.g. 0.04 - 0.0025 = 0.0375 for the demo roi).
    shift = first_value(registry.input_path(closing, "interest_rates")) - first_value(
        registry.input_path(opening, "interest_rates")
    )
    assert shift == pytest.approx(CLOSING_INTEREST_SHIFT, abs=1e-15)
    lapse = LAPSE_TABLES[product]
    # Closing lapse: opening value * 1.1 (e.g. 0.065 * 1.1 = 0.0715 for TERM year 1).
    ratio = first_value(registry.input_path(closing, lapse)) / first_value(
        registry.input_path(opening, lapse)
    )
    assert ratio == pytest.approx(CLOSING_LAPSE_MULTIPLIER, rel=1e-12)
    # Both books have policies in force; the closing book is the opening book rolled forward.
    assert opening.policies[product] > 0 and closing.policies[product] > 0
    assert opening.policies[product] <= POLICIES and closing.policies[product] <= POLICIES


def test_registration_is_idempotent_and_versioned(
    demo_templates: Templates, settings: Settings, tmp_path: Path
) -> None:
    registry = TemplateRegistry(settings.templates)
    book = demo_templates.home / "demo-books" / f"TERM-{POLICIES}-{SEED}"
    slug = template_slug("TERM", POLICIES, SEED, "opening")
    lineage = template_lineage("TERM", POLICIES, SEED)
    again = registry.register_run_file(book / "opening.json", slug, lineage=lineage)
    assert again.template_id == demo_templates.opening("TERM")
    # The lineage is part of the record: the same file in another series is a new version.
    elsewhere = registry.register_run_file(book / "opening.json", slug, lineage="term-other")
    assert elsewhere.version == 2 and elsewhere.template_lineage == "term-other"
    # A different run file under the same slug is a new version; the first is unchanged.
    content = json.loads((book / "opening.json").read_bytes())
    content["Projection_Term"] = int(content["Projection_Term"]) - 12
    changed = tmp_path / "opening.json"
    changed.write_text(json.dumps(content), encoding="utf-8")
    second = registry.register_run_file(changed, slug, lineage=lineage)
    assert second.template_id == f"{slug}@3" and second.digest != again.digest
    assert registry.get(f"{slug}@1").digest == again.digest
    assert [r.version for r in registry.records("TERM") if r.slug == slug] == [1, 2, 3]


def test_registration_refuses_other_run_files(
    demo_templates: Templates, settings: Settings, tmp_path: Path
) -> None:
    registry = TemplateRegistry(settings.templates)
    book = demo_templates.home / "demo-books" / f"TERM-{POLICIES}-{SEED}"
    base = json.loads((book / "opening.json").read_bytes())

    def attempt(content: dict[str, object], slug: str = "term-x") -> None:
        path = tmp_path / "run.json"
        path.write_text(json.dumps(content), encoding="utf-8")
        registry.register_run_file(path, slug)

    with pytest.raises(TemplateError, match="Valuation run file"):
        attempt({**base, "Run_Type": "Sensitivities"})
    with pytest.raises(TemplateError, match="Cases"):
        attempt({**base, "Cases": {}})
    inputs = json.loads(json.dumps(base["Inputs"]))
    inputs["Replace"]["mortality"]["Source"] = "sql"
    with pytest.raises(TemplateError, match="CSV and Parquet"):
        attempt({**base, "Inputs": inputs})
    with pytest.raises(TemplateError, match="invalid template slug"):
        attempt(base, slug="Term X")


def test_stored_inputs_are_checked(demo_templates: Templates, settings: Settings) -> None:
    registry = TemplateRegistry(settings.templates)
    record = registry.get(demo_templates.opening("TERM"))
    path = registry.input_path(record, "mortality")
    assert sha256_hex(path.read_bytes()) == record.inputs["mortality"].sha256
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(TemplateError, match="changed or missing"):
        registry.input_path(record, "mortality")
    with pytest.raises(TemplateError, match="unknown template"):
        registry.get("term-demo40-s209-opening@9")


# aoc_groups.yaml against the engine -------------------------------------------------------


@pytest.mark.parametrize("product", sorted(aoc_config().products))
def test_aoc_groups_cover_every_declared_input_once(product: str) -> None:
    (info,) = avk.api.catalog((product,))
    declared = {table.name for table in info.tables}
    assert {info.policy_table, *info.companion_tables} <= declared
    groups = aoc_config().products[product].groups
    assert set(groups) == set(AOC_GROUPS)
    listed = [table for tables in groups.values() for table in tables]
    assert len(listed) == len(set(listed)), "a table belongs to exactly one group"
    assert set(listed) == declared
    assert set(groups["valuation_date_and_policy_data"]) == {
        info.policy_table,
        *info.companion_tables,
    }
    assert groups["methodology"] == ()


@pytest.mark.parametrize("product", sorted(aoc_config().products))
def test_reported_columns_are_aggregate_outputs(product: str) -> None:
    dictionary = avk.api.output_dictionary()
    rows = dictionary.filter(
        (dictionary["Product"] == product) & dictionary["Table"].str.contains("aggregate")
    )
    outputs = set(rows["Output"].to_list())
    config = aoc_config()
    assert set(config.products[product].headline) <= outputs
    assert set(config.ladder[product].columns) <= outputs
