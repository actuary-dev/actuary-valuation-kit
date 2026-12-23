"""Term cash flows, cessions and reserves on both bases against the independent calculator."""

from pathlib import Path

import polars as pl

from avk.api import run

from . import term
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


def test_monthly_figures_of_each_policy_on_both_bases(tmp_path):
    book = Book(tmp_path, "TERM", 16)
    config = book.config("valuation") | {"Output_seriatim_cf_flag": 1}
    files = run(book.write("valuation", config)).files
    actual = pl.read_csv(
        next(f for f in files if Path(f).name == "TERM_Base_output.csv"), infer_schema_length=None
    )
    tables, rows = term.Tables(book.basis), []
    for p in term.Policy.read_all(tmp_path / "policies.csv", OPENING):
        prudent = term.reserves(p, tables, MONTHS)
        best = term.project(p, tables, MONTHS)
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
        rows.append(pl.DataFrame(data))
    agree(tmp_path, actual, pl.concat(rows), ("Policy_Number", "Projection_Step"))
