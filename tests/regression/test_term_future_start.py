"""A TERM policy that starts after the valuation date pays nothing before issue.

Valuation 31 Dec 2025. Policy month 1 is the start month and step k is the k-th calendar
month after the valuation date, so a policy starting 1 Apr 2026 reaches policy month 1 at
step 4. Before the fix a monthly premium fell due at steps 1-3 (100 each, with commission)
and an annual or quarterly premium fell due a whole period before issue whenever the start
was at least one period away. Hand calculation, annual premium 1,200 and modal factors
1 / frequency from the demo basis: the first instalment is 1,200 / frequency at policy
month 1 and nothing is due earlier. Commission is the year-1 channel-0 rate, 10%.

The timing convention is unchanged: the first premium is due in policy month 1, the last
in the maturity month, and the maturity month closes every remaining life.
"""

import json

import polars as pl
import pytest

from avk.api import check, run
from avk.demo.generate import generate

STEPS = 16
MONEY = {"rel": 1e-12, "abs": 1e-9}
# Amounts paid or received in a month, on either basis (not stocks, lives or rates).
FLOWS = frozenset(
    {
        "premiums",
        "commissions",
        "initial_expense",
        "renewal_expenses",
        "claim_expenses",
        "death_benefits",
        "surrender_benefits",
        "interest_on_cashflows",
        "net_cashflows",
        "net_cf",
        "reins_premiums",
        "reins_recoveries",
        "reinsurance_premiums",
        "reinsurance_recoveries",
        "net_cf_with_reinsurance",
    }
)
PREMIUMS = {"BE": "CASHFLOWS_BE_PREMIUMS_BE", "reserving": "CASHFLOWS_PREMIUMS_RESERVING"}
COMMISSIONS = {"BE": "CASHFLOWS_BE_COMMISSIONS_BE", "reserving": "CASHFLOWS_COMMISSIONS_RESERVING"}


def _single(tmp_path, start, frequency, term=10, payment_term=10, years=2):
    path = generate(tmp_path, "TERM", 1, 209)
    book = tmp_path / "policies.csv"
    pl.read_csv(book, infer_schema_length=0).with_columns(
        pl.lit(start).alias("Policy Start Date"),
        pl.lit("1200").alias("Premium Amount"),
        pl.lit(str(frequency)).alias("Premium Frequency"),
        pl.lit(str(term)).alias("Policy Term (Years)"),
        pl.lit(str(payment_term)).alias("Premium Payment Term"),
        pl.lit("0").alias("Distribution Channel"),
    ).write_csv(book)
    cfg = json.loads(path.read_text())
    cfg["Projection_Term"] = years
    path.write_text(json.dumps(cfg))
    check(path)
    run(path)
    return pl.read_csv(tmp_path / "output/valuation/TERM_Base_aggregate_output.csv")


def _flow_columns(table):
    names = {
        column: column.removeprefix("CASHFLOWS_").removeprefix("BE_").rsplit("_", 1)[0].lower()
        for column in table.columns
        if column.startswith("CASHFLOWS_")
    }
    found = [column for column, name in names.items() if name in FLOWS]
    assert len(found) >= 20, found
    return found


@pytest.mark.parametrize(
    ("start", "frequency", "first_step", "instalment"),
    [
        ("2026-04-01", 12, 4, 100.0),
        ("2026-04-01", 4, 4, 300.0),
        ("2026-04-01", 2, 4, 600.0),
        ("2027-01-01", 1, 13, 1200.0),
        ("2026-02-01", 1, 2, 1200.0),
    ],
    ids=["monthly", "quarterly", "half-yearly", "annual-13-months-ahead", "annual-demo-start"],
)
def test_no_cashflow_before_issue(tmp_path, start, frequency, first_step, instalment):
    table = _single(tmp_path, start, frequency)
    for basis in ("BE", "reserving"):
        premiums = table[PREMIUMS[basis]]
        assert premiums[:first_step].to_list() == [0.0] * first_step, basis
        assert premiums[first_step] == pytest.approx(instalment, **MONEY)
        commissions = table[COMMISSIONS[basis]]
        assert commissions[:first_step].to_list() == [0.0] * first_step
        assert commissions[first_step] == pytest.approx(0.10 * instalment, **MONEY)
    for column in _flow_columns(table):
        assert table[column][:first_step].to_list() == [0.0] * first_step, column
    # The policy is issued in the first step: an issue month takes the initial expense.
    assert table["CASHFLOWS_BE_INITIAL_EXPENSE_BE"][first_step] > 0


def test_instalments_follow_the_mode_after_issue(tmp_path):
    table = _single(tmp_path, "2026-04-01", 4, years=2)
    due = [step for step, value in enumerate(table["CASHFLOWS_BE_PREMIUMS_BE"]) if value]
    assert due == [4, 7, 10, 13, 16, 19, 22]


def test_terminal_month_collects_its_premium_and_closes_the_policy(tmp_path):
    # Start Feb 2016, 10-year term: policy month 120 is January 2026, step 1.
    table = _single(tmp_path, "2016-02-01", 12, years=1)
    assert table["CASHFLOWS_BE_PREMIUMS_BE"][1] == pytest.approx(100.0, **MONEY)
    begin = table["DECREMENTS_LIVES_SO_BEGIN_BE"][1]
    exits = sum(
        table[f"DECREMENTS_{name}_BE".upper()][1] for name in ("deaths", "lapses", "maturities")
    )
    assert begin == pytest.approx(1.0, **MONEY)
    assert exits == pytest.approx(begin, rel=1e-12)
    assert table["DECREMENTS_LIVES_SO_END_BE"][1] == 0.0
    for column in _flow_columns(table):
        assert table[column][2:].to_list() == [0.0] * (table.height - 2), column
