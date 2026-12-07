"""analytics.evidence: evidence in, sealed evidence out; and the registry."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

import avk_agents.analytics as analytics
from avk_agents.analytics.evidence import derive
from avk_agents.schemas.provenance import (
    EvidenceItem,
    InputDigest,
    Provenance,
    result_sha256,
    seal,
    unsealed_id,
)

WHEN = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
DIGEST = "a" * 64


def _item(value: float, run: str, measure: str) -> EvidenceItem:
    return seal(
        EvidenceItem(
            evidence_id=unsealed_id(),
            label=measure,
            measure=measure,
            unit="currency",
            sign_convention="liability_positive",
            shape="scalar",
            value=value,
            provenance=Provenance(
                run_ids=(run,),
                source_files=(InputDigest(logical_name="t", path=f"runs/{run}/t", sha256=DIGEST),),
                tool="test",
                computed_at=WHEN,
                result_sha256=result_sha256(value=value),
            ),
        )
    )


def test_every_analytic_is_registered_with_a_tolerance_class() -> None:
    names = set(analytics.ANALYTICS)
    for module in ("attribution", "waterfall", "identities", "ratios", "sensitivity", "floors"):
        assert any(name.startswith(module + ".") for name in names)
    assert "parity_bridge.reproduces" in names
    assert {spec.tolerance for spec in analytics.ANALYTICS.values()} <= {
        "identifier",
        "rate",
        "value",
    }
    with pytest.raises(ValueError):
        analytics.analytic("value")(analytics.attribution.delta)


def test_derive_records_function_arguments_and_sources() -> None:
    base = _item(1000.0, "run_" + "1" * 16, "ul.total_reserve")
    shocked = _item(1080.0, "run_" + "2" * 16, "ul.total_reserve")
    item, result = derive(
        "attribution.delta",
        {"a": base, "b": shocked},
        label="UL total reserve movement",
        unit="currency",
        sign_convention="signed_movement",
        computed_at=WHEN,
    )
    assert result == 80.0 and item.value == 80.0 and item.shape == "scalar"
    assert item.provenance.function == "avk_agents.analytics.attribution.delta"
    assert item.provenance.run_ids == ("run_" + "1" * 16, "run_" + "2" * 16)
    assert len(item.provenance.source_files) == 2
    assert item.provenance.result_sha256 == result_sha256(value=80.0)
    # Same inputs, same id; the computation time is not part of the claim.
    later = derive(
        "attribution.delta",
        {"a": base, "b": shocked},
        label="UL total reserve movement",
        unit="currency",
        sign_convention="signed_movement",
        computed_at=datetime(2027, 1, 1, tzinfo=UTC),
    )[0]
    assert later.evidence_id == item.evidence_id
    # Swapping the arguments changes the claim and the id.
    swapped = derive(
        "attribution.delta",
        {"a": shocked, "b": base},
        label="UL total reserve movement",
        unit="currency",
        sign_convention="signed_movement",
        computed_at=WHEN,
    )[0]
    assert swapped.value == -80.0 and swapped.evidence_id != item.evidence_id


def test_derive_selects_a_field_of_a_structured_result() -> None:
    held = _item(260.0, "run_" + "1" * 16, "ul.gf_reserve_held")
    dcf = _item(184.0, "run_" + "1" * 16, "ul.gf_reserve_dcf")
    with pytest.raises(ValueError, match="select"):
        derive(
            "floors.bite",
            {"held": [held], "unfloored": [dcf]},
            label="bite",
            unit="currency",
            sign_convention="floor_bite",
        )
    item, result = derive(
        "floors.bite",
        {"held": [held], "unfloored": [dcf]},
        label="bite",
        unit="currency",
        sign_convention="floor_bite",
        select="bite",
        computed_at=WHEN,
    )
    assert item.value == 76.0 and result.binding == 1
    assert item.provenance.run_ids == ("run_" + "1" * 16,)
    assert len(item.provenance.source_files) == 1  # one file, cited once


def test_derive_vector_result_and_undefined_values() -> None:
    zero = _item(0.0, "run_" + "1" * 16, "x")
    five = _item(5.0, "run_" + "1" * 16, "x")
    undefined, _ = derive(
        "attribution.pct_change",
        {"a": zero, "b": five},
        label="change",
        unit="percent_points",
        sign_convention="signed_movement",
        computed_at=WHEN,
    )
    assert undefined.value is None
    factors, _ = derive(
        "floors.monthly_discount_factors",
        {"annual_rates": [0.0, 0.0]},
        label="v",
        unit="fraction",
        sign_convention="count",
        computed_at=WHEN,
    )
    assert factors.shape == "vector" and factors.vector == (1.0, 1.0)
