"""Who pays for the first reserve, worked by hand for one Term policy.

A man of 45 who does not smoke is insured for 50,000 for one year. The cover is below the
retention, so nothing is ceded. The prudent basis adds 12% to the death rate and earns 3.2%. The
expected return is 4% and the market curve 3.8%.
"""

import polars as pl
import pytest

from avk.api import run

from .book import Book

KEPT = (1 - 0.015) * (1 - 0.20)  # after the transfer and then the tax
CLAIM = 50_000 * (1 + 0.0075 / 100)  # the cover and the cost of settling it


def monthly(rate: float) -> float:
    return (1 + rate) ** (1 / 12) - 1


@pytest.fixture
def one_policy(tmp_path):
    """The figures of the policy by row, and its best-estimate and prudent monthly death rates."""
    book = Book(tmp_path, "TERM", 1)
    table = pl.read_csv(book.basis / "mortality.csv")
    rate = table.filter(pl.col("age") == 45, pl.col("field") == "male")["value"].item()

    def value(start: str, premium: float) -> tuple[pl.DataFrame, float, float]:
        given = {
            "Policy Start Date": start,
            "Policy Term (Years)": 1,
            "Premium Payment Term": 1,
            "Age at Policy Start": 45,
            "Sum Assured": 50_000.0,
            "Premium Amount": premium,
            "Premium Frequency": 1,
            "Gender": "M",
            "Smoking Status": "NS",
        }
        path = tmp_path / "policies.csv"
        columns = [pl.lit(new).alias(name) for name, new in given.items()]
        pl.read_csv(path).with_columns(columns).write_csv(path)
        config = book.config("valuation") | {"Output_seriatim_cf_flag": 1}
        files = run(book.write("valuation", config)).files
        table = next(f for f in files if str(f).endswith("TERM_Base_output.csv"))
        found = pl.read_csv(table, infer_schema_length=None)
        found.columns = [name.upper() for name in found.columns]
        return found, -monthly(-rate), -monthly(-1.12 * rate)

    return value


def test_a_policy_in_force_brings_its_reserve(one_policy):
    """Started on 1 March 2025, premium paid, two months left."""
    found, death, prudent = one_policy("2025-03-01", 300.0)
    v = 1 / (1 + monthly(0.032))
    last = prudent * CLAIM * v
    opening = (prudent * CLAIM + (1 - prudent) * last) * v
    closing = last * (1 - death)
    profits = {}
    for curve, rate in (("return", monthly(0.04)), ("market", monthly(0.038))):
        first = opening * (1 + rate) - death * CLAIM - closing
        second = closing * (1 + rate) - (1 - death) * death * CLAIM
        profits[curve] = [first * KEPT, second * KEPT]
    assert (opening, *profits["return"]) == pytest.approx((8.0078, 0.3436, 0.3415), abs=5e-5)
    assert found["CASHFLOWS_BE_RESERVES_BE"][:3].to_list() == pytest.approx([opening, closing, 0])
    assert found["CASHFLOWS_NET_PROFIT_BEFORE_SM_BE"][:3].to_list() == pytest.approx(
        [0, *profits["return"]]
    )
    first, second = profits["market"]
    value = first / (1 + monthly(0.038)) + second / (1 + monthly(0.038)) ** 2
    assert found["MCEV_PVFP_BE"][0] == pytest.approx(value)


def test_a_policy_that_starts_later_pays_for_its_first_reserve(tmp_path, one_policy):
    """It starts on 1 February 2026, and its premium of 12 is too low for the cover."""
    costs = {"commissions_term": pl.lit(True), "expenses_term": pl.col("field").ne("sa")}
    for name, cost in costs.items():
        path = tmp_path / "basis" / f"{name}.csv"
        nothing = pl.when(cost).then(0.0).otherwise(pl.col("value")).alias("value")
        pl.read_csv(path).with_columns(nothing).write_csv(path)
    found, _, prudent = one_policy("2026-02-01", 12.0)
    v = 1 / (1 + monthly(0.032))
    claim = 50_000  # no cost but the claims
    # Twelve months of claims, each a month's end after the one before, less the premium.
    claims = sum(prudent * claim * (1 - prudent) ** k * v ** (k + 1) for k in range(12))
    reserve = claims - 12
    assert reserve == pytest.approx(35.40, abs=0.005)
    assert found["CASHFLOWS_BE_RESERVES_BE"][:2].to_list() == pytest.approx([0, reserve])
    # Nothing else happens in January, so the month shows the cost of the reserve and no more.
    assert found["CASHFLOWS_PROFIT_BEFORE_TAX_BE"][1] == pytest.approx(-reserve)
    assert found["CASHFLOWS_INTEREST_ON_RESERVES_BE"][1] == 0


@pytest.mark.parametrize(
    "code",
    [
        "TERM",
        "CREDIT_LIFE",
        "ACCIDENTAL_DEATH_RIDER",
        "CRITICAL_ILLNESS_RIDER",
        "DISABILITY_RIDER",
    ],
)
def test_an_ifrs_17_run_shows_the_same_profit_and_value(tmp_path, code):
    book = Book(tmp_path, code, 12)
    tables = []
    for name in ("valuation", "measurement"):
        files = run(book.write(name, book.config(name))).files
        table = next(f for f in files if str(f).endswith(f"{code}_Base_aggregate_output.csv"))
        tables.append(pl.read_csv(table, infer_schema_length=None))
    valuation, measured = tables
    opening = [n for n in valuation.columns if "DISCOUNTED_CF_WITH_REINS" in n.upper()]
    opening += [n for n in valuation.columns if "NET_RESERVE_PP" in n.upper()]
    shared = [n for n in valuation.columns if n in measured.columns and n not in opening]
    assert any("PVFP" in name.upper() for name in shared)
    assert valuation.select(shared).equals(measured.select(shared), null_equal=True)
    # The net reserve itself still shows as zero at the valuation instant of an IFRS 17 run.
    assert measured[opening[-1]][0] == 0 < valuation[opening[-1]][0]
