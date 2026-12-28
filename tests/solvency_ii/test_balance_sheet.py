"""Section 5 against the page's independent balance and movement calculations."""

from math import fsum

import polars as pl
import pytest
import second_calculation
from balance_reference import (
    DEFAULT,
    PRODUCTS,
    STEP_NAMES,
    items,
    reference_movement,
    reference_sheet,
)
from conftest import edit, without_decrements
from test_requirement import assets as assets

from avk.api import ConfigError, check, run
from avk.outputs.names import SOLVENCY_BALANCE, SOLVENCY_MOVEMENT
from avk.runs.estimates import workload
from avk.runs.readiness import run_kernels


def compare(actual, expected, scale):
    assert actual.keys() == expected.keys()
    for item, value in expected.items():
        floor = 1.0 if item.endswith("_ratio") else scale
        assert abs(actual[item] - value) <= 1e-6 * abs(value) + 1e-8 * floor, (
            item,
            actual[item],
            value,
        )


@pytest.mark.parametrize("old", [True, False])
def test_every_balance_line(balance_book, curve, assets, tmp_path, old):
    version = "before_2027" if old else "from_2027"
    rates = pl.read_csv(curve)
    margin = tmp_path / "capital.csv"
    margin.write_text("year,capital\n0,10000\n1,8000\n", encoding="utf-8")
    debt, dta, dtl = (190000, 70000, 25000), 3000 if old else 0, 0 if old else 1500
    path, books = balance_book(
        "sheet",
        PRODUCTS,
        Rule_Version=version,
        Reinsurer_Default_Probability=DEFAULT,
        Risk_Margin_Capital=str(margin),
        Capital={
            "Assets": str(assets),
            "Net_Deferred_Tax_Liability": dtl,
            "Minimum_Capital_Floor": 1000,
        },
        Balance_Sheet={
            "Other_Assets": 250000,
            "Other_Liabilities": 9000,
            "Net_Deferred_Tax_Asset": dta,
            "Own_Shares": 200,
            "Foreseeable_Dividends": 600,
            **{f"Subordinated_Tier_{n}": amount for n, amount in enumerate(debt, 1)},
        },
        **({"Volatility_Adjustment": "published"} if old else {}),
    )
    run(path)
    used = rates["rate_with_adjustment" if old else "rate"].to_numpy()
    rm = second_calculation.risk_margin([10000, 8000], rates["rate"].to_list(), version)
    expected = reference_sheet(
        path, books, used, assets, (rm, dtl), (dta, 250000, 9000, debt, 200, 600)
    )
    compare(
        {i: a for (p, i), a in items(path, SOLVENCY_BALANCE).items() if p == "All"},
        expected,
        expected["total_assets"],
    )


def test_movement(balance_book, curve, assets, tmp_path):
    fresh = tmp_path / "fresh.csv"
    rates = pl.read_csv(curve)
    rates.with_columns(pl.col("rate") + 0.003).write_csv(fresh)
    settings = {"Capital": {"Assets": str(assets)}, "Reinsurer_Default_Probability": DEFAULT}
    before, old = balance_book(
        "before", PRODUCTS, slice_=slice(1, 8), roll=True, Balance_Sheet={}, **settings
    )
    after, new = balance_book(
        "after",
        PRODUCTS,
        "2026-12-31",
        slice(0, 7),
        roll=True,
        Curve={"Path": str(fresh)},
        Balance_Sheet={"Opening_Run": before.name, "Other_Assets": 500},
        **settings,
    )
    assert workload(check(after)).policies == 2 * 7 * 3
    run(before)
    run(after)
    assert {k.code for k in run_kernels(after)} == {
        *PRODUCTS,
        *(f"Opening_Run/{p}" for p in PRODUCTS),
    }
    actual = items(after, SOLVENCY_MOVEMENT)
    sheets = [
        {
            **{i: a for (_, i), a in items(path, SOLVENCY_BALANCE).items()},
            "default_adjustment": items(path, "solvency_ii_technical_provisions")[
                "All", "default_adjustment"
            ],
        }
        for path in (before, after)
    ]
    scale = max(s["total_assets"] for s in sheets)
    whole = reference_movement(
        old,
        new,
        rates["rate"].to_numpy(),
        pl.read_csv(fresh)["rate"].to_numpy(),
        actual,
        sheets,
        compare,
        scale,
    )
    names = (
        "opening_own_funds",
        *STEP_NAMES,
        "default_adjustment",
        "risk_margin",
        "assets",
        "tax_debt_and_other",
        "closing_own_funds",
    )
    compare(
        {i: v for (p, i), v in actual.items() if p == "All"},
        dict(zip(names, (v for _, v in whole), strict=True)),
        scale,
    )
    assert (
        abs(
            fsum(actual["All", i] for i in names[1:-1])
            - (actual["All", names[-1]] - actual["All", names[0]])
        )
        <= 1e-9 * scale
    )


def test_products_and_batch_order(balance_book):
    before, _ = balance_book("old", PRODUCTS[:2], roll=True, Capital={}, Balance_Sheet={})
    after, _ = balance_book(
        "today",
        PRODUCTS[1:],
        "2026-12-31",
        roll=True,
        Capital={},
        Balance_Sheet={"Opening_Run": before.name},
    )
    run(after)
    actual = items(after, SOLVENCY_MOVEMENT)
    assert actual["TERM", "new_policies"] == 0
    for item in (
        "expected_interest",
        "expected_cashflows",
        "change_of_curve",
        "experience_and_basis",
    ):
        assert actual["PARTICIPATING", item] == 0
    edit(after, Products_to_run=list(reversed(PRODUCTS[1:])), Batch_Size=7)
    edit(before, Products_to_run=list(reversed(PRODUCTS[:2])), Batch_Size=7)
    sheet = items(after, SOLVENCY_BALANCE)
    run(after)
    assert actual == items(after, SOLVENCY_MOVEMENT)
    assert sheet == items(after, SOLVENCY_BALANCE)


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("missing", "gone.json.*missing.*Supply"),
        ("type", "Valuation.*Supply a SolvencyII"),
        ("blocks", "Capital missing and Balance_Sheet missing.*Supply both"),
        ("no_sheet", "Capital set and Balance_Sheet missing.*Supply both"),
        ("earlier_capital", "Balance_Sheet is set and Capital is missing.*Supply a Capital block"),
        ("currency", "USD.*Supply an opening run in INR"),
        ("day", "2025-12-30.*2026-12-31.*whole number of months"),
        ("later", "2027-12-31.*2026-12-31.*earlier date"),
        ("term", "12 months.*12 months apart.*Extend"),
        ("curve", "short.csv.*provides 360 months.*needs 371.*Supply more maturities"),
        ("capital", "Balance_Sheet is set and Capital is missing.*Supply a Capital block"),
    ],
)
def test_check_refuses(opening_fault, fault, message):
    with pytest.raises(ConfigError, match=message) as error:
        check(opening_fault(fault))
    assert ("Balance_Sheet" if fault == "capital" else "Opening_Run") in str(error.value)


def test_same_curve_and_basis(balance_book, tmp_path):
    flat = tmp_path / "flat.csv"
    pl.DataFrame(
        {"maturity": range(1, 41), "rate": 0.0, "rate_up": 0.01, "rate_down": 0.0}
    ).write_csv(flat)
    settings = {"Capital": {}, "Curve": {"Path": str(flat)}}
    before, _ = balance_book(
        "still", PRODUCTS, slice_=slice(0, 3), roll=True, Balance_Sheet={}, **settings
    )
    after, _ = balance_book(
        "month",
        PRODUCTS,
        "2026-01-31",
        slice(0, 3),
        roll=True,
        Balance_Sheet={"Opening_Run": before.name},
        **settings,
    )
    without_decrements(before, after, tmp_path)
    run(after)
    actual = items(after, SOLVENCY_MOVEMENT)
    tolerance = 1e-9 * items(after, SOLVENCY_BALANCE)["All", "total_assets"]
    for product in PRODUCTS:
        for step in ("change_of_curve", "new_policies"):
            assert abs(actual[product, step]) <= tolerance
    assert abs(actual["TERM", "experience_and_basis"]) <= tolerance
    # Fund holdings and participating asset shares/bonuses are supplied anew at each date.
    for product in PRODUCTS[1:]:
        assert abs(actual[product, "experience_and_basis"]) > tolerance
