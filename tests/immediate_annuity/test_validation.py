"""Policy rows the annuity rejects before projection, each with a clear message."""

import pytest

from avk.api import InputError, check


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ({"Payment Timing": "Monthly"}, r"unrecognised Payment Timing value\(s\)"),
        ({"Annuitant Status": "Dead"}, r"unrecognised Annuitant Status"),
        ({"Gender": "X"}, r"unrecognised Gender"),
        ({"Monthly Income": 100.005}, r"'Monthly Income' has more than 2 decimal places"),
        ({"Monthly Income": 0.0}, r"'Monthly Income' must be above 0"),
        ({"Guarantee Period (Months)": -1}, r"'Guarantee Period \(Months\)' must be at least 0"),
        ({"Guarantee Period (Months)": 1.5}, r"must hold whole numbers"),
        ({"Age at Policy Start": "sixty"}, r"'Age at Policy Start' has non-numeric"),
        ({"Policy Start Date": "2026-01-01"}, r"Policy Start Date is after the valuation date"),
        (
            {"Annuitant Status": "Deceased", "Guarantee Period (Months)": 1},
            r"Deceased needs a guaranteed payment after the valuation date",
        ),
        (
            {"Age at Policy Start": 100, "Policy Start Date": "2016-01-01"},
            r"have reached the terminal age 110",
        ),
        ({"Product Code": "TERM"}, r"product code"),
    ],
)
def test_invalid_policy_is_rejected(book, row, message):
    book.policies([{}, row])
    with pytest.raises(InputError, match=message):
        check(book.config)


def test_duplicate_and_missing_columns(book):
    book.policies([{"Policy Number": "A"}, {"Policy Number": "A"}])
    with pytest.raises(InputError, match="duplicate value"):
        check(book.config)
    path = book.folder / "policies.csv"
    path.write_text(path.read_text().replace("Payment Timing", "Timing"))
    with pytest.raises(InputError, match=r"missing required column\(s\): \['Payment Timing'\]"):
        check(book.config)


def test_projection_must_reach_the_last_payment(book):
    book.policies([{"Age at Policy Start": 55}])
    with pytest.raises(InputError, match="ends before the last possible payment of 1"):
        check(book.run_file(Projection_Term=54))
    check(book.run_file(Projection_Term=55))


def test_terminal_age_must_be_a_whole_age(book):
    book.parameters(annuity_terminal_age=109.5).policies([{}])
    with pytest.raises(InputError, match="annuity_terminal_age must be a whole age"):
        check(book.config)


def test_unsupported_shock_is_rejected(book):
    from avk.api import ConfigError

    book.policies([{}])
    path = book.run_file(Cases=[{"Name": "lapse", "Shocks": {"lapse": {"Multiplicative": 2}}}])
    with pytest.raises(ConfigError, match="lapse shock is not supported by IMMEDIATE_ANNUITY"):
        check(path)
