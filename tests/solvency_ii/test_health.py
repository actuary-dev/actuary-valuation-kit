"""Riders named as health business: the health module beside the life module."""

import json
from math import sqrt

import numpy as np
import polars as pl
import pytest

from avk.api import ConfigError, run
from avk.runs.solvency_ii_health import health_capital
from avk.runs.solvency_ii_life import RunOff
from avk.runs.solvency_ii_settings import HealthSettings

RIDERS = ("ACCIDENTAL_DEATH_RIDER", "CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER")
RATIO = 0.002
LIKE_LIFE = ("mortality", "longevity", "disability", "expense", "revision", "lapse")


def items(run_file, product: str, label: str, table: str = "capital", **capital: object):
    config = run_file(product, label, Reinsurer_Default_Probability=0.001, Capital=capital)
    notes = " ".join(run(config).notes)
    frame = pl.read_csv(config.parent / label / f"solvency_ii_{table}.csv")
    return {(p, i): a for p, i, a in frame.select("Product", "Item", "AMOUNT").iter_rows()}, notes


def health(*products: str) -> dict[str, object]:
    return {"Health": {"Products": list(products), "Mass_Accident_Ratio": RATIO}}


def joined(*amounts: float) -> float:
    """Risks with a coefficient of 0.25 between each two."""
    total = sum(a * a for a in amounts)
    return sqrt(total + 0.25 * (sum(amounts) ** 2 - total))


def test_a_worked_example():
    parts = {code: RunOff.nil(2) for code in (*RIDERS, "TERM")}
    for part, insured in zip(parts.values(), (1e6, 2e6, 4e6, 8e6), strict=True):
        part.exposures["insured"][:] = insured, insured / 2
        part.exposures["insured_gross"][:] = 2 * insured
        part.net["disability"][:] = 300, 0
        part.net["lapse_mass"][:] = 400, 0
        part.net["catastrophe"][:] = 1e9
    found = health_capital(parts, HealthSettings(**health(*RIDERS)["Health"]))
    assert found["health_disability"].tolist() == [900, 0]
    assert found["health_lapse"].tolist() == [1200, 0]
    assert found["health_like_life"].tolist() == [1500, 0]  # no correlation between the two
    accident = RATIO * (0.10 * 1e6 + 0.035 * 4e6)  # 480
    pandemic = 0.000075 * 4e6  # 300
    assert found["health_mass_accident"] == pytest.approx([accident, accident / 2])
    assert found["health_pandemic"] == pytest.approx([pandemic, pandemic / 2])
    disaster = sqrt(accident**2 + pandemic**2)
    assert found["health"] == pytest.approx([joined(1500, disaster), disaster / 2])
    gross = health_capital(parts, HealthSettings(**health(*RIDERS)["Health"]), gross=True)
    assert gross["health"] == pytest.approx([2 * disaster, 2 * disaster])
    assert health_capital({"TERM": parts["TERM"]}, None) == {}


@pytest.mark.parametrize("product", RIDERS)
def test_a_rider_moves_from_the_life_module_to_the_health_module(run_file, product):
    life, before = items(run_file, product, "as_life", Group_Business=[])
    moved, after = items(
        run_file, product, "as_health", Group_Business=[product], **health(product)
    )
    for risk in LIKE_LIFE:  # the same losses, and 40% in a mass lapse for groups too
        assert moved[product, f"health_{risk}"] == life[product, risk]
        assert moved["All", risk] == 0
    assert (product, "life") not in moved and moved["All", "life"] == 0
    whole = {item: amount for (code, item), amount in moved.items() if code == "All"}
    assert whole["health"] == pytest.approx(
        joined(whole["health_like_life"], whole["health_catastrophe"])
    )
    assert whole["basic_requirement"] == pytest.approx(
        joined(whole["market"], whole["default"], whole["health"])
    )
    assert (whole["health_mass_accident"] > 0) == (product != "CRITICAL_ILLNESS_RIDER")
    assert (whole["health_pandemic"] > 0) == (product == "DISABILITY_RIDER")
    assert whole["minimum_capital_requirement"] > 0
    assert whole["capital_at_risk"] == life["All", "capital_at_risk"]
    assert "is not calculated" in before and "is not calculated" not in after
    assert "health module leaves out" in after and "health module leaves out" not in before


def test_the_margin_has_the_health_capital_of_every_year(run_file):
    product = "DISABILITY_RIDER"
    config = run_file(product, "margin", Capital=health(product))
    run(config)
    years = pl.read_csv(config.parent / "margin" / "solvency_ii_risk_margin.csv")["CAPITAL"]
    today = pl.read_csv(config.parent / "margin" / "solvency_ii_capital.csv")
    amount = dict(today.filter(pl.col("Product") == "All").select("Item", "AMOUNT").iter_rows())
    # No market risk in the margin, no bonuses, and no reinsurer's default in this run.
    charge = amount["operational"]
    assert years[0] == pytest.approx(amount["health"] + min(charge, 0.3 * amount["health"]))
    assert years[1] > 0 and np.all(np.array(years) >= 0)


@pytest.mark.parametrize(
    ("block", "reason"),
    [
        ({"Products": ["TERM"], "Mass_Accident_Ratio": RATIO}, "Health.Products: TERM"),
        ({"Products": ["DISABILITY_RIDER"], "Mass_Accident_Ratio": RATIO}, "not one of"),
        ({"Products": ["TERM"]}, "Mass_Accident_Ratio"),
        ({"Products": [], "Mass_Accident_Ratio": RATIO}, "Products"),
        ({"Products": ["TERM"], "Mass_Accident_Ratio": 0.3}, "Mass_Accident_Ratio"),
    ],
)
def test_wrong_health_settings_are_refused(run_file, block, reason):
    config = run_file("TERM", "wrong_health", Capital={"Health": block})
    assert "Health" in json.loads(config.read_text("utf-8"))["Solvency_II"]["Capital"]
    with pytest.raises(ConfigError, match=reason):
        run(config)
