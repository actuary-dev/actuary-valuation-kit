"""The credit-life cover at the valuation date replays every elapsed repayment.

The opening loan balance must not depend on the projection horizon. A loan of 100,000
repaid at 1,000 a month without interest has 75,000 outstanding after 25 payments,
whether the run projects one year or three.
"""

import json

import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate

VALUATION_ELAPSED = 25  # policy months from 2023-12-01 to 2025-12-31, inclusive


def oracle(loan, emi, annual_rate, accrue, holiday, elapsed):
    """The contractual balance after `elapsed` monthly steps, one plain step at a time."""
    balance = loan
    for month in range(1, elapsed + 1):
        due = emi if month >= holiday else 0.0
        balance = max(balance * (1 + annual_rate / 12 * accrue) - due, 0.0)
    return balance


def opening_cover(tmp_path, years, **loan):
    """Step-1 death benefit per death: the outstanding loan the cover starts from."""
    path = generate(tmp_path, "CREDIT_LIFE", 1, 209)
    cfg = json.loads(path.read_text())
    cfg["Projection_Term"] = years
    path.write_text(json.dumps(cfg))
    book = tmp_path / "policies.csv"
    values = {
        "Loan Amount": loan["amount"],
        "Policy start date": loan.get("start", "2023-12-01"),
        "Policy Term (Years)": 10,
        "EMI amount": loan["emi"],
        "Interest Rate": loan["rate"],
        "Interest Accrue": loan["accrue"],
        "Reducing SA": 1,
        "Moratorium Period (months)": loan["holiday"],
    }
    pl.read_csv(book).with_columns(pl.lit(v).alias(k) for k, v in values.items()).write_csv(book)
    run(path)
    frame = pl.read_csv(tmp_path / "output/valuation/CREDIT_LIFE_Base_aggregate_output.csv")
    first = frame.row(by_predicate=pl.col("Projection_Step") == 1, named=True)
    return first["cashflows_be_death_benefits_BE"] / first["decrements_deaths_BE"]


LOANS = {
    "no-interest": {"amount": 100_000, "emi": 1_000, "rate": 0.0, "accrue": 1, "holiday": 0},
    "interest-holiday": {"amount": 100_000, "emi": 1_500, "rate": 0.09, "accrue": 1, "holiday": 6},
    "paid-off": {"amount": 20_000, "emi": 1_000, "rate": 0.0, "accrue": 1, "holiday": 0},
}


@pytest.mark.parametrize("years", [1, 2, 3])
@pytest.mark.parametrize("name", sorted(LOANS))
def test_opening_cover_replays_every_elapsed_repayment(tmp_path, name, years):
    loan = LOANS[name]
    expected = oracle(
        loan["amount"],
        loan["emi"],
        loan["rate"],
        loan["accrue"],
        loan["holiday"],
        VALUATION_ELAPSED,
    )
    assert opening_cover(tmp_path, years, **loan) == pytest.approx(expected, rel=1e-12, abs=1e-9)


def test_no_interest_example_opens_at_75000(tmp_path):
    assert opening_cover(tmp_path, 1, **LOANS["no-interest"]) == pytest.approx(75_000, rel=1e-12)
