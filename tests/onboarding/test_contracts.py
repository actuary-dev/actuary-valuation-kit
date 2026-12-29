from pathlib import Path

import polars as pl
import pytest

from avk.demo.generate import generate
from avk.onboarding.contracts import policy_contract, supported_products
from avk.onboarding.proposal import propose
from avk.onboarding.source import SourceOptions, SourceTable
from avk.products.credit_life import validation as credit
from avk.products.immediate_annuity import bindings as annuity
from avk.products.immediate_annuity.validation import REQUIRED as IMMEDIATE
from avk.products.registry import ProductRegistry
from avk.products.rider.validation import OPTIONS
from avk.products.savings.bindings import DEFERRED_STATUS
from avk.products.savings.validation import DEFERRED_REQUIRED, ENDOWMENT_REQUIRED
from avk.products.term import validation as term
from avk.products.universal_life.bindings import OPTION_CODES
from avk.products.universal_life.validation import REQUIRED as UNIVERSAL
from avk.runtime.errors import ConfigError

RIDER = (
    *[c for c in term.REQUIRED if c != "Premium Amount"],
    "Rider Premium",
    "Base Premium",
    "Rider Option",
)
REQUIRED = {
    "TERM": term.REQUIRED,
    **dict.fromkeys(OPTIONS.values(), RIDER),
    "CREDIT_LIFE": credit.REQUIRED,
    "IMMEDIATE_ANNUITY": IMMEDIATE,
    "NONPAR_SAVINGS": ENDOWMENT_REQUIRED,
    "DEFERRED_ANNUITY": DEFERRED_REQUIRED,
    "UNIVERSAL_LIFE": UNIVERSAL,
    "US_UNIVERSAL_LIFE": (
        *UNIVERSAL,
        "Smoking Status",
        "Guarantee Term (Years)",
        "Guarantee Monthly Charge",
        "Guarantee Account",
    ),
}


def demo(path: Path) -> SourceTable:
    frame = pl.read_csv(path, infer_schema=False)
    columns = tuple(frame.columns)
    return SourceTable(
        path,
        "csv",
        path.stat().st_size,
        "",
        SourceOptions(delimiter=","),
        columns,
        columns,
        frame,
        pl.Series(range(1, 21), dtype=pl.UInt32),
        20,
        0,
    )


@pytest.mark.parametrize("code", REQUIRED)
def test_contract_and_proposal_follow_the_validator(code, tmp_path):
    assert set(supported_products()) == set(REQUIRED)
    contract = policy_contract(code)
    factory = ProductRegistry.default().for_code(code)
    assert contract.policy_table == factory.policy_table
    assert contract.companions == factory.companion_tables == ()
    fields = {f.name: f for f in contract.fields}
    assert {f.name for f in contract.fields if f.required} == set(REQUIRED[code])
    assert len(fields) == len(contract.fields)
    assert not fields["Currency"].required
    labels = {
        "Gender": set(annuity.GENDER_CODES if code == annuity.CODE else term.GENDERS),
        "Smoking Status": set(term.SMOKING),
        "Smoker": set(term.SMOKING),
        "Payment Timing": set(annuity.TIMING_CODES),
        "Policy Status": set(DEFERRED_STATUS),
        "Annuitant Status": set(annuity.STATUS_CODES),
        "Death Benefit Option": set(OPTION_CODES),
        "Currency": set(),
        "Product Code": {code},
    }
    if code in OPTIONS.values():
        labels["Product Code"].add(
            {
                "ACCIDENTAL_DEATH_RIDER": "Accidental Death",
                "CRITICAL_ILLNESS_RIDER": "Critical Illness",
                "DISABILITY_RIDER": "Disability Rider",
            }[code]
        )
        assert set(contract.premium_fields) == {"Rider Premium", "Base Premium"}
    for f in contract.fields:
        if f.kind == "label":
            assert set(f.values) == labels[f.name]
        if f.name in contract.premium_fields:
            assert [u.value for u in f.units] == (
                ["single"] if code == "CREDIT_LIFE" else ["annual", "instalment"]
            )
    generate(tmp_path / "book", code, 20, 209)
    source = demo(tmp_path / "book" / "policies.csv")
    mapping, questions = propose(source, code)
    assert all(mapping.fields[c].source == c for c in REQUIRED[code])
    selected = source.frame.select(
        pl.col(m.source).alias(k) for k, m in mapping.fields.items() if m.source is not None
    )
    assert not [i for i in factory.validator().validate(selected) if i.severity == "error"]
    expected = {(f.name, "scale") for f in fields.values() if f.kind == "amount"}
    expected |= {(f.name, "unit") for f in fields.values() if f.units}
    expected |= {(f.name, "confirm") for f in fields.values() if f.kind == "date"}
    expected |= {("Currency", "currency"), ("Policy Status", "status")}
    assert {(q.field, q.kind) for q in questions} == expected


@pytest.mark.parametrize("code", ["UNIT_LINKED", "PARTICIPATING"])
def test_companion_books_need_their_guide(code):
    with pytest.raises(
        ConfigError,
        match="several tables.*docs/products/" + code.lower().replace("_", "-") + r"\.md",
    ):
        policy_contract(code)
