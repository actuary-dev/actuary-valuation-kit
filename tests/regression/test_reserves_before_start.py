"""A policy that starts after the valuation date holds no premium reserve or surrender value
before its first premium, and pays nothing to those who leave.

Hand calculation: valuation 31 December 2025, start 1 April 2026, so steps 1 to 3 are before
the start. The policy receives nothing and pays nothing in these months.
"""

import json
from pathlib import Path

import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate

BEFORE = slice(1, 4)


def _results(folder: Path, product: str, zero: tuple[str, ...], **fields: object) -> pl.DataFrame:
    """The base results of one policy, without the decrements in the tables of `zero`."""
    path = generate(folder, product, 1, 209)
    settings = json.loads(path.read_text()) | {"Projection_Term": 3}
    path.write_text(json.dumps(settings))
    for name in zero:
        table = settings["Inputs"]["Replace"][name]["Path"]
        pl.read_csv(table).with_columns(pl.lit(0.0).alias("value")).write_csv(table)
    book = folder / "policies.csv"
    pl.read_csv(book).with_columns(pl.lit(v).alias(k) for k, v in fields.items()).write_csv(book)
    run(path)
    return pl.read_csv(folder / f"output/valuation/{product}_Base_aggregate_output.csv")


@pytest.mark.parametrize(
    "product", ["ACCIDENTAL_DEATH_RIDER", "CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER"]
)
def test_a_rider_holds_no_unearned_premium_before_its_first_instalment(product, tmp_path):
    """120 a year in one instalment, no deaths, claims or lapses: nothing else to reserve.

    At the end of month 1, the unearned part is (12 - 1 + 0.5) / 12 of 120, which is 115."""
    fields = {
        "Policy Start Date": "2026-04-01",
        "Policy Term (Years)": 2,
        "Premium Payment Term": 2,
        "Rider Premium": 120.0,
        "Premium Frequency": 1,
    }
    zero = ("mortality", "morbidity", "lapse_rates_term")
    found = _results(tmp_path, product, zero, **fields)
    unearned = found["CASHFLOWS_UPR_RESERVING"]
    assert unearned[BEFORE].to_list() == [0.0] * 3
    assert found["CASHFLOWS_GROSS_RESERVE_PP_RESERVING"][BEFORE].to_list() == [0.0] * 3
    assert unearned[4] == pytest.approx(115.0)


def test_credit_life_has_no_surrender_value_before_the_premium(tmp_path):
    """A level loan of 10,000 over a year for a premium of 1,200: after one month the value is
    0.5 x 1,200 x 11 / 12 = 550."""
    fields = {
        "Policy start date": "2026-04-01",
        "Policy Term (Years)": 1,
        "Loan Amount": 10_000.0,
        "EMI amount": 0.0,
        "Interest Rate": 0.0,
        "Premium": 1_200.0,
        "Reducing SA": 0,
    }
    found = _results(tmp_path, "CREDIT_LIFE", (), **fields)
    assert found["DECREMENTS_LAPSES_RESERVING"][BEFORE].min() > 0  # they may leave, for nothing
    for name in ("CASHFLOWS_PREMIUMS_RESERVING", "CASHFLOWS_SURRENDER_BENEFITS_RESERVING"):
        assert found[name][BEFORE].to_list() == [0.0] * 3
        assert found[name][4] > 0
    assert found["CASHFLOWS_SV_RESERVING"][BEFORE].to_list() == [0.0] * 3
    assert found["CASHFLOWS_GROSS_RESERVE_PP_RESERVING"][BEFORE].to_list() == [0.0] * 3
    assert found["CASHFLOWS_BE_SURRENDER_BENEFITS_BE"][BEFORE].to_list() == [0.0] * 3
    lapses = found["DECREMENTS_LAPSES_RESERVING"][4]
    assert found["CASHFLOWS_SURRENDER_BENEFITS_RESERVING"][4] == pytest.approx(550.0 * lapses)
