"""UNIVERSAL_LIFE by hand: a year credited at the 3% floor and a year credited at the
declared 2.5% above a 1% floor, then the ledger's edge cases (no premium, no charges, an
empty account and its grace, surrender, events in the same month, maturity)."""

import math

import pytest

from .conftest import at, policy_row

FEE = 6.0  # the demo's monthly policy fee
DECLARED = 0.04 - 0.015  # the demo's flat return on investments less the crediting spread


def single(book, **values):
    """One policy, no decrements and no cost of insurance: only the fee and the crediting
    move the account."""
    book.no_decrements().table("coi_rates_universal_life", 0.0)
    book.policies([policy_row("P", **values)])
    return book.run()


@pytest.mark.parametrize(("floor", "binds"), [(0.03, True), (0.01, False)])
def test_hand_reconciled_year(book, floor, binds):
    """An account of 10,000 with no premium pays the fee and is credited monthly at 3% a
    year when the floor binds, at the declared 2.5% when it never does. After 12 months
    `A = 10000 g^12 - 6 (g + g^2 + ... + g^12)` with `g` the monthly growth factor."""
    frame = single(
        book,
        **{
            "Planned Premium": 0.0,
            "Death Benefit Option": "Increasing",
            "Minimum Credited Rate": floor,
        },
    )
    annual = floor if binds else DECLARED
    g = (1 + annual) ** (1 / 12)
    unfloored = (1 + DECLARED) ** (1 / 12)
    account = 10000.0
    for step in range(1, 13):
        row = at(frame, "P", step)
        assert row["ledger_account_begin_pp"] == pytest.approx(account, rel=1e-12)
        assert row["ledger_account_charge_pp"] == pytest.approx(FEE, rel=1e-12)
        assert row["ledger_account_deposit_pp"] == 0.0
        assert row["ledger_account_credit_pp"] == pytest.approx((account - FEE) * (g - 1), 1e-9)
        assert row["contract_credited_rate"] == pytest.approx(annual, rel=1e-12)
        assert row["contract_declared_rate"] == pytest.approx(DECLARED, rel=1e-12)
        assert row["contract_floor_binds"] == float(binds)
        assert row["contract_floor_credit"] == pytest.approx(
            (account - FEE) * (g - unfloored), rel=1e-9, abs=1e-12
        )
        account = (account - FEE) * g
    closed = 10000.0 * g**12 - FEE * g * (g**12 - 1) / (g - 1)
    assert at(frame, "P", 12)["ledger_account_end_pp"] == pytest.approx(closed, rel=1e-12)
    # 10,300 less the fees accumulated: about 10,227 with the floor, 10,177 without.
    assert closed == pytest.approx(10227.0 if binds else 10177.3, abs=0.5)


def test_zero_premium_pays_no_premium_and_no_commission(book):
    frame = single(book, **{"Planned Premium": 0.0})
    assert frame["ledger_account_deposit_pp"].abs().max() == 0.0
    assert frame["cashflows_premiums_reserving"].abs().max() == 0.0
    assert frame["cashflows_commissions_reserving"].abs().max() == 0.0
    assert frame["contract_premium_load_charge"].abs().max() == 0.0


def test_zero_charges_credit_the_whole_account(book):
    book.parameters(premium_load=0.0, monthly_policy_fee=0.0)
    frame = single(book)
    deposit = 2400.0 * 0.0875  # the monthly instalment of the planned annual premium
    g = (1 + DECLARED) ** (1 / 12)
    account = 10000.0
    for step in range(1, 25):
        row = at(frame, "P", step)
        assert row["ledger_account_charge_pp"] == 0.0
        assert row["contract_charge_shortfall"] == 0.0
        account = (account + deposit) * g
        assert row["ledger_account_end_pp"] == pytest.approx(account, rel=1e-12)


def test_depleted_fund_lapses_when_grace_runs_out(book):
    """An empty account with no premium cannot pay its charges: month 1 is the first in
    grace, month 2 the second, and at the end of month 2 (grace period 2) every survivor
    lapses with nothing paid. Deaths before then are paid the face amount."""
    book.table("surrender_rates_universal_life", 0.0)
    book.policies([policy_row("D", **{"Premium Pattern": 3, "Account Value": 0.0})])
    frame = book.run()
    first, second, third = (at(frame, "D", step) for step in (1, 2, 3))
    assert first["contract_grace_months"] == 1.0
    assert second["contract_grace_months"] == 2.0
    for row in (first, second):
        assert row["ledger_account_end_pp"] == 0.0
        assert row["contract_charge_shortfall"] == pytest.approx(row["contract_charges_due"])
        assert row["cashflows_surrender_benefits_reserving"] == 0.0
        assert row["cashflows_death_benefits_reserving"] == pytest.approx(
            100000.0 * row["decrements_deaths_reserving"], rel=1e-12
        )
    assert first["decrements_depletion_lapses_BE"] == 0.0
    survivors = second["decrements_lives_so_begin_BE"] - second["decrements_deaths_BE"]
    assert second["decrements_depletion_lapses_BE"] == pytest.approx(survivors, rel=1e-12)
    assert second["decrements_surrenders_BE"] == 0.0
    assert second["decrements_lives_so_end_BE"] == 0.0
    assert third["decrements_lives_so_begin_BE"] == 0.0


def test_grace_state_at_valuation_and_cure(book):
    """A policy one month into grace lapses in projection month 1; one that resumes premiums
    pays its charges, leaves grace and stays in force."""
    book.policies(
        [
            policy_row(
                "LAPSES",
                **{"Premium Pattern": 3, "Account Value": 0.0, "Grace Months Elapsed": 1},
            ),
            policy_row("CURES", **{"Account Value": 0.0, "Grace Months Elapsed": 1}),
        ]
    )
    frame = book.run()
    assert at(frame, "LAPSES", 0)["contract_grace_months"] == 1.0
    lapses = at(frame, "LAPSES", 1)
    assert lapses["contract_grace_months"] == 2.0
    assert lapses["decrements_lives_so_end_BE"] == 0.0
    assert lapses["decrements_depletion_lapses_BE"] > 0.99
    cures = at(frame, "CURES", 1)
    assert cures["contract_charge_shortfall"] == 0.0
    assert cures["contract_grace_months"] == 0.0
    assert cures["decrements_depletion_lapses_BE"] == 0.0
    assert cures["ledger_account_end_pp"] > 0


def test_surrender_pays_the_account_less_the_charge(book):
    book.table("mortality", 0.0).table("surrender_rates_universal_life", 0.12)
    book.policies([policy_row("S")])  # 61 months in force: policy year 6, charge 5%
    frame = book.run()
    for step in (1, 12, 13):
        row = at(frame, "S", step)
        year = (61 + step - 1) // 12 + 1
        charge = max(0.0, 0.11 - 0.01 * year)
        value = row["ledger_account_end_pp"] * (1 - charge)
        assert row["contract_surrender_value_pp"] == pytest.approx(value, rel=1e-12)
        assert row["cashflows_be_surrender_benefits_BE"] == pytest.approx(
            value * row["decrements_surrenders_BE"], rel=1e-12
        )
    lives = at(frame, "S", 1)["decrements_lives_so_begin_BE"]
    expected = lives * (1 - (1 - 0.12) ** (1 / 12))
    assert at(frame, "S", 1)["decrements_surrenders_BE"] == pytest.approx(expected, rel=1e-12)


def test_simultaneous_death_surrender_and_depletion(book):
    """Deaths come from the opening lives and are paid the death benefit; lapses come from
    the survivors of death. In the month the grace runs out the survivors all lapse."""
    book.table("mortality", 0.01).table("surrender_rates_universal_life", 0.12)
    book.policies(
        [
            policy_row("BOTH"),
            policy_row("EMPTY", **{"Premium Pattern": 3, "Account Value": 0.0}),
        ]
    )
    frame = book.run()
    q = 1 - (1 - 0.01) ** (1 / 12)
    w = 1 - (1 - 0.12) ** (1 / 12)
    both = at(frame, "BOTH", 1)
    assert both["decrements_deaths_BE"] == pytest.approx(q, rel=1e-12)
    assert both["decrements_surrenders_BE"] == pytest.approx((1 - q) * w, rel=1e-12)
    assert both["cashflows_be_death_benefits_BE"] == pytest.approx(
        max(100000.0, both["ledger_account_end_pp"]) * q, rel=1e-12
    )
    empty = at(frame, "EMPTY", 2)
    opening = empty["decrements_lives_so_begin_BE"]
    assert empty["decrements_deaths_BE"] == pytest.approx(opening * q, rel=1e-12)
    assert empty["decrements_depletion_lapses_BE"] == pytest.approx(opening * (1 - q), 1e-12)
    assert empty["decrements_surrenders_BE"] == 0.0
    assert empty["cashflows_be_death_benefits_BE"] == pytest.approx(
        100000.0 * opening * q, rel=1e-12
    )


def test_maturity_pays_the_account_and_stops_the_ledger(book):
    """A 20-year policy 238 months in force matures in projection month 2: the survivors of
    death are paid the closing account, nobody surrenders that month, and the account is
    neither charged nor credited afterwards."""
    book.table("mortality", 0.01).table("surrender_rates_universal_life", 0.12)
    empty = {"Premium Pattern": 3, "Account Value": 0.0}
    book.policies([policy_row("M", 238), policy_row("ME", 238, **empty)])
    frame = book.run()
    row = at(frame, "M", 2)
    assert row["Policy_Month"] == 240
    survivors = row["decrements_lives_so_begin_BE"] - row["decrements_deaths_BE"]
    assert row["decrements_surrenders_BE"] == 0.0
    assert row["decrements_maturities_BE"] == pytest.approx(survivors, rel=1e-12)
    assert row["cashflows_be_maturity_benefits_BE"] == pytest.approx(
        row["ledger_account_end_pp"] * survivors, rel=1e-12
    )
    assert row["decrements_lives_so_end_BE"] == 0.0
    after = at(frame, "M", 3)
    assert after["ledger_account_credit_pp"] == 0.0
    assert after["ledger_account_charge_pp"] == 0.0
    assert after["ledger_account_end_pp"] == row["ledger_account_end_pp"]
    assert math.isclose(after["decrements_lives_so_begin_BE"], 0.0)
    # An empty account reaching the end of its grace in the maturity month matures (with
    # nothing to pay) rather than lapsing.
    empty_row = at(frame, "ME", 2)
    assert empty_row["contract_grace_months"] == 2.0
    assert empty_row["decrements_depletion_lapses_BE"] == 0.0
    assert empty_row["decrements_maturities_BE"] > 0.9
    assert empty_row["cashflows_be_maturity_benefits_BE"] == 0.0
