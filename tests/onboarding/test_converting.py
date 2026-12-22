from datetime import date

import polars as pl
import pytest

from avk.onboarding.contracts import policy_contract
from avk.onboarding.converting import convert
from avk.onboarding.mapping import answer
from avk.onboarding.proposal import propose
from tests.onboarding.test_proposal import table

DATE = date(2021, 1, 1)


def legacy(ids, **columns):
    n = len(ids)
    data = {
        "POL_NO": ids,
        "DOC": ["13/04/2020"] * n,
        "SUM_INS": ["12.35"] * n,
        "PREM": ["100"] * n,
        "PREM_MODE": ["M"] * n,
        "PPT": ["10"] * n,
        "TERM_MTHS": ["120"] * n,
        "AGE_LBD": ["25"] * n,
        "SEX": ["M"] * n,
        "SMK": ["N"] * n,
        "CHNL": ["0"] * n,
        "STAT": ["IF"] * n,
        "CCY": ["INR"] * n,
    }
    source = table(pl.DataFrame(data | columns))
    mapping, _ = propose(source, "TERM")
    settings = {
        "Policy Start Date": {"date_formats": ("%d/%m/%Y", "%Y-%m-%d")},
        "Policy Term (Years)": {"unit": "months"},
        "Premium Payment Term": {"unit": "years"},
        "Age at Policy Start": {"unit": "completed"},
        "Sum Assured": {"scale": "lakh"},
        "Premium Amount": {
            "scale": "1",
            "unit": "instalment",
            "modal_factors": {"12": 0.0875, "1": 1},
        },
        "Premium Frequency": {"codes": {"M": 12, "A": 1}},
        "Smoking Status": {"codes": {"N": "NS"}},
        "Policy Status": {"codes": {"IF": 1}, "exclude": {"L": "Lapsed"}},
    }
    for name, field in mapping.fields.items():
        if field.source is not None:
            mapping = answer(mapping, name, confirmed=True, **settings.get(name, {}))
    return source, mapping


def test_conversion_preserves_identifiers_and_rejects_all_copies():
    source, mapping = legacy(
        ["000123", "0123", "123", "DUP", "DUP", None, "LAPSE"],
        DOC=["13/04/2020", "2020-04-13", "13/04/2020", "bad", "13/04/2020", "13/04/2020", "bad"],
        TERM_MTHS=["120", "120", "120", "125", "120", "120", "125"],
        STAT=["IF", "IF", "IF", "IF", "IF", "IF", "L"],
    )
    result = convert(source, mapping, policy_contract("TERM"), DATE)
    assert result.frame["Policy Number"].to_list() == ["000123", "0123", "123"]
    assert result.frame["Sum Assured"].to_list() == [1235000.0] * 3
    assert result.frame["Premium Amount"][0] == pytest.approx(1142.857142857143)
    assert result.frame.schema["Policy Start Date"] == pl.Date
    assert result.frame.schema["Policy Term (Years)"] == pl.Int64
    assert result.rejected[:, 0].to_list() == [4, 5, 6]
    assert result.excluded[:, 0].to_list() == [7]
    reasons = result.rejected[:, 1][0]
    assert "repeated" in reasons and "whole years" in reasons and "unreadable" in reasons


def test_ambiguous_dates_and_safe_whitespace():
    source, mapping = legacy(
        [" 000123 ", " a", "a", "other"],
        DOC=["13/04/2020", "13/04/2020", "13/04/2020", "03/04/2020"],
    )
    mapping = answer(mapping, "Policy Start Date", date_formats=("%d/%m/%Y", "%m/%d/%Y"))
    result = convert(source, mapping, policy_contract("TERM"), DATE)
    assert result.frame["Policy Number"].to_list() == [" 000123 ", " a", "a"]
    assert "ambiguous" in result.rejected[:, 1][0]


def test_percent_and_age_units():
    from avk.onboarding.contracts import PolicyContract

    source = table(pl.DataFrame({"Rate": ["8.5%", "12.5"], "Entry": ["30", "0"]}))
    contract = policy_contract("CREDIT_LIFE")
    fields = tuple(f for f in contract.fields if f.name in ("Interest Rate", "Age at Policy Start"))
    contract = PolicyContract(contract.product, contract.policy_table, fields, (), ())
    mapping, _ = propose(source, contract.product)
    mapping = answer(mapping, "Interest Rate", source="Rate", unit="percent", number_format="plain")
    mapping = answer(mapping, "Age at Policy Start", source="Entry", unit="next_birthday")
    result = convert(source, mapping, contract, DATE)
    assert result.frame["Interest Rate"].to_list() == [0.085]
    assert result.frame["Age at Policy Start"].to_list() == [29]
    assert result.rejected.height == 1
    review = convert(
        source, answer(mapping, "Age at Policy Start", unit="nearest_birthday"), contract, DATE
    )
    assert review.frame["Age at Policy Start"].to_list() == [30, 0]
    assert any(f.rule == "nearest birthday" and f.rows == 2 for f in review.findings)
