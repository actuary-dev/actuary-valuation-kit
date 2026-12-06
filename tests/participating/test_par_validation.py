"""Policy rules of `policies_par`: structural, dated, eligibility and status, one each."""

import polars as pl
import pytest

from avk.products.participating.validation import (
    ParticipatingPolicyValidator,
    check_policies_against_tables,
    whole_months,
)

from .conftest import VALUATION, frame, policy, valid_rows

T = "policies_par: "


def errors(book):
    return [i.message for i in ParticipatingPolicyValidator().validate_at(book, VALUATION)]


def against(book, tables):
    return check_policies_against_tables(book, tables, VALUATION)


def with_row(number, **fields):
    rows = valid_rows()
    index = next(i for i, row in enumerate(rows) if row["Policy Number"] == number)
    rows[index] = {**rows[index], **fields}
    return frame(rows)


def test_valid_book_passes(book, par_tables):
    assert errors(book) == []
    assert against(book, par_tables) == []


def test_whole_months_counts_completed_months():
    starts = pl.Series(
        ["2025-12-31", "2025-12-01", "2024-06-30", "2025-01-31", "2015-12-31"]
    ).str.to_date()
    months = pl.select(whole_months(pl.lit(starts), VALUATION)).to_series().to_list()
    assert months == [0, 0, 18, 11, 120]


@pytest.mark.parametrize(
    ("book", "message"),
    [
        (frame(valid_rows()).drop("Legal Entity"), "missing required column(s) ['Legal Entity']"),
        (with_row("PAR02", **{"Sum Assured": None}), "missing value(s) in ['Sum Assured']"),
        (
            with_row("PAR02", **{"EMR": "high"}),
            "non-numeric or non-finite value(s) in ['EMR']",
        ),
        (
            with_row("PAR02", **{"Status Date": "2020-13-45"}),
            "unparseable date(s) in ['Status Date']",
        ),
        (
            with_row("PAR02", **{"Policy Number": "PAR01"}),
            "Policy Number must be unique (1 policy(ies): PAR01)",
        ),
        (with_row("PAR02", **{"Product Code": "TERM"}), "Product Code must be PARTICIPATING"),
        (with_row("PAR02", **{"Currency": "USD"}), "a run holds a single Currency"),
        (with_row("PAR02", Gender="T"), "Gender must be one of ['M', 'F'] (1 policy(ies): PAR02)"),
        (
            with_row("PAR02", **{"Smoking Status": "Y"}),
            "Smoking Status must be one of ['NS', 'S'] (1 policy(ies): PAR02)",
        ),
        (
            with_row("PAR02", **{"Measurement Model": "GMM"}),
            "Measurement Model must be one of ['VFA'] (1 policy(ies): PAR02)",
        ),
        (
            with_row("PAR02", **{"Instalments Paid": 2.5}),
            "Instalments Paid must be a nonnegative integer (1 policy(ies): PAR02)",
        ),
        (
            with_row("PAR02", **{"Premium Frequency": 3}),
            "Premium Frequency must be one of [1, 2, 4, 12] (1 policy(ies): PAR02)",
        ),
        (
            with_row("PAR02", **{"Policy Status": 3}),
            "Policy Status must be one of [0, 1, 2] (1 policy(ies): PAR02)",
        ),
        (
            with_row("PAR02", **{"Vested Reversionary Bonus": -1.0}),
            "amounts must be nonnegative: ['Vested Reversionary Bonus']",
        ),
        (with_row("PAR02", EMR=0.0), "EMR must be positive (1 policy(ies): PAR02)"),
        (
            with_row("PAR02", **{"Asset Share Scaling": 0.0}),
            "Asset Share Scaling must be positive (1 policy(ies): PAR02)",
        ),
        (
            with_row("PAR02", **{"Age at Policy Start": 30}),
            "Age at Policy Start must equal completed years from Date of Birth to Policy Start "
            "Date (1 policy(ies): PAR02)",
        ),
        (
            with_row("PAR02", **{"Revival Date": "2025-01-31"}),
            "Revival Date is required for Policy Status 2 and must be empty otherwise "
            "(1 policy(ies): PAR02)",
        ),
        (
            with_row("PAR06", **{"Revival Date": None}),
            "Revival Date is required for Policy Status 2 and must be empty otherwise "
            "(1 policy(ies): PAR06)",
        ),
        (
            with_row("PAR02", **{"Valuation Date": "2025-11-30"}),
            "Valuation Date must equal the run's valuation date 2025-12-31 (1 policy(ies): PAR02)",
        ),
        (
            with_row("PAR02", **{"Status Date": "2024-01-31"}),
            "dates must satisfy Policy Start Date <= Status Date <= valuation date "
            "(1 policy(ies): PAR02)",
        ),
        (
            with_row("PAR06", **{"Revival Date": "2026-01-31"}),
            "dates must satisfy Status Date <= Revival Date <= valuation date "
            "(1 policy(ies): PAR06)",
        ),
        (
            frame([*valid_rows(), policy("PAR99", start="2005-12-31")]),
            "1 policy row(s) matured before the valuation date",
        ),
    ],
)
def test_each_row_rule(book, message):
    found = errors(book)
    assert any(m.startswith(T + message) or m == message for m in found), found


def test_messages_name_at_most_five_policies():
    rows = [
        policy(f"P{i:02}", **{"Policy Number": f"P{i:02}", "Smoking Status": "X"}) for i in range(7)
    ]
    message = next(m for m in errors(frame(rows)) if "Smoking Status" in m)
    assert message.endswith("(7 policy(ies): P00, P01, P02, P03, P04, ...)")


@pytest.mark.parametrize(
    ("number", "fields", "message"),
    [
        (
            "PAR02",
            {"Product Variant": "PAR_ENDOWMENT "},
            "Product Variant must exist in par_variants (exact match)",
        ),
        (
            "PAR07",
            {"Date of Birth": "1958-02-20", "Age at Policy Start": 60},
            "Age at Policy Start must lie within the variant's entry ages "
            "(min_entry_age to max_entry_age)",
        ),
        (
            "PAR08",
            {"Date of Birth": "1959-11-30", "Age at Policy Start": 51},
            "Age at Policy Start plus Policy Term (Years) must not exceed the variant's "
            "max_maturity_age",
        ),
        (
            "PAR07",
            {"Policy Term (Years)": 26, "Premium Payment Term (Years)": 26},
            "Policy Term (Years) must lie within the variant's terms (min_term to max_term)",
        ),
        (
            "PAR04",
            {"Premium Payment Term (Years)": 8},
            "Premium Payment Term (Years) must equal the term or a limited term the variant "
            "offers below it",
        ),
        (
            "PAR02",
            {"Sum Assured": 99999.0},
            "Sum Assured must be at least the variant's min_sum_assured",
        ),
        (
            "PAR03",
            {
                "Annualised Premium": 22000.0,
                "Premiums Paid To Date": 22000.0 * 1.05 / 12 * 72,
            },
            "Annualised Premium must be at least the variant's minimum for the premium mode",
        ),
        (
            "PAR03",
            {"Premiums Paid To Date": 360000.0},
            "Premiums Paid To Date must equal Instalments Paid x instalment",
        ),
        (
            "PAR02",
            {"Instalments Paid": 1, "Premiums Paid To Date": 81000.0},
            "Instalments Paid must equal the instalments due to date for Policy Status 0 and "
            "2, and be fewer for Policy Status 1",
        ),
        (
            "PAR05",
            {
                "Instalments Paid": 9,
                "Premiums Paid To Date": 774000.0,
                "Paid Up Sum Assured": 432000.0,
            },
            "Instalments Paid must equal the instalments due to date for Policy Status 0 and "
            "2, and be fewer for Policy Status 1",
        ),
        (
            "PAR05",
            {
                "Instalments Paid": 1,
                "Premiums Paid To Date": 86000.0,
                "Paid Up Sum Assured": 48000.0,
            },
            "a paid-up policy (Policy Status 1) must have paid the regime's paid_up_years of "
            "premiums",
        ),
        (
            "PAR05",
            {"Paid Up Sum Assured": 200000.0},
            "Paid Up Sum Assured must equal Sum Assured x Instalments Paid / instalments payable "
            "for Policy Status 1 and be 0 otherwise",
        ),
        (
            "PAR02",
            {"Paid Up Sum Assured": 1.0},
            "Paid Up Sum Assured must equal Sum Assured x Instalments Paid / instalments payable "
            "for Policy Status 1 and be 0 otherwise",
        ),
        (
            "PAR06",
            {"Status Date": "2018-01-31", "Revival Date": "2023-03-31"},
            "a revived policy (Policy Status 2) must be revived within the regime's "
            "revival_years of its Status Date",
        ),
        (
            "PAR01",
            {"Vested Reversionary Bonus": 100.0},
            "a policy at duration 0 carries no Vested Reversionary Bonus or Opening Asset Share",
        ),
    ],
)
def test_each_eligibility_and_status_rule(par_tables, number, fields, message):
    book = with_row(number, **fields)
    assert errors(book) == []
    found = against(book, par_tables)
    assert any(
        m.startswith(T + message) and m.endswith(f"(1 policy(ies): {number})") for m in found
    ), found


def test_tolerance_of_derived_amounts(par_tables):
    # 1e-9 relative plus 0.01 absolute: paise-rounded premiums pass, a rupee does not.
    assert against(with_row("PAR03", **{"Premiums Paid To Date": 378000.01}), par_tables) == []
    assert against(with_row("PAR03", **{"Premiums Paid To Date": 378001.0}), par_tables)


def test_workbook_policy_twenty_shape_is_rejected_by_name(par_tables):
    # Entry age 58 last birthday with a 20-year term on the variant capped at 55 and 70.
    book = with_row(
        "PAR07",
        **{
            "Date of Birth": "1960-06-30",
            "Age at Policy Start": 58,
            "Policy Term (Years)": 20,
            "Premium Payment Term (Years)": 20,
            "Premium Frequency": 1,
            "Annualised Premium": 84000.0,
            "Sum Assured": 800000.0,
            "Instalments Paid": 7,
            "Premiums Paid To Date": 588000.0,
        },
    )
    found = against(book, par_tables)
    assert [m.rsplit(" (", 1)[0] for m in found] == [
        T + "Age at Policy Start must lie within the variant's entry ages "
        "(min_entry_age to max_entry_age)",
        T + "Age at Policy Start plus Policy Term (Years) must not exceed the variant's "
        "max_maturity_age",
    ]
    assert all(m.endswith("(1 policy(ies): PAR07)") for m in found)
