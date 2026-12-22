"""Raw domains and batch-independent findings for the five policy books."""

from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

from avk.api import InputError, check
from avk.products.credit_life.preparation import CreditLifePolicyValidator
from avk.products.immediate_annuity.preparation import parameter
from avk.products.immediate_annuity.validation import ImmediateAnnuityPolicyValidator
from avk.products.savings.validation import (
    DeferredAnnuityPolicyValidator,
    EndowmentPolicyValidator,
)
from avk.products.universal_life.validation import UniversalLifePolicyValidator
from avk.runtime.errors import keep_first_stage, merge_findings

CREDIT = "CREDIT_LIFE"
IMMEDIATE = "IMMEDIATE_ANNUITY"
SAVINGS = "NONPAR_SAVINGS"
DEFERRED = "DEFERRED_ANNUITY"
UNIVERSAL = "UNIVERSAL_LIFE"
AGE = "Age at Policy Start"
CHANNEL = "Distribution Channel"
GUARANTEE = "Guarantee Period (Months)"
TERM = "Policy Term (Years)"
VALUATION = date(2025, 12, 31)
VALIDATORS = {
    CREDIT: CreditLifePolicyValidator(),
    IMMEDIATE: ImmediateAnnuityPolicyValidator(),
    SAVINGS: EndowmentPolicyValidator(SAVINGS),
    DEFERRED: DeferredAnnuityPolicyValidator(DEFERRED),
    UNIVERSAL: UniversalLifePolicyValidator(),
}
AMOUNTS = {
    CREDIT: "Loan Amount",
    IMMEDIATE: "Monthly Income",
    SAVINGS: "Premium Amount",
    DEFERRED: "Premium Amount",
    UNIVERSAL: "Face Amount",
}


@pytest.mark.parametrize(
    ("product", "column", "value", "code", "accepted", "message"),
    [
        (CREDIT, "Gender", "X", "value.not_accepted", "one of", "unrecognised Gender"),
        (CREDIT, "Smoker", "X", "value.not_accepted", "one of", "unrecognised Smoker"),
        (CREDIT, AGE, "31.9", "value.not_whole", "whole numbers", "must hold whole numbers"),
        (
            CREDIT,
            TERM,
            "2.0833",
            "value.rounded",
            "whole number of months",
            "rounded down to whole months",
        ),
        (
            CREDIT,
            TERM,
            "2.55",
            "value.rounded",
            "whole number of months",
            "rounded down to whole months",
        ),
        (CREDIT, "Mode", None, "value.defaulted", "1 or blank", "default 1"),
        (CREDIT, "Interest Accrue", "", "value.defaulted", "0, 1 or blank", "default 0"),
        (
            CREDIT,
            "Mortality Table Loading Flag",
            " ",
            "value.defaulted",
            "0, 1 or blank",
            "default 0",
        ),
        (
            CREDIT,
            "Moratorium Period (months)",
            "2.5",
            "value.not_whole",
            "whole numbers",
            "must hold whole numbers",
        ),
        (CREDIT, CHANNEL, "1.5", "value.not_whole", "whole numbers", "must hold whole numbers"),
        (CREDIT, "Interest Rate", "6", "value.out_of_range", "below 1", "annual rate"),
        (CREDIT, "Loan Amount", "1,5", "value.ambiguous_grouping", "thousands", "digit grouping"),
        (CREDIT, "Policy Status", "2", "fields.ignored", "1 or blank", "Policy Status is not read"),
        (
            CREDIT,
            "Policy ID",
            "  ",
            "policy.missing_id",
            "nonblank",
            "missing or duplicate Policy ID",
        ),
        (IMMEDIATE, "Monthly Income", "0", "value.out_of_range", "above 0", "must be above 0"),
        (SAVINGS, "Premium Amount", "-1", "value.out_of_range", "at or above 0", "negative value"),
        (SAVINGS, AGE, "35.9", "value.not_whole", "whole numbers", "must hold whole numbers"),
        (SAVINGS, CHANNEL, "1.5", "value.not_whole", "whole numbers", "must hold whole numbers"),
        (
            SAVINGS,
            "Policy_Status",
            "2",
            "fields.ignored",
            "1 or blank",
            "Policy Status is not read",
        ),
        (
            UNIVERSAL,
            "Policy Status",
            "2",
            "fields.ignored",
            "1 or blank",
            "Policy Status is not read",
        ),
        (
            DEFERRED,
            "Guaranteed Crediting Rate",
            "0.25",
            "value.out_of_range",
            "below 0.25",
            "fraction",
        ),
        (
            UNIVERSAL,
            "Minimum Credited Rate",
            "1",
            "value.out_of_range",
            "below 0.25",
            "must be below 0.25",
        ),
    ],
)
def test_raw_domain(tmp_path, product, column, value, code, accepted, message, policy_book):
    book = policy_book(tmp_path, product, 4)
    if column not in book.frame.columns:
        book.frame = book.frame.with_columns(pl.lit("1").alias(column))
    book.set({column: {1: value, 3: value}})
    [found] = [item for item in VALIDATORS[product].validate(book.frame) if item.column == column]
    assert (found.code, found.column, found.count, found.total, found.row) == (
        code,
        column,
        2,
        4,
        2,
    )
    assert accepted in found.accepted
    assert found.action
    assert message in found.message
    assert found.observed == (value or "")


def test_clean_credit_life_and_whole_month_fraction(tmp_path, policy_book):
    book = policy_book(tmp_path, CREDIT, 4)
    assert check(book.write("csv")).findings == []
    book.set({TERM: {1: "2.5"}})
    assert VALIDATORS[CREDIT].validate(book.frame) == []


def test_both_credit_life_labels_are_rejected(tmp_path, policy_book):
    book = policy_book(tmp_path, CREDIT, 4).set({"Gender": {1: "X"}, "Smoker": {1: "X"}})
    with pytest.raises(InputError) as caught:
        check(book.write("csv"))
    assert {item.column for item in caught.value.findings} == {"Gender", "Smoker"}


@pytest.mark.parametrize("product", VALIDATORS)
def test_mixed_row_rules_in_slices_and_in_book(tmp_path, product, policy_book):
    book = policy_book(tmp_path, product, 6).set(
        {AGE: {1: "31.5", 5: "40.5"}, AMOUNTS[product]: {2: "-1"}, "Gender": {4: "X"}}
    )
    validate = VALIDATORS[product].validate_at
    whole = merge_findings(keep_first_stage(validate(book.frame, VALUATION)))
    assert [(item.column, item.count, item.row) for item in whole] == [
        (AGE, 2, 2),
        (AMOUNTS[product], 1, 3),
        ("Gender", 1, 5),
    ]
    for size in (1, 2, 3):
        batches = merge_findings(
            issue.shifted(first)
            for first in range(0, book.frame.height, size)
            for issue in validate(book.frame.slice(first, size), VALUATION)
        )
        assert [
            replace(item, total=book.frame.height) for item in keep_first_stage(batches)
        ] == whole
    assert len(book.one_verdict((1, 2, 3))) == len(whole)


@pytest.mark.parametrize("product", VALIDATORS)
def test_duplicates_across_batches(tmp_path, product, policy_book):
    book = policy_book(tmp_path, product, 4)
    column = VALIDATORS[product].identifier if product != CREDIT else "Policy ID"
    book.set({column: {3: book.frame[column][0]}})
    [found] = book.one_verdict((1, 2, 3))
    assert (found["code"], found["column"], found["count"], found["total"], found["row"]) == (
        "policy.duplicate_id",
        column,
        1,
        4,
        4,
    )


@pytest.mark.parametrize(
    ("product", "changes", "expected"),
    [
        (
            CREDIT,
            {AGE: {0: "0"}, CHANNEL: {3: "99"}},
            {("basis.age_outside_table", AGE, 1), ("basis.unknown_key", CHANNEL, 4)},
        ),
        (
            IMMEDIATE,
            {AGE: {0: "0", 3: "110"}, "Annuitant Status": {3: "Alive"}},
            {("basis.age_outside_table", AGE, 1), ("fields.eligibility", AGE, 4)},
        ),
        (
            SAVINGS,
            {"Premium Frequency": {0: "99"}, CHANNEL: {3: "99"}},
            {("basis.unknown_key", "Premium Frequency", 1), ("basis.unknown_key", CHANNEL, 4)},
        ),
        (
            DEFERRED,
            {CHANNEL: {0: "99"}, GUARANTEE: {3: "996"}},
            {("basis.unknown_key", CHANNEL, 1), ("basis.unknown_key", GUARANTEE, 4)},
        ),
        (
            UNIVERSAL,
            {"Premium Pattern": {0: "99"}, CHANNEL: {3: "99"}},
            {("basis.unknown_key", "Premium Pattern", 1), ("basis.unknown_key", CHANNEL, 4)},
        ),
    ],
)
def test_two_preparation_faults_in_different_batches(
    tmp_path, product, changes, expected, policy_book
):
    book = policy_book(tmp_path, product, 4).set(changes)
    if product in (CREDIT, IMMEDIATE):
        name = "mortality" if product == CREDIT else "annuitant_mortality"
        path = Path(book.config["Inputs"]["Replace"][name]["Path"])
        pl.read_csv(path).filter(pl.col("age") >= 1).write_csv(path)
    with pytest.raises(InputError) as caught:
        check(book.write("csv"))
    assert all(item.action and item.accepted and item.observed for item in caught.value.findings)
    found = book.one_verdict((1, 2, 3))
    assert {(item["code"], item["column"], item["row"]) for item in found} == expected
    assert {(item["count"], item["total"]) for item in found} == {(1, 4)}


@pytest.mark.parametrize("product", (SAVINGS, DEFERRED))
def test_excess_premiums_keep_source_rows_and_first_amounts(tmp_path, product, policy_book):
    book = policy_book(tmp_path, product, 4)
    if product == DEFERRED:
        book.set(
            {
                "Policy Start Date": {1: "2025-12-01", 3: "2025-12-01"},
                "Policy Status": {1: "Deferred", 3: "Deferred"},
                "Monthly Income": {1: "0", 3: "0"},
            }
        )
    column = "Premiums Paid to Date"
    book.set({column: {1: "10000000", 3: "20000000"}})
    [found] = book.one_verdict((1, 2, 3))
    assert (found["code"], found["column"], found["count"], found["total"], found["row"]) == (
        "fields.premiums_paid",
        column,
        2,
        4,
        2,
    )
    assert found["message"].endswith("in 2 row(s), first at data row 2")
    assert [item["row"] for item in found["sample"]] == [2, 4]
    assert found["observed"].startswith("10000000.00 paid, ")
    assert found["observed"].endswith(" scheduled")


def test_a_universal_life_policy_may_start_later_at_the_first_age(tmp_path, policy_book):
    book = policy_book(tmp_path, UNIVERSAL, 4).set(
        {
            AGE: {1: "0"},
            "Policy Start Date": {1: "2027-03-01"},
            "Account Value": {1: "0"},
            "Grace Months Elapsed": {1: "0"},
        }
    )
    assert check(book.write("csv")).points.frame["Age_at_Entry"][1] == 0


def test_a_basis_setting_is_not_blamed_on_policies(tmp_path, policy_book):
    book = policy_book(tmp_path, IMMEDIATE, 4)
    tables = {"product_parameters": SimpleNamespace(axes=[SimpleNamespace(keys=())])}
    with pytest.raises(InputError, match="missing parameter annuity_terminal_age") as caught:
        parameter(tables, "annuity_terminal_age")
    [found] = caught.value.findings
    assert (found.code, found.table) == ("basis.invalid_parameter", "product_parameters")
    assert not found.sample and book.one_verdict((1,)) == []


@pytest.mark.parametrize("product", (IMMEDIATE, DEFERRED, UNIVERSAL))
def test_short_horizon_is_one_finding_across_batches(tmp_path, product, policy_book):
    book = policy_book(tmp_path, product, 4)
    book.config["Projection_Term"] = 1
    [found] = book.one_verdict((1, 2, 3))
    assert (found["code"], found["total"]) == ("horizon.short", 4)
    assert found["count"] == len(found["sample"]) > 0
    assert "Projection_Term 1 years ends before" in found["message"]


@pytest.mark.parametrize("product", VALIDATORS)
def test_missing_column_counts_and_samples_rows(tmp_path, product, policy_book):
    book = policy_book(tmp_path, product, 4)
    book.frame = book.frame.drop("Gender")
    [found] = book.one_verdict((1, 2, 3))
    assert (found["code"], found["column"], found["count"], found["total"]) == (
        "policy.missing_column",
        "Gender",
        4,
        4,
    )
    assert [item["row"] for item in found["sample"]] == [1, 2, 3, 4]


def test_universal_life_maturity_precedes_opening_state(tmp_path, policy_book):
    book = policy_book(tmp_path, UNIVERSAL, 4).set(
        {
            "Policy Start Date": {0: "2000-01-01", 3: "2026-01-01"},
            TERM: {0: "1"},
            "Premium Payment Term": {0: "1"},
            "Account Value": {3: "10"},
            "Grace Months Elapsed": {3: "0"},
        }
    )
    [found] = book.one_verdict((1, 2, 3))
    assert (found["code"], found["row"]) == ("policy.matured", 1)


def test_immediate_annuity_row_errors_precede_date_errors(tmp_path, policy_book):
    book = policy_book(tmp_path, IMMEDIATE, 4).set(
        {
            "Policy Start Date": {0: "2026-01-01"},
            "Monthly Income": {3: "0"},
        }
    )
    [found] = book.one_verdict((1, 2, 3))
    assert (found["code"], found["row"]) == ("value.out_of_range", 4)
