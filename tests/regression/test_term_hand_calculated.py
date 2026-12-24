"""One-policy Term valuation from the documented timing and reserve method."""

import csv
import json
from datetime import date

import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate
from avk.testing.parity import compare

MORTALITY = 0.5
COMMISSION = 0.1
MONTHLY_INTEREST = 0.01
EXPENSES = {"fixed": 2.0, "fixed_expenses": 12.0, "claim_expenses": 1.0}


def _hand_calculation(policy, valuation, years, lapse, mortality_margin, lapse_margin):
    """Project the opening life forward, then discount future month-end outgo."""
    issue = date.fromisoformat(policy["Policy Start Date"])
    duration = 12 * (valuation.year - issue.year) + valuation.month - issue.month + 1
    term = 12 * policy["Policy Term (Years)"]
    payment_term = 12 * policy["Premium Payment Term"]
    frequency = policy["Premium Frequency"]
    premium = policy["Premium Amount"] / frequency
    cover = policy["Sum Assured"]
    monthly_q = 1 - (1 - min(MORTALITY * (1 + mortality_margin), 1)) ** (1 / 12)
    instalment_lapse = 1 - (1 - lapse * (1 + lapse_margin)) ** (1 / frequency)
    rows = []
    opening = 1.0
    for step in range(years * 12):
        month = step + duration
        on_risk = step > 0 and 1 <= month <= term
        premium_due = on_risk and month <= payment_term and (month - 1) % (12 // frequency) == 0
        deaths = opening * monthly_q if on_risk else 0.0
        # An instalment is left unpaid at the end of the period the last one bought.
        period_ends = on_risk and month % (12 // frequency) == 0
        lapses = (opening - deaths) * instalment_lapse if period_ends else 0.0
        survivors = opening - deaths - lapses
        maturities = survivors if month == term else 0.0
        closing = survivors - maturities

        premiums = opening * premium if premium_due else 0.0
        commission = premiums * COMMISSION
        initial = opening * EXPENSES["fixed"] if on_risk and month == 1 else 0.0
        renewal = opening * EXPENSES["fixed_expenses"] / 12 if on_risk and month > 12 else 0.0
        benefits = cover * deaths
        claim_expenses = benefits * EXPENSES["claim_expenses"] / 100
        opening_cash = premiums - commission - initial - renewal
        interest = opening_cash * MONTHLY_INTEREST
        outgo = benefits + claim_expenses - opening_cash - interest
        rows.append(
            {
                "Projection_Step": step,
                "DECREMENTS_LIVES_SO_BEGIN_RESERVING": opening,
                "DECREMENTS_DEATHS_RESERVING": deaths,
                "DECREMENTS_LAPSES_RESERVING": lapses,
                "DECREMENTS_MATURITIES_RESERVING": maturities,
                "DECREMENTS_LIVES_SO_END_RESERVING": closing,
                "CASHFLOWS_PREMIUMS_RESERVING": premiums,
                "CASHFLOWS_COMMISSIONS_RESERVING": commission,
                "CASHFLOWS_INITIAL_EXPENSE_RESERVING": initial,
                "CASHFLOWS_RENEWAL_EXPENSES_RESERVING": renewal,
                "CASHFLOWS_CLAIM_EXPENSES_RESERVING": claim_expenses,
                "CASHFLOWS_DEATH_BENEFITS_RESERVING": benefits,
                "CASHFLOWS_SURRENDER_BENEFITS_RESERVING": 0.0,
                "CASHFLOWS_INTEREST_ON_CASHFLOWS_RESERVING": interest,
                "CASHFLOWS_NET_CASHFLOWS_RESERVING": outgo,
            }
        )
        opening = closing

    future = 0.0
    for row in reversed(rows):
        discounted = future if row["Projection_Step"] else 0.0
        eligible = row["DECREMENTS_LIVES_SO_END_RESERVING"] + row["DECREMENTS_MATURITIES_RESERVING"]
        row["CASHFLOWS_DISCOUNTED_NET_CF_RESERVING"] = discounted
        # A reserve per policy has no value once no policy is in force.
        row["CASHFLOWS_GROSS_RESERVE_PP_RESERVING"] = (
            max(0.0, discounted / eligible) if eligible else None
        )
        future = (future + row["CASHFLOWS_NET_CASHFLOWS_RESERVING"]) / (1 + MONTHLY_INTEREST)
    return rows


def _inputs(folder, policy, years, lapse, mortality_margin, lapse_margin):
    path = generate(folder, "TERM", 1, 209)
    cfg = json.loads(path.read_text())
    cfg["Projection_Term"] = years
    path.write_text(json.dumps(cfg))
    book = folder / "policies.csv"
    pl.read_csv(book).with_columns(
        pl.lit(value).alias(field) for field, value in policy.items()
    ).write_csv(book)

    def set_values(name, values):
        file = cfg["Inputs"]["Replace"][name]["Path"]
        pl.read_csv(file).with_columns(values.alias("value")).write_csv(file)

    for name, value in {
        "mortality": MORTALITY,
        "mortality_loadings_term": 1.0,
        "reinsurance_mortality": 0.0,
        "lapse_rates_term": lapse,
        "commissions_term": COMMISSION,
        "interest_rates": (1 + MONTHLY_INTEREST) ** 12 - 1,
    }.items():
        set_values(name, pl.lit(value))
    field = pl.col("field")
    set_values(
        "expenses_term",
        pl.when(field == "sa")
        .then(pl.col("value"))
        .otherwise(field.replace_strict(EXPENSES, default=0.0)),
    )
    values = {
        "prudent_margin_mortality": float(mortality_margin),
        "prudent_margin_lapse": float(lapse_margin),
        "prudent_margin_expense": 0.0,
        "Inflation": 0.0,
    }
    set_values(
        "product_parameters",
        pl.when(pl.col("product") == "TERM")
        .then(pl.col("parameter").replace_strict(values, default=pl.col("value")))
        .otherwise(pl.col("value")),
    )
    return path, date.fromisoformat(cfg["Valuation_Date"])


@pytest.mark.parametrize("years", [2, 3], ids=["full-runoff", "one-year-beyond"])
@pytest.mark.parametrize(
    ("start", "term", "frequency", "lapse", "mortality_margin", "lapse_margin"),
    [
        ("2026-01-01", 1, 12, 0.5, -1, -1),
        ("2025-01-01", 2, 12, 0.5, 0, 0),
        ("2026-01-01", 1, 12, 0.5, 1, 0),
        ("2026-01-01", 1, 12, 0.5, 0, 1),
        ("2025-01-01", 2, 1, 0.0, 0, 0),
        ("2025-01-01", 2, 1, 0.5, 0, 0),
    ],
    ids=["no-decrements", "monthly", "certain-death", "certain-lapse", "annual", "annual-lapse"],
)
def test_term_matches_hand_calculation(
    tmp_path, start, term, frequency, lapse, mortality_margin, lapse_margin, years
):
    policy = {
        "Policy Start Date": start,
        "Policy Term (Years)": term,
        "Premium Payment Term": term,
        "Premium Frequency": frequency,
        "Premium Amount": 120.0,
        "Sum Assured": 1000.0,
        "Age at Policy Start": 40,
        "Distribution Channel": 0,
        "Gender": "M",
        "Smoking Status": "NS",
    }
    # With both margins at -1, step 1 keeps the full life. Premium 10 less
    # commission 1 and issue expense 2 earns 0.07, giving net outgo -7.07.
    # Step 12 collects the last instalment and matures the full life.
    path, valuation = _inputs(tmp_path, policy, years, lapse, mortality_margin, lapse_margin)
    rows = _hand_calculation(policy, valuation, years, lapse, mortality_margin, lapse_margin)
    classes = {name: "decrement" if name.startswith("DECREMENTS_") else "value" for name in rows[0]}
    classes["Projection_Step"] = "identifier"
    expected = tmp_path / "expected.csv"
    with expected.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(classes))
        writer.writeheader()
        writer.writerows(rows)
    run(path)
    output = tmp_path / "output/valuation/TERM_Base_aggregate_output.csv"
    actual = tmp_path / "actual.csv"
    pl.read_csv(output).select(list(classes)).write_csv(actual)
    compare(actual, expected, classes=classes).assert_ok()
