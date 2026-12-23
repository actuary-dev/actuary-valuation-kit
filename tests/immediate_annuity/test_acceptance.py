"""Hand-checkable annuity values: guaranteed payments, certain deaths around the end of the
guarantee and the effect of lighter mortality."""

import polars as pl
import pytest

from avk.api import run

from .conftest import outputs

LAYERS = {"reserving": "reserving", "be": "BE"}


def certain_book(book, monthly_rate, **policy):
    """No expenses, no margins, a flat monthly rate on every basis."""
    return (
        book.parameters(
            expense_per_payment=0.0, prudent_margin_mortality=0.0, prudent_margin_expense=0.0
        )
        .interest((1 + monthly_rate) ** 12 - 1)
        .policies([policy])
    )


@pytest.mark.parametrize("monthly_rate", [0.0, 0.004])
@pytest.mark.parametrize(
    "policy",
    [
        # The annuitant died before valuation: exactly 12 guaranteed payments remain.
        {"Annuitant Status": "Deceased", "Guarantee Period (Months)": 13},
        # A living annuitant certain to die in the first month: the guarantee pays 12.
        {"Guarantee Period (Months)": 13, "_mortality": 1.0},
    ],
    ids=["deceased", "certain-death"],
)
def test_twelve_guaranteed_arrears_payments(book, monthly_rate, policy):
    policy = dict(policy)
    mortality = policy.pop("_mortality", 0.01)
    certain_book(book, monthly_rate, **policy).mortality(mortality)
    run(book.run_file())
    aggregate, seriatim = outputs(book.folder)
    i = monthly_rate
    expected = 1200.0 if i == 0 else 100 * (1 - (1 + i) ** -12) / i
    for basis in LAYERS.values():
        assert seriatim[f"CASHFLOWS_RESERVE_{basis}".upper()][0] == pytest.approx(
            expected, rel=1e-12
        )
        assert aggregate[f"CASHFLOWS_PAYMENTS_{basis}".upper()].sum() == pytest.approx(
            1200.0, rel=1e-12
        )
    paid = aggregate.filter(pl.col("CASHFLOWS_PAYMENTS_BE") > 0)["Projection_Step"].to_list()
    assert paid == list(range(1, 13))


@pytest.mark.parametrize("timing", ["Arrears", "Advance"])
@pytest.mark.parametrize("guarantee", [24, 25, 26])
def test_certain_death_around_the_end_of_the_guarantee(book, timing, guarantee):
    """Age 65 at start, death certain in the first month at age 67: policy month 25. The
    policy started in the valuation month, so step t pays policy month t + 1."""
    certain_book(
        book, 0.0, **{"Guarantee Period (Months)": guarantee, "Payment Timing": timing}
    ).mortality(lambda age, female: 1.0 if age >= 67 else 0.0)
    run(book.run_file())
    aggregate, seriatim = outputs(book.folder)
    death = 25
    # Paid while alive at the payment date, and every guaranteed month after policy month 1.
    last_alive = death if timing == "Advance" else death - 1
    months = [m for m in range(2, 61) if m <= last_alive or m <= guarantee]
    payments = aggregate["CASHFLOWS_PAYMENTS_BE"].to_list()
    assert [step + 1 for step, value in enumerate(payments) if value] == months
    assert all(value == pytest.approx(100.0, rel=1e-12) for value in payments if value)
    assert seriatim["CASHFLOWS_RESERVE_BE"][0] == pytest.approx(100.0 * len(months), rel=1e-12)
    deaths = aggregate.filter(pl.col("DECREMENTS_DEATHS_BE") > 0)
    assert deaths["Projection_Step"].to_list() == [death - 1]
    # The guarantee state holds the contract until its last guaranteed payment.
    in_guarantee = aggregate.filter(pl.col("DECREMENTS_GUARANTEE_END_BE") > 0)
    assert in_guarantee["Projection_Step"].to_list() == list(range(death - 1, guarantee - 1))


def test_lighter_mortality_increases_or_preserves_the_payout_value(book):
    """Holding interest and benefits fixed: strictly higher where a payment after the guarantee
    gains survival probability, equal where every remaining payment is guaranteed."""
    policies = [
        {"Guarantee Period (Months)": 0},
        {"Guarantee Period (Months)": 120, "Payment Timing": "Advance"},
        {"Annuitant Status": "Deceased", "Guarantee Period (Months)": 60},
        # Terminal age within the guarantee: every remaining payment is guaranteed.
        {"Age at Policy Start": 105, "Guarantee Period (Months)": 72},
    ]
    values = []
    for scale in (1.0, 0.8):
        book.policies(policies).mortality(
            lambda age, female, scale=scale: min(1.0, 0.01 * 1.1 ** max(age - 60, 0)) * scale
        )
        run(book.run_file(name=f"scale-{scale}"))
        values.append(outputs(book.folder, f"scale-{scale}")[1])
    heavier, lighter = values
    for basis in LAYERS.values():
        column = f"CASHFLOWS_RESERVE_{basis}".upper()
        assert (lighter[column] > heavier[column])[:2].all()
        # Equal up to the last bits: the guarantee and alive paths sum in a different order.
        assert lighter[column][2:].to_list() == pytest.approx(
            heavier[column][2:].to_list(), rel=1e-12
        )
