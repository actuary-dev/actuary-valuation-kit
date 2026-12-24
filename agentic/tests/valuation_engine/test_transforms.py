"""Deterministic transforms and the artefact store (plan section 6.1, guardrail G-5).

Every expected number below is worked by hand from the small invented tables in this file.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from avk_agents.catalog.artefacts import ArtefactError, ArtefactStore
from avk_agents.schemas.engine import PolicyFilter, Predicate
from avk_agents.schemas.provenance import sha256_hex
from avk_agents.transforms.derive_shocked_curve import (
    CurveShockError,
    derive_shocked_curve,
    shock_value,
    shocked_curve,
)
from avk_agents.transforms.filter_policies import (
    PolicyFilterError,
    filter_policies,
    filter_tapes,
    read_tape,
)
from avk_agents.transforms.swap_assumption_group import (
    SwapError,
    overridden_parameters,
    override_parameters,
    swap_assumption_group,
)

CURVE = b"year,field,value\n1,roi,0.04\n1,vroi,0.032\n2,roi,0.045\n"
TAPE = b"Policy Number,Sum Assured,Gender\nP1,100000,M\nP2,50000,F\nP3,,M\nP4,250000.0,F\n"
FUNDS = b"Policy Number,Fund Code,Units\nP1,EQ,10\nP1,DEBT,5\nP2,EQ,7\nP4,EQ,3\nP9,EQ,1\n"
PARAMETERS = b"product,parameter,value\nTERM,max_age,70\nUNIT_LINKED,max_age,65\nTERM,min_age,18\n"


def values(content: bytes) -> list[float]:
    return [float(line.split(",")[2]) for line in content.decode().splitlines()[1:]]


# derive_shocked_curve ---------------------------------------------------------------------


def test_shock_arithmetic_is_the_engines() -> None:
    # (value + additive) * multiplicative, as src/avk/runs/cases.py applies to interest_rates.
    content, rows = shocked_curve(CURVE, 0.01, 1.0)
    assert rows == 3
    # 0.04 + 0.01 = 0.05; 0.032 + 0.01 = 0.042; 0.045 + 0.01 = 0.055
    assert values(content) == pytest.approx([0.05, 0.042, 0.055], abs=1e-15)
    # Bitwise equal to the same double expression, written as repr (round-trips exactly).
    assert values(content) == [shock_value(v, 0.01, 1.0) for v in (0.04, 0.032, 0.045)]
    scaled, _ = shocked_curve(CURVE, 0.0, 1.5)
    # 0.04 * 1.5 = 0.06; 0.032 * 1.5 = 0.048; 0.045 * 1.5 = 0.0675
    assert values(scaled) == pytest.approx([0.06, 0.048, 0.0675], abs=1e-15)
    # Year and field columns pass through unchanged.
    assert content.decode().splitlines()[2].startswith("1,vroi,")


@pytest.mark.parametrize(
    ("additive", "multiplicative"),
    [(-1.04, 1.0), (math.nan, 1.0), (0.0, math.inf), (-2.0, 1.0)],
)
def test_shock_refuses_invalid_rates(additive: float, multiplicative: float) -> None:
    # 0.04 - 1.04 = -1.0, which is not above -1 (annual effective); NaN and inf never pass.
    with pytest.raises(CurveShockError):
        shocked_curve(CURVE, additive, multiplicative)


def test_shock_refuses_other_tables() -> None:
    with pytest.raises(CurveShockError, match="no 'value' column"):
        shocked_curve(b"year,rate\n1,0.04\n", 0.01, 1.0)
    with pytest.raises(CurveShockError, match="not a number"):
        shocked_curve(b"year,field,value\n1,roi,abc\n", 0.01, 1.0)


def test_derived_curve_is_a_content_addressed_artefact(tmp_path: Path) -> None:
    source = tmp_path / "interest_rates.csv"
    source.write_bytes(CURVE)
    store = ArtefactStore(tmp_path / "artefacts")
    up = derive_shocked_curve(store, source, product="TERM", additive=0.01)
    again = derive_shocked_curve(store, source, product="TERM", additive=0.01)
    down = derive_shocked_curve(store, source, product="TERM", additive=-0.01)
    assert up == again and up.artefact_id != down.artefact_id
    assert up.kind == "curve" and up.logical_name == "interest_rates" and up.rows == 3
    assert up.inputs == {"interest_rates": sha256_hex(CURVE)}
    assert up.parameters == {"additive": 0.01, "multiplicative": 1.0}
    assert up.transform.endswith("derive_shocked_curve") and up.approval == "pending"
    stored = store.path(up.artefact_id)
    assert sha256_hex(stored.read_bytes()) == up.sha256
    assert {a.artefact_id for a in store.list("TERM")} == {up.artefact_id, down.artefact_id}


def test_artefact_approval_and_tamper_detection(tmp_path: Path) -> None:
    source = tmp_path / "interest_rates.csv"
    source.write_bytes(CURVE)
    store = ArtefactStore(tmp_path / "artefacts")
    ref = derive_shocked_curve(store, source, product="TERM", additive=0.01)
    approved = store.approve(ref.artefact_id, by="bob", role="reviewer")
    assert approved.approval == "approved" and approved.approved_by == "bob"
    assert store.get(ref.artefact_id).approval == "approved"
    # The id hashes the content: an artefact edited in place no longer resolves.
    store.path(ref.artefact_id).write_bytes(CURVE)
    with pytest.raises(ArtefactError):
        store.path(ref.artefact_id)
    with pytest.raises(ArtefactError):
        store.get("art_0000000000000000")


# filter_policies --------------------------------------------------------------------------


def numbers(content: bytes) -> list[str]:
    return read_tape(content)["Policy Number"].to_list()


@pytest.mark.parametrize(
    ("predicates", "expected"),
    [
        # Sum Assured >= 100000: P1 (100000) and P4 (250000.0); P3 is blank and never matches.
        ([Predicate(field="Sum Assured", op="ge", values=(100000,))], ["P1", "P4"]),
        ([Predicate(field="Sum Assured", op="le", values=(50000,))], ["P2"]),
        # 50000 <= SA <= 100000: P1 and P2, bounds included.
        ([Predicate(field="Sum Assured", op="between", values=(50000, 100000))], ["P1", "P2"]),
        ([Predicate(field="Sum Assured", op="in", values=(50000, 250000))], ["P2", "P4"]),
        ([Predicate(field="Gender", op="eq", values=("F",))], ["P2", "P4"]),
        ([Predicate(field="Gender", op="ne", values=("M",))], ["P2", "P4"]),
        ([Predicate(field="Gender", op="in", values=("M",))], ["P1", "P3"]),
        # Predicates combine with AND: male and SA >= 100000 leaves P1.
        (
            [
                Predicate(field="Gender", op="eq", values=("M",)),
                Predicate(field="Sum Assured", op="ge", values=(100000,)),
            ],
            ["P1"],
        ),
    ],
)
def test_filter_predicates(predicates: list[Predicate], expected: list[str]) -> None:
    result = filter_tapes(TAPE, {}, PolicyFilter(predicates=tuple(predicates)))
    assert numbers(result.tape) == expected
    assert result.policies == len(expected)


def test_companions_follow_the_policy_number() -> None:
    cohort = PolicyFilter(predicates=(Predicate(field="Sum Assured", op="ge", values=(100000,)),))
    result = filter_tapes(TAPE, {"policy_funds_ul": FUNDS}, cohort)
    # P1 has two fund rows and P4 one; P2 and the orphan P9 are dropped: 3 rows.
    funds = read_tape(result.companions["policy_funds_ul"])
    assert funds["Policy Number"].to_list() == ["P1", "P1", "P4"]
    assert result.companion_rows == {"policy_funds_ul": 3}
    # Text cells are written back as read (no float reformatting of "250000.0").
    assert b"P4,250000.0,F" in result.tape


def test_filter_is_compiled_never_evaluated() -> None:
    hostile = "__import__('os').system('echo owned')"
    with pytest.raises(PolicyFilterError, match="no field"):
        filter_tapes(
            TAPE, {}, PolicyFilter(predicates=(Predicate(field=hostile, op="eq", values=(1,)),))
        )
    # A hostile value is a literal: it matches no gender, so the cohort is empty.
    with pytest.raises(PolicyFilterError, match="selects no policies"):
        filter_tapes(
            TAPE,
            {},
            PolicyFilter(predicates=(Predicate(field="Gender", op="eq", values=(hostile,)),)),
        )


def test_filter_limits() -> None:
    females = PolicyFilter(
        predicates=(Predicate(field="Gender", op="eq", values=("F",)),), max_policies=1
    )
    with pytest.raises(PolicyFilterError, match="above max_policies 1"):
        filter_tapes(TAPE, {}, females)
    with pytest.raises(PolicyFilterError, match="has no 'Policy Number'"):
        filter_tapes(
            TAPE,
            {"policy_funds_ul": b"Fund Code\nEQ\n"},
            females.model_copy(update={"max_policies": 5}),
        )


def test_cohort_artefacts_record_the_filter(tmp_path: Path) -> None:
    tape = tmp_path / "policies.csv"
    funds = tmp_path / "funds.csv"
    tape.write_bytes(TAPE)
    funds.write_bytes(FUNDS)
    store = ArtefactStore(tmp_path / "artefacts")
    cohort = PolicyFilter(predicates=(Predicate(field="Gender", op="eq", values=("F",)),))
    refs = filter_policies(
        store,
        product="UNIT_LINKED",
        policy_table="policies_ul",
        tape=tape,
        companions={"policy_funds_ul": funds},
        policy_filter=cohort,
    )
    assert set(refs) == {"policies_ul", "policy_funds_ul"}
    tape_ref, funds_ref = refs["policies_ul"], refs["policy_funds_ul"]
    assert tape_ref.kind == funds_ref.kind == "policy_tape"
    assert tape_ref.rows == 2 and funds_ref.rows == 2  # P2 and P4; one fund row each
    assert tape_ref.parameters["cohort"] == funds_ref.parameters["cohort"]
    assert tape_ref.parameters["filter"] == cohort.model_dump(mode="json")
    assert tape_ref.inputs == {
        "policies_ul": sha256_hex(TAPE),
        "policy_funds_ul": sha256_hex(FUNDS),
    }
    assert refs == filter_policies(
        store,
        product="UNIT_LINKED",
        policy_table="policies_ul",
        tape=tape,
        companions={"policy_funds_ul": funds},
        policy_filter=cohort,
    )


# swap_assumption_group and parameter overrides --------------------------------------------


def test_swap_takes_tables_unchanged(tmp_path: Path) -> None:
    lapse = tmp_path / "lapse.csv"
    tape = tmp_path / "opening_policies.csv"
    lapse.write_bytes(b"year,channel,rate\n1,0,0.1\n")
    tape.write_bytes(TAPE)
    store = ArtefactStore(tmp_path / "artefacts")
    refs = swap_assumption_group(
        store,
        {"lapse_rates_term": lapse, "policies_term": tape},
        product="TERM",
        group="demographic",
        from_template="term-opening@1",
        policy_tables=frozenset({"policies_term"}),
    )
    assert refs["lapse_rates_term"].kind == "assumption_table"
    assert refs["policies_term"].kind == "policy_tape" and refs["policies_term"].rows == 4
    for name, path in (("lapse_rates_term", lapse), ("policies_term", tape)):
        assert store.path(refs[name].artefact_id).read_bytes() == path.read_bytes()
        assert refs[name].inputs == {f"term-opening@1:{name}": sha256_hex(path.read_bytes())}
    assert refs["lapse_rates_term"].parameters["group"] == "demographic"


def test_parameter_override(tmp_path: Path) -> None:
    out = overridden_parameters(PARAMETERS, "TERM", {"max_age": 75})
    assert out.decode().splitlines() == [
        "product,parameter,value",
        "TERM,max_age,75.0",
        "UNIT_LINKED,max_age,65",  # another product's row is untouched
        "TERM,min_age,18",
    ]
    with pytest.raises(SwapError, match="no TERM row"):
        overridden_parameters(PARAMETERS, "TERM", {"maximum_age": 75})
    with pytest.raises(SwapError, match="finite"):
        overridden_parameters(PARAMETERS, "TERM", {"max_age": math.nan})
    with pytest.raises(SwapError, match="avk_parameters_v1"):
        overridden_parameters(b"a,b,c\n", "TERM", {"max_age": 75})
    source = tmp_path / "product_parameters.csv"
    source.write_bytes(PARAMETERS)
    ref = override_parameters(
        ArtefactStore(tmp_path / "artefacts"),
        source,
        product="TERM",
        parameter_column="TERM",
        overrides={"max_age": 75},
    )
    assert ref.kind == "parameters" and ref.rows == 3
    assert ref.parameters == {"parameter_column": "TERM", "overrides": {"max_age": 75.0}}
