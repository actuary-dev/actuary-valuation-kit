"""Stress capital against the independent calculator, for the five protection products."""

import shutil
from pathlib import Path

import polars as pl
import pytest

from avk.api import run

from . import gmm
from .book import CODES, MONTHS, OPENING, Book, agree
from .term import Shock, Shocks

TERM_SHOCKS = {
    "mortality": Shocks(mortality=Shock(multiply=1.15)),
    "lapse up": Shocks(lapse=Shock(multiply=1.5)),
    "lapse down": Shocks(lapse=Shock(multiply=0.5, largest_fall=0.02)),
    "expense": Shocks(expense=Shock(multiply=1.1), inflation=Shock(add=0.01)),
    "life catastrophe": Shocks(mortality=Shock(add=0.0015, first=1, last=12)),
}
# The other calculators know no shocks: the change is written into the tables they read.
RATES = {
    "CREDIT_LIFE": {
        "mortality": ("mortality", "reinsurance_mortality_credit_life"),
        "lapse": ("lapse_rates_credit_life",),
        "expense": ("expenses_credit_life",),
    },
    "RIDER": {
        "mortality": ("mortality",),
        "morbidity": ("morbidity", "reinsurance_morbidity"),
        "lapse": ("lapse_rates_term",),
        "expense": ("expenses_rider",),
    },
}
HEADER = "risk,target,method,additive,multiplier,start_month,end_month,maximum_decrease,factor"
LASTING = """
mortality,mortality,revaluation,0,1.15,0,0,1,0
lapse up,lapse,revaluation,0,1.5,0,0,1,0
lapse down,lapse,revaluation,0,0.5,0,0,0.02,0
mass lapse,none,mass_lapse,0,1,0,0,1,0.4
expense,expense,revaluation,0,1.1,0,0,1,0
expense,inflation,revaluation,0.01,1,0,0,1,0
"""
CATASTROPHE = {
    "TERM": "life catastrophe,mortality,revaluation,0.0015,1,1,12,1,0\n",
    "OTHER": "life catastrophe,none,catastrophe,0,1,0,0,1,0.0015\n",
}
MORBIDITY = "morbidity,morbidity,revaluation,0,1.25,0,0,1,0\n"
CAPITAL = ("DIVERSIFIED", "COMBINED")


def shocked(book: Book, risk: str) -> Path:
    """A copy of the basis with one lasting stress written into its tables."""
    target = book.folder / risk.replace(" ", "_")
    if target.exists():
        return target
    shutil.copytree(book.basis, target)
    names = RATES.get(book.code, RATES["RIDER"])
    factor = {"mortality": 1.15, "morbidity": 1.25, "lapse up": 1.5, "expense": 1.1}.get(risk)
    for name in names[risk.split()[0]]:
        frame = pl.read_csv(target / f"{name}.csv")
        value = pl.col("value")
        moved = value * factor if factor else pl.max_horizontal(value * 0.5, value - 0.02)
        if name.startswith("expenses"):  # not the limits of its bands
            moved = pl.when(pl.col("field") == "sa").then(value).otherwise(moved)
        frame.with_columns(moved.alias("value")).write_csv(target / f"{name}.csv")
    if risk == "expense":
        path = target / "product_parameters.csv"
        rows = (pl.col("product") == book.code) & (pl.col("parameter") == "Inflation")
        pl.read_csv(path).with_columns(
            pl.when(rows).then(pl.col("value") + 0.01).otherwise(pl.col("value")).alias("value")
        ).write_csv(path)
    return target


def expected_risks(book: Book) -> tuple[dict[str, dict[str, list[float]]], dict[str, gmm.Columns]]:
    """Capital by policy and risk, and each policy's own projection."""
    policies = book.project(OPENING)
    base = {n: p.values for n, p in policies.items()}
    if book.code == "TERM":
        stressed = {r: book.project(OPENING, shocks=s) for r, s in TERM_SHOCKS.items()}
    else:
        risks = ["mortality", "lapse up", "lapse down", "expense"]
        risks += ["morbidity"] if book.code != "CREDIT_LIFE" else []
        stressed = {r: book.project(OPENING, basis=shocked(book, r)) for r in risks}
    result = {}
    for number, v in base.items():
        v.setdefault("covered", v["end"])
        surrender = v.get("surrender_value", [0.0] * MONTHS)
        own = {
            risk: gmm.revalued(v, changed[number].values, "covered")
            for risk, changed in stressed.items()
        }
        own["mass lapse"] = gmm.at_once(v, surrender.__getitem__, 0.4, "covered")
        if book.code != "TERM":
            kept = gmm.less(v["cover"], v["ceded_cover"])
            # A policy counts from the month end before its cover starts.
            start = policies[number].start
            first = (start.year - OPENING.year) * 12 + start.month - OPENING.month - 1
            deaths = gmm.at_once(v, kept.__getitem__, 0.0015, "covered")
            own["life catastrophe"] = [x if t >= first else 0.0 for t, x in enumerate(deaths)]
        lapses = (own["lapse up"], own["lapse down"], own["mass lapse"])
        own["lapse"] = [max(row) for row in zip(*lapses, strict=True)]
        result[number] = own
    return result, base


def last_year(premiums: list[float]) -> list[float]:
    return [sum(premiums[max(t - 11, 0) : t + 1]) for t in range(len(premiums))]


@pytest.mark.parametrize("code", CODES)
def test_capital_of_each_policy_and_of_the_book(tmp_path, code):
    book = Book(tmp_path, code)
    rider = code.endswith("_RIDER")
    lines = LASTING + CATASTROPHE.get(code, CATASTROPHE["OTHER"]) + (MORBIDITY if rider else "")
    (tmp_path / "stresses.csv").write_text(HEADER + lines)
    labels = ["mortality", "expense", "lapse", "life catastrophe"] + ["morbidity"] * rider
    correlation = {
        a: {b: 1.0 if a == b else 0.0 if {a, b} == {"mortality", "lapse"} else 0.25 for b in labels}
        for a in labels
    }
    pl.DataFrame(
        [(a, b, value) for a, row in correlation.items() for b, value in row.items()],
        schema=["risk", "other", "value"],
        orient="row",
    ).write_csv(tmp_path / "correlations.csv")
    risks, base = expected_risks(book)
    forward = book.forward()
    config = book.config("capital")
    settings = config["Stress_Set"]["Settings"]
    settings |= {
        "Diversification_Floor": 0.8,
        "Cost_Loading": 1.2,
        "Operational_Risk": {"Premium_Charge": 0.03, "BEL_Charge": 0.004},
    }

    def measures(risk: dict[str, list[float]], premiums, liability) -> dict[str, list[float]]:
        steps = range(MONTHS)
        spread = [gmm.diversify({n: risk[n][t] for n in labels}, correlation) for t in steps]
        combined = [max(spread[t], 0.8 * sum(risk[n][t] for n in labels)) for t in steps]
        year = last_year(premiums)
        running = [max(0.03 * year[t], 0.004 * max(liability[t], 0.0)) for t in steps]
        total = gmm.add(combined, running)
        cost = [c * 0.06 * 1.2 / 12 for c in total]
        return {
            "DIVERSIFIED_CAPITAL": spread,
            "COMBINED_CAPITAL": combined,
            "OPERATIONAL_RISK": running,
            "TOTAL_CAPITAL": total,
            "COST_OF_CAPITAL": cost,
            "PV_COST_OF_CAPITAL": [gmm.value(cost, forward, t) for t in steps],
        }

    totals = {n: gmm.add(*(own[n] for own in risks.values())) for n in next(iter(risks.values()))}
    steps = {"Projection_Step": list(range(MONTHS))}
    by_risk = {f"CAPITAL_{n}".upper(): values for n, values in totals.items()}
    premiums = gmm.add(*(v["premiums"] for v in base.values()))
    liability = gmm.add(*(v["liability"] for v in base.values()))
    whole = measures(totals, premiums, liability)
    each = [measures(own, base[n]["premiums"], base[n]["liability"]) for n, own in risks.items()]
    for aggregation, expected in (
        ("portfolio", whole),
        ("policy", {name: gmm.add(*(m[name] for m in each)) for name in whole}),
    ):
        settings["Aggregation"] = aggregation
        run(book.write(aggregation, config))
        folder = tmp_path / "output" / aggregation
        actual = pl.read_csv(folder / f"{code}_StressCapital_aggregate_output.csv")
        table = pl.DataFrame({**steps, **by_risk, **expected})
        agree(tmp_path, actual, table, ("Projection_Step",), aggregation)
