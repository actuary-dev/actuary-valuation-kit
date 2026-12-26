"""Term cash flows, reserves, tax, capital and value against the independent calculator."""

from pathlib import Path

import polars as pl
import pytest

from avk.api import run

from . import shareholder, term
from .book import MONTHS, OPENING, Book, agree

LIVES = {
    "LIVES_SO_BEGIN": "begin",
    "DEATHS": "deaths",
    "LAPSES": "lapses",
    "MATURITIES": "maturities",
    "LIVES_SO_END": "end",
}
FLOWS = {
    "PREMIUMS": "premiums",
    "COMMISSIONS": "commission",
    "INITIAL_EXPENSE": "initial",
    "RENEWAL_EXPENSES": "renewal",
    "CLAIM_EXPENSES": "settling",
    "DEATH_BENEFITS": "claims",
}
CEDED = {
    "REINS_SUM_ASSURED": "ceded_cover",
    "REINS_PREMIUMS": "ri_premiums",
    "REINS_RECOVERIES": "ri_recoveries",
}

# Profit and capital at the expected return, then the value on the market curve.
BOOK = {
    "BE_RESERVES": "reserve",
    "GROSS_SAR": "gross_risk",
    "NET_SAR": "net_risk",
    "PART1_SM": "reserve_part",
    "PART2_SM": "risk_part",
    "REQUIRED_SOLVENCY_CAPITAL": "capital",
    "BE_INTEREST_ON_CASHFLOWS": "interest",
    "BE_NET_CF": "income",
    "INCREASE_IN_RESERVES": "reserve_up",
    "INTEREST_ON_RESERVES": "reserve_interest",
    "PROFIT_BEFORE_TAX": "gross_profit",
    "PROFIT_TRANSFER": "transfer",
    "TAX": "tax",
    "NET_PROFIT_BEFORE_SM": "profit",
    "INCREASE_IN_SOLVENCY_CAPITAL": "capital_up",
    "INTEREST_ON_SOLVENCY_CAPITAL": "capital_interest",
    "COST_OF_CAPITAL": "capital_cost",
}
MARKET = {
    "INTEREST_ON_CASHFLOWS": "interest",
    "NET_CF": "income",
    "INTEREST_ON_RESERVE": "reserve_interest",
    "PROFIT_BEFORE_TAX": "gross_profit",
    "PROFIT_TRANSFER": "transfer",
    "TAX": "tax",
    "NET_PROFIT": "profit",
    "INTEREST_ON_SM": "capital_interest",
    "COC": "capital_cost",
    "PVFP": "future_profit",
    "PV_PREMIUM": "future_premium",
    "BEL": "best_estimate",
    "FCC": "friction",
}

SHOCKS: dict[str, tuple[dict[str, dict[str, float]], term.Shocks]] = {
    "deaths up": (
        {"mortality": {"Additive": 0.0005, "Multiplicative": 1.15}},
        term.Shocks(mortality=term.Shock(0.0005, 1.15)),
    ),
    "lapses down": (
        {"lapse": {"Multiplicative": 0.5}},
        term.Shocks(lapse=term.Shock(multiply=0.5)),
    ),
    "expenses up in the second year": (
        {"expense": {"Multiplicative": 1.3, "Start_Month": 13, "End_Month": 24}},
        term.Shocks(expense=term.Shock(multiply=1.3, first=13, last=24)),
    ),
    "inflation up": (
        {"inflation": {"Additive": 0.01}},
        term.Shocks(inflation=term.Shock(add=0.01)),
    ),
}


def monthly_figures(folder: Path, tables: term.Tables, shocks: term.Shocks) -> pl.DataFrame:
    """The published columns of every policy, from the independent calculator."""
    rows = []
    for p in term.Policy.read_all(folder / "policies.csv", OPENING):
        prudent = term.reserves(p, tables, MONTHS, shocks)
        best = term.project(p, tables, MONTHS, shocks)
        data = {"Policy_Number": [p.number] * MONTHS, "Projection_Step": list(range(MONTHS))}
        for suffix, prefix, v in (
            ("RESERVING", "CASHFLOWS_", prudent),
            ("BE", "CASHFLOWS_BE_", best),
        ):
            data |= {f"DECREMENTS_{n}_{suffix}": v[name] for n, name in LIVES.items()}
            data |= {f"{prefix}{n}_{suffix}": v[name] for n, name in FLOWS.items()}
            data |= {f"CASHFLOWS_{n}_{suffix}": v[name] for n, name in CEDED.items()}
        # The gross reserve is left blank at the valuation date itself, the net reserve is not.
        data["CASHFLOWS_GROSS_RESERVE_PP_RESERVING"] = [0.0, *prudent["gross_reserve"][1:]]
        data["CASHFLOWS_NET_RESERVE_PP_RESERVING"] = prudent["net_reserve"]
        data["CASHFLOWS_NET_CASHFLOWS_RESERVING"] = prudent["net_outgo"]
        book, market = shareholder.value(p, tables, MONTHS, shocks)
        data |= {f"CASHFLOWS_{n}_BE": book[name] for n, name in BOOK.items()}
        data |= {f"MCEV_{n}_BE": market[name] for n, name in MARKET.items()}
        rows.append(pl.DataFrame(data))
    return pl.concat(rows)


def published(files: list[Path], case: str) -> pl.DataFrame:
    """The monthly policy table of the base or of a named case."""
    found = next(f for f in map(Path, files) if f.name == f"TERM_{case}_output.csv")
    return pl.read_csv(found, infer_schema_length=None)


def test_monthly_figures_of_each_policy_on_both_bases(tmp_path):
    book = Book(tmp_path, "TERM", 16)
    config = book.config("valuation") | {"Output_seriatim_cf_flag": 1}
    files = run(book.write("valuation", config)).files
    expected = monthly_figures(tmp_path, term.Tables(book.basis), term.NO_SHOCKS)
    agree(tmp_path, published(files, "Base"), expected, ("Policy_Number", "Projection_Step"))


@pytest.mark.parametrize("name", SHOCKS)
def test_monthly_figures_of_a_case(tmp_path, name):
    book = Book(tmp_path, "TERM", 16)
    settings, shocks = SHOCKS[name]
    case = {"Name": "shocked", "Shocks": settings}
    config = book.config("valuation") | {"Output_seriatim_cf_flag": 1, "Cases": [case]}
    files = run(book.write("cases", config)).files
    expected = monthly_figures(tmp_path, term.Tables(book.basis), shocks)
    assert not published(files, "Base").equals(published(files, "shocked"))
    agree(tmp_path, published(files, "shocked"), expected, ("Policy_Number", "Projection_Step"))
