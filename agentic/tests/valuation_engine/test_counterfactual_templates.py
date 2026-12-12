"""Counterfactual template variants (plan 9.3, row 8; WP12).

A reviewer registers a variant of an official template that switches one candidate mechanism off
(here dynamic lapse, N4). It shares the official template's lineage (A8), names what it varies,
and is never reported as having an official run. An official template's digest is unchanged by
the new fields.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from avk_agents.catalog.templates import TemplateError, TemplateRegistry
from avk_agents.config import Settings
from avk_agents.schemas.provenance import canonical_json, sha256_hex

from .conftest import POLICIES, SEED, ServiceFactory, Templates

DYNAMIC_LAPSE = {
    basis: {"Enabled": True, "Slope": 2.0, "Floor": 0.5, "Cap": 1.5}
    for basis in ("reserving", "be", "mc")
}


def closing_file(templates: Templates) -> Path:
    return templates.home / "demo-books" / f"UNIT_LINKED-{POLICIES}-{SEED}" / "closing.json"


def variant_file(templates: Templates, folder: Path) -> Path:
    content = json.loads(closing_file(templates).read_text(encoding="utf-8"))
    content["Dynamic_Lapse"] = DYNAMIC_LAPSE
    path = folder / "closing-with-dynamic-lapse.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    return path


def test_official_digest_is_unchanged(demo_templates: Templates, settings: Settings) -> None:
    """The official digest still hashes exactly the settings, the inputs and the lineage."""
    registry = TemplateRegistry(settings.templates)
    record = registry.get(demo_templates.closing("UNIT_LINKED"))
    expected = sha256_hex(
        canonical_json(
            {
                "settings": record.settings,
                "inputs": {
                    n: [i.sha256, i.format, i.source, i.file_name] for n, i in record.inputs.items()
                },
                "lineage": record.lineage,
            }
        )
    )
    assert record.digest == expected
    assert record.counterfactual_of is None and record.switches_off is None


def test_variant_names_its_template_and_mechanism(
    demo_templates: Templates, settings: Settings, tmp_path: Path
) -> None:
    registry = TemplateRegistry(settings.templates)
    official = registry.get(demo_templates.closing("UNIT_LINKED"))
    variant = registry.register_run_file(
        variant_file(demo_templates, tmp_path),
        f"{official.slug}-cf-n4",
        lineage=official.template_lineage,
        counterfactual_of=official.template_id,
        switches_off="N4",
    )
    assert variant.template_lineage == official.template_lineage
    assert variant.digest != official.digest
    ref = variant.ref()
    assert (ref.counterfactual_of, ref.switches_off) == (official.template_id, "N4")
    # Registering the same content again is idempotent.
    again = registry.register_run_file(
        variant_file(demo_templates, tmp_path),
        f"{official.slug}-cf-n4",
        lineage=official.template_lineage,
        counterfactual_of=official.template_id,
        switches_off="N4",
    )
    assert again.template_id == variant.template_id
    with pytest.raises(TemplateError, match="names its template and its mechanism"):
        registry.register_run_file(
            variant_file(demo_templates, tmp_path),
            f"{official.slug}-cf-bad",
            counterfactual_of=official.template_id,
        )


def test_variants_never_have_an_official_run(
    demo_templates: Templates,
    settings: Settings,
    make_service: ServiceFactory,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Even when its unshocked run is stored (a counterfactual ladder's base point), a variant
    reports no source run, so scope never takes it for an official valuation."""
    registry = TemplateRegistry(settings.templates)
    official = registry.get(demo_templates.closing("UNIT_LINKED"))
    registry.register_run_file(
        variant_file(demo_templates, tmp_path),
        f"{official.slug}-cf-n4",
        lineage=official.template_lineage,
        counterfactual_of=official.template_id,
        switches_off="N4",
    )
    service = make_service()
    monkeypatch.setattr(service.store, "exists", lambda run_id: True)
    refs = {ref.template_id: ref for ref in service.list_templates("UNIT_LINKED")}
    assert refs[official.template_id].source_run_id is not None
    (variant,) = [ref for ref in refs.values() if ref.counterfactual_of is not None]
    assert variant.source_run_id is None and variant.switches_off == "N4"
