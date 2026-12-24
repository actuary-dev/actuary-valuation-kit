"""Schema validators, canonical JSON and content-addressed evidence ids."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from avk_agents.schemas.engine import (
    AocRequest,
    AocStep,
    CaseSpec,
    Predicate,
    RunSpec,
    ScenarioSpec,
    ShockLadderRequest,
    ShockSpec,
)
from avk_agents.schemas.provenance import (
    EvidenceItem,
    Provenance,
    canonical_json,
    result_sha256,
    run_id_for,
    seal,
    sha256_hex,
    unsealed_id,
)

WHEN = datetime(2026, 1, 1, tzinfo=UTC)


def _item(value: float, measure: str, *, when: datetime = WHEN) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=unsealed_id(),
        label=measure,
        measure=measure,
        unit="currency",
        sign_convention="liability_positive",
        shape="scalar",
        value=value,
        provenance=Provenance(
            run_ids=("run_0123456789abcdef",),
            source_files=(),
            tool="test",
            computed_at=when,
            result_sha256=result_sha256(value=value),
        ),
    )


def test_canonical_json_is_sorted_compact_and_refuses_nan() -> None:
    assert canonical_json({"b": 1, "a": [1.5, None]}) == b'{"a":[1.5,null],"b":1}'
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})


def test_run_ids_and_digests() -> None:
    digest = sha256_hex(b"spec")
    assert run_id_for(digest) == "run_" + digest[:16]
    assert result_sha256(value=1.0) != result_sha256(value=1.0, table_ref="t")


def test_seal_is_deterministic_and_ignores_computation_time() -> None:
    first = seal(_item(0.0, "ul.total_reserve"))
    again = seal(_item(0.0, "ul.total_reserve", when=datetime(2030, 1, 1, tzinfo=UTC)))
    assert first.evidence_id == again.evidence_id
    assert first.evidence_id.startswith("ev_") and first.evidence_id != unsealed_id()
    # Two different measures with the same value are different claims (plan section 5 would
    # have derived both ids from the value alone).
    other = seal(_item(0.0, "ul.unit_reserve"))
    assert other.evidence_id != first.evidence_id
    assert seal(first).evidence_id == first.evidence_id


def test_models_are_frozen_and_strict() -> None:
    item = _item(1.0, "m")
    with pytest.raises(ValidationError):
        item.value = 2.0  # type: ignore[misc]
    with pytest.raises(ValidationError):
        EvidenceItem.model_validate({**item.model_dump(), "unexpected": 1})
    with pytest.raises(ValidationError):
        Provenance.model_validate({**item.provenance.model_dump(), "run_ids": ("run_x",)})


def test_predicate_arity() -> None:
    Predicate(field="Age", op="between", values=(30, 40))
    with pytest.raises(ValidationError):
        Predicate(field="Age", op="between", values=(30,))
    with pytest.raises(ValidationError):
        Predicate(field="Age", op="eq", values=(1, 2))


@pytest.mark.parametrize(
    "shock",
    [
        {"risk": "interest", "additive": 0.03},
        {"risk": "interest", "additive": -0.03},
        {"risk": "equity", "additive": 0.0},
        {"risk": "equity", "additive": 0.59},
        {"risk": "lapse", "multiplicative": 1.5, "maximum_decrease": 0.5},
        {"risk": "mortality", "multiplicative": 1.15, "start_month": 1, "end_month": "last"},
    ],
)
def test_shock_guardrails_accept(shock: dict[str, object]) -> None:
    ShockSpec.model_validate(shock)


@pytest.mark.parametrize(
    "shock",
    [
        {"risk": "interest", "additive": 0.031},
        {"risk": "equity", "additive": 0.6},  # a fall in [0, 0.6): 0.6 is excluded (G-4)
        {"risk": "equity", "additive": -0.1},
        {"risk": "equity", "additive": 0.2, "multiplicative": 1.1},
        {"risk": "equity", "additive": 0.2, "start_month": 1, "end_month": 12},
        {"risk": "mortality", "multiplicative": 2.5},
        {"risk": "mortality", "multiplicative": 1.1, "start_month": 3},
        {"risk": "mortality", "multiplicative": 1.1, "maximum_decrease": 0.5},
    ],
)
def test_shock_guardrails_reject(shock: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ShockSpec.model_validate(shock)


def test_case_and_scenario_specs() -> None:
    CaseSpec(name="mortality increase", shocks=(ShockSpec(risk="mortality", multiplicative=1.15),))
    with pytest.raises(ValidationError):
        CaseSpec(name="../escape")
    with pytest.raises(ValidationError):
        ScenarioSpec(source="registered_parquet")
    with pytest.raises(ValidationError):
        ScenarioSpec(source="deterministic", paths=10)
    ScenarioSpec(source="registered_parquet", artefact_id="esg@1", paths=500)


def _spec(run_type: str = "Valuation") -> RunSpec:
    return RunSpec.model_validate(
        {"template_id": "ul-official@1", "run_type": run_type, "product": "UNIT_LINKED"}
    )


def test_shock_ladder_request() -> None:
    ShockLadderRequest(base=_spec(), risk="interest", magnitudes=(-0.01, 0.01))
    with pytest.raises(ValidationError):
        ShockLadderRequest(base=_spec("IFRS17"), risk="interest", magnitudes=(0.01,))
    with pytest.raises(ValidationError):
        ShockLadderRequest(base=_spec(), risk="interest", magnitudes=(0.01, 0.01))


def test_aoc_request_switches_each_group_once() -> None:
    AocRequest(
        opening_template_id="open@1",
        closing_template_id="close@1",
        steps=(
            AocStep(name="Data", switch_to_closing=("valuation_date_and_policy_data",)),
            AocStep(name="Economic", switch_to_closing=("economic",)),
        ),
    )
    with pytest.raises(ValidationError):
        AocRequest(
            opening_template_id="open@1",
            closing_template_id="close@1",
            steps=(
                AocStep(name="Economic", switch_to_closing=("economic",)),
                AocStep(name="Again", switch_to_closing=("economic",)),
            ),
        )
