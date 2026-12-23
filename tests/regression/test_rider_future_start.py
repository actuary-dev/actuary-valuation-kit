"""A rider that starts after the valuation date has no claim before its start.

Hand calculation: valuation 31 December 2025, start 1 April 2026, so steps 1 to 3 are before
issue. Sum assured 80,000 and an annual incidence of 0.12 give a monthly incidence of
1 - 0.88 ** (1 / 12) = 0.010596. Before issue, no claim and one life at every step. At step 4,
an accidental death benefit of 80,000 x 0.010596 = 847.70 on the opening life. Critical
illness and disability take incidence after the deaths of the month.
"""

import json

import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate

RIDERS = {
    "ACCIDENTAL_DEATH_RIDER": ("adb", "adb_benefit"),
    "CRITICAL_ILLNESS_RIDER": ("critical_illness", "ci_benefit"),
    "DISABILITY_RIDER": ("disability", "tpd_benefit"),
}


@pytest.mark.parametrize("product", RIDERS)
def test_no_claim_before_issue(tmp_path, product):
    path = generate(tmp_path, product, 1, 209)
    settings = json.loads(path.read_text())
    settings["Projection_Term"] = 2
    path.write_text(json.dumps(settings))
    table = settings["Inputs"]["Replace"]["morbidity"]["Path"]
    pl.read_csv(table).with_columns(pl.lit(0.12).alias("value")).write_csv(table)
    book = tmp_path / "policies.csv"
    fields = {
        "Policy Start Date": "2026-04-01",
        "Policy Term (Years)": 1,
        "Premium Payment Term": 1,
        "Sum Assured": 80_000,
        "Premium Frequency": 12,
        "Age at Policy Start": 40,
    }
    pl.read_csv(book).with_columns(pl.lit(v).alias(k) for k, v in fields.items()).write_csv(book)
    run(path)
    output = pl.read_csv(tmp_path / f"output/valuation/{product}_Base_aggregate_output.csv")
    event, benefit = RIDERS[product]
    for basis in ("reserving", "BE"):
        claims = output[f"decrements_{event}_{basis}"]
        assert claims[1:4].to_list() == [0.0] * 3
        assert output[f"decrements_lives_so_end_{basis}"][1:4].to_list() == [1.0] * 3
    assert output["cashflows_net_cashflows_reserving"][1:4].to_list() == [0.0] * 3
    margin = 1 + _margin(settings, product)
    deaths = output["decrements_deaths_reserving"][4] if event != "adb" else 0.0
    monthly = 1 - (1 - 0.12 * margin) ** (1 / 12)
    assert output[f"decrements_{event}_reserving"][4] == pytest.approx((1 - deaths) * monthly)
    if event == "adb":
        paid = output[f"cashflows_{benefit}_reserving"][4]
        assert paid == pytest.approx(80_000 * monthly, rel=1e-9)


def _margin(settings, product):
    table = pl.read_csv(settings["Inputs"]["Replace"]["product_parameters"]["Path"])
    return table.filter(parameter="prudent_margin_morbidity", product=product)["value"].item()
