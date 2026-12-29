"""Small hand cases for the two accounts, section 3.B.5 and the scenario projection."""

import json
import math
from pathlib import Path

import numba
import numpy as np
import polars as pl
import pytest

from avk.api import InputError, check, resolve_scope, run
from avk.demo.generate import generate
from avk.extend.create import new_package
from avk.extend.packages import on_trial, read_package
from avk.products.us_universal_life.bindings import CODE
from avk.products.us_universal_life.formulas import UsUniversalLife
from avk.products.us_universal_life.reserve import (
    Terms,
    allowance,
    close,
    level_premium,
    need,
    reserve,
)
from avk.runs.us_projection import projection, reserve_kernel
from avk.runs.us_reserve_math import Cashflows, year_ends
from avk.runs.us_reserves import UniversalProjection
from avk.runtime.errors import ConfigError

TOTAL = "CASHFLOWS_NET_PREMIUM_RESERVE_RESERVING"


def update(path: Path, **changes):
    path.write_text(json.dumps(json.loads(path.read_text()) | changes))


@pytest.fixture
def book(tmp_path):
    generate(tmp_path, CODE, 4, 209)
    return tmp_path


def policies(book, **changes):
    path = book / "policies.csv"
    rows = pl.read_csv(path).to_dicts()
    rows[1].update(changes)
    pl.DataFrame(rows).write_csv(path)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"Policy Start Date": "2019-01-01"}, "2020"),
        ({"Guarantee Term (Years)": 5}, "Guarantee Term"),
        ({"Guarantee Term (Years)": 97}, "guarantee no longer"),
        ({"Age at Policy Start": 103}, "age 121"),
        ({"Grace Months Elapsed": 1}, "guarantee holds"),
        ({"Grace Months Elapsed": 1, "Account Value": 1.0}, "Account Value"),
        ({"Smoking Status": "NS", "Guarantee Monthly Charge": 0.0}, "costs nothing"),
        ({"Premium Payment Term": 0}, "premium year"),
        ({"Minimum Credited Rate": 0.25}, "Minimum Credited Rate"),
        ({"Premium Frequency": 5}, "frequency"),
        ({"Guarantee Monthly Charge": -1.0}, "Guarantee Monthly Charge"),
        ({"Account Value": -1.0}, "Account Value"),
        ({"Grace Months Elapsed": 2}, "grace period"),
        ({"Mortality Rating": 0.0}, "Mortality Rating"),
        ({"Smoking Status": "X"}, "Smoking Status"),
        ({"Gender": "X"}, "Gender"),
        ({"Death Benefit Option": "Both"}, "Death Benefit Option"),
        ({"Planned Premium": -1.0}, "Planned Premium"),
        ({"Face Amount": 0.0}, "Face Amount"),
        ({"Minimum Credited Rate": -0.5}, "Minimum Credited Rate"),
        ({"Premium Payment Term": 97}, "Premium Payment Term"),
        ({"Premium Pattern": 9}, "premium pattern not in"),
        ({"Distribution Channel": 4}, "channel not in"),
        ({"Guarantee Term (Years)": 6.5}, "whole numbers"),
    ],
)
def test_bad_policy(book, change, reason):
    if "Mortality Rating" in change:
        path = book / "policies.csv"
        pl.read_csv(path).with_columns(pl.lit(1.0).alias("Mortality Rating")).write_csv(path)
    policies(book, **change)
    with pytest.raises(InputError, match=reason) as error:
        check(book / "valuation.json")
    assert "row 2" in str(error.value) or any(
        i.sample[0].row == 2 for i in error.value.findings if i.sample
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("premium_load", 0.11),
        ("monthly_policy_fee", 11),
        ("guarantee_premium_load", 1.0),
        ("guarantee_interest_rate", -1.0),
        ("prudent_margin_guarantee_lapse", -1.01),
    ],
)
def test_parameter_limits(book, name, value):
    path = book / "basis/product_parameters.csv"
    pl.read_csv(path).with_columns(
        pl.when(pl.col("parameter") == name).then(value).otherwise(pl.col("value")).alias("value")
    ).write_csv(path)
    with pytest.raises(InputError, match=name + ".*row 1"):
        check(book / "valuation.json")


def test_limit_at_later_age_in_risk_class(book):
    path = book / "basis/coi_rates_us_universal_life.csv"
    pl.read_csv(path).with_columns(
        pl.when((pl.col("age") == 43) & (pl.col("field") == "male_smoker"))
        .then(1.0)
        .otherwise(pl.col("value"))
        .alias("value")
    ).write_csv(path)
    with pytest.raises(InputError, match="insurance rate.*row 2"):
        check(book / "valuation.json")


def test_deterministic_always_counts(book):
    path = book / "reserves.json"
    update(
        path,
        US_Reserves=json.loads(path.read_text())["US_Reserves"]
        | {"Exclude_Deterministic_Reserve": True},
    )
    with pytest.raises(ConfigError, match="always needs.*Exclude_Deterministic_Reserve"):
        check(path)


def test_first_month_and_future_guarantee_balance(book):
    path = book / "valuation.json"
    policies(book, **{"Policy Start Date": "2026-12-01"})
    assert check(path).points.frame["Duration_in_Months"][1] == 1
    update(path, Valuation_Date="2026-11-30")
    with pytest.raises(InputError, match="guarantee account must start at zero.*row 2"):
        check(path)


def test_missing_valuation_rate(book):
    path = book / "basis/invented_us_valuation_rates.csv"
    pl.read_csv(path).with_columns(
        pl.when(pl.col("year") == 2024).then(0.0).otherwise(pl.col("value")).alias("value")
    ).write_csv(path)
    with pytest.raises(InputError, match="statutory rate.*row 2"):
        check(book / "valuation.json")


def test_month():
    a = Terms(1000.0, False, 1, 1, 10.0, 0.1, 1.01, np.array([0.12]))
    # 20 + 90 - 10 leaves 100. Insurance costs 9 or 10.
    assert close(a, 0, 20.0, 100.0) == pytest.approx(91 * 1.01)
    assert close(a._replace(increasing=True), 0, 20.0, 100.0) == pytest.approx(90 * 1.01)
    assert close(a, 1, -10.0, 0.0) == pytest.approx(-30 * 1.01)
    assert close(a, 1, 1200.0, 0.0) == pytest.approx(1190 * 1.01)


def test_first_year_can_determine_the_premium():
    # Insurance costs 10 a month in year one and nothing thereafter.
    terms = Terms(1000.0, True, 6, 6, 0.0, 0.2, 1.0, np.array([0.12] + [0.0] * 5))
    assert level_premium(terms) == 150.0
    assert need(terms, 0, 150.0) == 0.0
    assert need(terms, 0, 149.99) == pytest.approx(0.008)


@pytest.mark.parametrize(("increasing", "death"), [(False, 1000.0), (True, 1150.0)])
def test_final_month_death_and_maturity(increasing, death):
    # At month 71 the last fee leaves 150. Of the 89 survivors, one dies.
    a = Terms(1000.0, increasing, 6, 1, 10.0, 0.0, 1.0, np.zeros(6))
    q = np.array([0.0] * 5 + [0.12])
    result = reserve(a, a, q, 0.05, 0.04, 71, -5.0, 160.0, 0.0)
    discount = 1.04 ** (-1 / 12)
    expected = death * 0.12 * (1 - discount) / math.log1p(0.04) / 0.89
    expected += 150 * discount * 88 / 89
    assert result[1] == pytest.approx(expected, rel=1e-12)
    assert result[2:6] == (-0.5, 1.0, 0.01, 1.0)


def test_gap_before_the_last_premium():
    a = Terms(1000.0, False, 6, 6, 10.0, 0.0, 1.0, np.zeros(6))
    # At the first anniversary, 600 is needed without premiums, zero with them.
    values = reserve(a, a, np.zeros(6), 0.05, 0.04, 12, 300.0, 0.0, 0.0)
    assert values[2:9] == (0.5, 0.5, 0.0075, 1.0, 0.0, 600.0, 0.0)


@pytest.mark.parametrize("increasing", [True, False])
def test_least_amounts(increasing):
    terms = Terms(10000.0, increasing, 100, 30, 10.0, 0.08, 1.001, np.linspace(0.001, 0.04, 100))

    def lasts(start, balance, payment):
        for m in range(start, 1200):
            balance = close(terms, m, balance, payment)
            if balance < -1e-7:
                return False
        return True

    opening = need(terms, 19, 400.0)
    assert lasts(19, opening, 400.0)
    assert not lasts(19, opening - 0.01, 400.0)
    premium = level_premium(terms)
    assert lasts(0, 0.0, premium)
    assert not lasts(0, 0.0, premium - 0.01)
    stated = terms._replace(rates=np.zeros(100), load=0.0, growth=1.0)
    assert level_premium(stated) == 400.0


@pytest.mark.parametrize("d", [60, 66])
def test_last_year_on_and_between_anniversaries(d):
    # A single 720 payment at issue. The only deaths are in year six.
    a = Terms(10000.0, False, 6, 1, 10.0, 0.0, 1.0, np.zeros(6))
    q = np.array([0.0] * 5 + [0.12])
    full = (72 - d) * 10.0
    values = reserve(a, a, q, 0.05, 0.04, d, full / 2, full / 4, 0.1)

    def death(i):
        return 1200 * (1 - (1 + i) ** ((d - 72) / 12)) / math.log1p(i) / (1 - 0.01 * (d - 60))

    assert values[0] == pytest.approx(death(0.05) / 2, rel=1e-12)
    assert values[1] == pytest.approx(death(0.04) / 4, rel=1e-12)
    assert values[2:11] == pytest.approx((0.5, 1, 0.01, 0.25, full, full, full, 720, 720))
    assert values[11:13] == pytest.approx(((10000 - full / 4) * 0.01, full / 4 * 0.9))
    assert reserve(a, a, q, 0.05, 0.04, d, full, full, 0.0)[3:5] == (0.0, 0.005)


def test_allowance_and_remaining_premiums():
    a = Terms(10000.0, False, 6, 6, 10.0, 0.0, 1.0, np.zeros(6))
    # At year 3 less half a year, C is 1/a(1,6) + 1/a(2,6).
    factor = 0.99 / 1.04

    def annuity(n):
        return (1 - factor**n) / (1 - factor)

    remaining = annuity(3) * 0.99 / 1.04**0.5
    expense = 2 * remaining * (145 / annuity(6) + 12 * (1 / annuity(5) + 1 / annuity(4)))
    assert allowance(a, np.zeros(6), 0.04, 0.01, 30, 120.0, 240 * annuity(6)) == pytest.approx(
        (expense, 240 * remaining, 2.0), rel=1e-12
    )


def test_floors_and_expired_guarantee():
    a = Terms(10000.0, True, 7, 1, 10.0, 0.0, 1.0, np.zeros(7))
    g = a._replace(years=6)
    result = reserve(g, a, np.full(7, 0.12), 0.05, 0.04, 73, 1000.0, 0.0, 0.0)
    assert result[0] == 0 and result[1] == 0 and result[-1] == 10000 * 0.12 / 12
    result = reserve(g, a, np.zeros(7), 0.05, 0.04, 73, 1000.0, 200.0, 0.1)
    assert result[-1] == 180.0
    assert result[16] == pytest.approx(90 / 1.04 ** (11 / 12))


def test_empty_account_grace_expiry_and_opening_output(book):
    # 71 months elapsed. One more protected month, then grace even with money left.
    policies(
        book,
        **{
            "Policy Start Date": "2021-02-01",
            "Guarantee Term (Years)": 6,
            "Smoking Status": "NS",
            "Guarantee Account": 1000.0,
            "Guarantee Monthly Charge": 10.0,
        },
    )
    path = book / "valuation.json"
    update(path, Output_seriatim_cf_flag=1)
    run(path)
    output = book / "output/valuation"
    detail = pl.read_csv(output / f"{CODE}_Base_output.csv").filter(
        pl.col("Policy_Number") == "UL1"
    )
    assert detail["CONTRACT_GUARANTEE_ACCOUNT"][1] == 990
    assert detail["CONTRACT_GUARANTEE_HOLDS"][1:4].to_list() == [1, 0, 0]
    assert detail["CONTRACT_WAIVED_CHARGES"][1] > 0
    assert detail["CONTRACT_GRACE_MONTHS"][1:4].to_list() == [0, 1, 2]
    for basis, rate in (("BE", 0.012), ("RESERVING", 0.012 * 0.8)):
        deaths = detail[f"DECREMENTS_DEATHS_{basis}"][1]
        assert detail[f"DECREMENTS_GUARANTEE_LAPSES_{basis}"][1] == pytest.approx(
            (1 - deaths) * (1 - (1 - rate) ** (1 / 12))
        )
        assert detail[f"DECREMENTS_ORDINARY_LAPSES_{basis}"][2] > 0
        assert detail[f"DECREMENTS_DEPLETION_LAPSES_{basis}"][3] > 0
    totals = pl.read_csv(output / f"{CODE}_Base_aggregate_output.csv")
    policies_out = pl.read_csv(output / f"{CODE}_Base_seriatim_output.csv")
    assert totals[TOTAL][0] == pytest.approx(policies_out["NPR"].sum())
    assert detail[TOTAL][0] == policies_out["NPR"][1]
    assert totals[TOTAL][1:].null_count() == totals.height - 1
    assert detail[TOTAL][1:].null_count() == detail.height - 1


def test_losing_and_recovering_protection(book):
    # Two months before the next premium. A small deficit is ignored only in month one.
    policies(
        book,
        **{
            "Policy Start Date": "2024-03-01",
            "Smoking Status": "NS",
            "Premium Pattern": 0,
            "Premium Frequency": 1,
            "Planned Premium": 100.0,
            "Guarantee Account": 9.996,
            "Guarantee Monthly Charge": 10.0,
        },
    )
    path = book / "valuation.json"
    update(path, Output_seriatim_cf_flag=1)
    run(path)
    data = pl.read_csv(book / f"output/valuation/{CODE}_Base_output.csv").filter(
        pl.col("Policy_Number") == "UL1"
    )
    assert data["CONTRACT_GUARANTEE_ACCOUNT"][1:4].to_list() == pytest.approx(
        [-0.004, -10.004, 79.996]
    )
    assert data["CONTRACT_GUARANTEE_HOLDS"][1:4].to_list() == [1, 0, 1]
    assert data["CONTRACT_GRACE_MONTHS"][1:4].to_list() == [0, 1, 0]


def test_scenario_credit_and_both_cashflows(book):
    # A small positive account runs out earlier on the low path.
    policies(
        book,
        **{"Account Value": 500.0, "Guarantee Account": -1000.0, "Minimum Credited Rate": 0.01},
    )
    report = check(book / "reserves.json")
    growth = np.broadcast_to(
        np.array([[1.0], [1.12 ** (1 / 12)]]), (2, 12 * report.config.projection_term)
    )
    kernel = reserve_kernel(UsUniversalLife, "cpu", "credited_rate").load()
    credits = projection(
        report, kernel, report.points.frame.slice(1, 1), 2, ("credited_rate",), roi=growth - 1
    ).aggregate
    assert credits[:, 0, 1] == pytest.approx([0.01, 0.105], rel=1e-12)
    flows = UniversalProjection(report)(growth)
    for array in (flows.start, flows.end, flows.benefits):
        assert not np.allclose(array[0], array[1])


def test_one_projection_per_block_with_alternative_spread(book, monkeypatch):
    calls = []
    original = UniversalProjection.__call__

    def counted(self, grown):
        calls.append(len(grown))
        return original(self, grown)

    monkeypatch.setattr(UniversalProjection, "__call__", counted)
    run(book / "reserves.json")
    assert calls[0] == 16 and sum(calls[1:]) == 100 and max(calls) < 100


def test_year_of_last_payment_depends_on_the_scenario():
    end = np.zeros((2, 36))
    end[:, 11] = 100
    end[1, 35] = 10
    grown = np.ones_like(end)
    grown[:, 12] = 1.1
    flows = Cashflows(np.zeros_like(end), end, end)
    ends = year_ends(flows, grown, np.zeros_like(end))
    assert ends.reserves(0.0) == pytest.approx([100, 120], rel=1e-12)


def test_approved_run_threads_and_batches(book):
    path = book / "reserves.json"
    old = numba.get_num_threads()
    results = []
    try:
        for threads, batch in ((1, 2), (4, 8)):
            numba.set_num_threads(threads)
            update(path, Batch_Size=batch)
            approved = resolve_scope(path).digest
            output = book / f"run{threads}"
            run(path, output=output, expected_scope=approved)
            results.append({p.name: p.read_bytes() for p in output.glob("*.csv")})
    finally:
        numba.set_num_threads(old)
    assert "us_reserves.csv" in results[0] and results[0] == results[1]
    scenario = book / "us_scenarios.csv"
    pl.read_csv(scenario).with_columns(
        pl.col("US Treasury 10 Year Yield - Coupon") * 0.9
    ).write_csv(scenario)
    assert resolve_scope(path).digest != approved


def test_derived_product(book, monkeypatch):
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", str(book / "extensions.json"))
    package = new_package(book, "own", CODE)
    path = book / "reserves.json"
    update(path, Products_to_run=["OWN"])
    with on_trial(read_package(package)) as factory:
        assert factory.made_from == CODE
        run(path)
    assert (book / "output/reserves/OWN_reserve_by_policy.csv").is_file()
