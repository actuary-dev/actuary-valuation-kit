"""A described net premium basis on the endowment, held as the reserve, against plain Python."""

import csv
from pathlib import Path

import pytest

from avk import api
from avk.extend.create import new_package
from avk.extend.packages import read_package, try_out

BASIS = """
name = "Zillmerised net premium reserve"
key = "npr"
method = "net premium"
floor = "surrender value"
held = true
[interest]
rate = 0.03
[mortality]
margin = 0.1
[zillmer]
rate = 0.02
"""
V = 1.03 ** (-1 / 12)


def rows(path):
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def expected(policy, tables, steps):
    """Net premium, and the reserve per policy at the end of each step, from the start values."""
    mortality = {(int(r["age"]), r["field"]): float(r["value"]) for r in tables["mortality"]}
    scale = {
        (int(r["year"]), int(r["key"])): float(r["value"])
        for r in tables["surrender_values_nonpar_savings"]
    }
    modal = {
        int(r["frequency"]): float(r["value"])
        for r in tables["premium_frequency_factors"]
        if r["field"] == "nonpar_savings"
    }
    term, years = int(policy["Policy Term (Years)"]) * 12, int(policy["Premium Payment Term"])
    frequency, amount = int(policy["Premium Frequency"]), float(policy["Maturity Sum Assured"])
    instalment = modal[frequency]
    sex = {"M": "male", "F": "female"}[policy["Gender"]]

    def due(month):
        return month <= years * 12 and (month - 1) % (12 // frequency) == 0

    def surrender_value(month):
        paid = float(policy["Premium Amount"]) * instalment * sum(map(due, range(1, month + 1)))
        return scale[min((month - 1) // 12 + 1, 32), years] * paid, paid

    benefits, premiums = {term + 1: amount}, {term + 1: 0.0}
    for month in range(term, 0, -1):
        rate = mortality[int(policy["Age at Policy Start"]) + (month - 1) // 12, sex] * 1.1
        q = 1 - (1 - min(rate, 1.0)) ** (1 / 12)
        value, paid = surrender_value(month)
        death = max(float(policy["Death Sum Assured"]), 1.05 * paid, value)
        benefits[month] = V * (q * death + (1 - q) * benefits[month + 1])
        premiums[month] = instalment * due(month) + V * (1 - q) * premiums[month + 1]
    net = benefits[1] / premiums[1]
    year, start = (int(part) for part in policy["Policy Start Date"].split("-")[:2])
    duration = (2025 - year) * 12 + 12 - start + 1
    reserve = {}
    for step in range(steps):
        month = duration + step
        if month >= term:
            reserve[step] = 0.0
            continue
        # Before the start date the policy waits, with certainty, for month 1.
        wait, first = V ** max(-month, 0), max(month + 1, 1)
        spread = 0.02 * amount / premiums[1]
        value = wait * (benefits[first] - (net + spread) * premiums[first])
        reserve[step] = max(value, surrender_value(month)[0] if month >= 1 else 0.0)
    return net, reserve


def test_a_held_net_premium_reserve_matches_plain_python(tmp_path):
    (tmp_path / "basis.toml").write_text(BASIS)
    folder = new_package(
        tmp_path, "net", "NONPAR_SAVINGS", basis=tmp_path / "basis.toml", policies=6
    )
    try_out(read_package(folder))
    run = api.run(folder / "example" / "run.json", output=tmp_path / "out")
    found = rows(Path(run.files[0]).parent / "NET_Base_output.csv")
    tables = {path.stem: rows(path) for path in (folder / "example" / "basis").glob("*.csv")}
    compared = 0
    for policy in rows(folder / "example" / "policies.csv"):
        mine = [row for row in found if row["Policy_Number"] == policy["Policy Number"]]
        net, reserve = expected(policy, tables, len(mine))
        for row in mine:
            step = int(row["Projection_Step"])
            assert float(row["CASHFLOWS_NET_PREMIUM_PP_NPR"]) == pytest.approx(net, rel=1e-9)
            held = float(row["CASHFLOWS_RESERVE_PP_NPR"])
            assert held == pytest.approx(reserve[step], rel=1e-9, abs=1e-6), step
            compared += 1
            assert float(row["CASHFLOWS_NET_RESERVE_PP_RESERVING"]) == held
    assert compared > 500
