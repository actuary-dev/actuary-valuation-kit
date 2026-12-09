"""The illustrative technical-provisions run on the common demo book.

Its best estimate is the IFRS 17 current-rate BEL of the same cashflows; its pooled capital
and margin are the stress-capital run's; each group's margin follows from its projected
capital by independent discounting.
"""

import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from avk.api import ConfigError, check, run
from avk.demo.generate import generate
from avk.runs.capital_settings import discount_curve
from avk.runs.config import RunConfig

CURVE = "reference_forward"
SETTINGS = {
    "Basis_Version": "illustrative-2026.1",
    "Currency": "INR",
    "Current_Curve": CURVE,
    "Group_Field": "IFRS_Profitability",
}


@pytest.fixture(scope="module")
def book(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("technical-provisions")
    generate(folder, "TERM", 300, 209)
    return folder


def provisions_config(book: Path, label: str, **settings: object) -> Path:
    cfg = json.loads((book / "capital.json").read_text())
    cfg["Run_Type"] = "TechnicalProvisions"
    cfg["Output_path"] = str(book / "output" / label)
    cfg["Technical_Provisions"] = {**SETTINGS, **settings}
    path = book / f"{label}.json"
    path.write_text(json.dumps(cfg))
    return path


def tables(result) -> dict[str, pl.DataFrame]:
    return {Path(p).stem: pl.read_csv(p) for p in result.files}


def test_two_groups_on_a_common_book(book):
    result = run(provisions_config(book, "tp"))
    out = tables(result)
    provisions = out["technical_provisions"]
    assert provisions.select("Basis_Version", "Currency", "As_Of").unique().rows() == [
        ("illustrative-2026.1", "INR", "2025-12-31")
    ]
    assert provisions.select("Product", "Group").unique(maintain_order=True).rows() == [
        ("TERM", "other"),
        ("TERM", "onerous"),
        ("All", "Total"),
    ]
    wide = provisions.pivot("Item", index=["Product", "Group"], values="Amount")
    # Separate rows for each item; provisions are the best estimate plus the margin.
    np.testing.assert_allclose(
        wide["technical_provisions"], wide["gross_best_estimate"] + wide["risk_margin"]
    )
    np.testing.assert_allclose(
        wide["net_technical_provisions"],
        wide["technical_provisions"] - wide["reinsurance_recoverables"],
    )
    groups = wide.filter(pl.col("Group") != "Total")
    total = wide.filter(pl.col("Group") == "Total")
    for item in ("gross_best_estimate", "reinsurance_recoverables", "risk_margin"):
        assert total[item][0] == pytest.approx(groups[item].sum(), rel=1e-12)
    # The onerous group's cashflows are a liability; the other group's an asset.
    by_group = dict(zip(groups["Group"], groups["gross_best_estimate"], strict=True))
    assert by_group["onerous"] > 0 > by_group["other"]

    # Each group's margin from its projected capital, discounted independently.
    rates = discount_curve(check(provisions_config(book, "tp-check")), CURVE)
    capital = out["technical_provisions_capital"]
    assert (capital["Capital_Source"] == "projected").all()
    for name in ("other", "onerous"):
        total_capital = capital.filter(pl.col("Group") == name)["total"].to_numpy()
        v = np.cumprod(1 / (1 + rates[1:]))
        expected = 0.06 / 12 * float(np.sum(total_capital[1:] * v))
        margin = groups.filter(pl.col("Group") == name)["risk_margin"][0]
        assert margin == pytest.approx(expected, rel=1e-12)

    # Pooling the groups' capital before diversifying lowers the margin.
    diversification = out["technical_provisions_diversification"]
    row = diversification.filter(pl.col("Group") == "Total").row(0, named=True)
    assert row["pooled_risk_margin"] < row["standalone_risk_margin"]
    assert row["standalone_risk_margin"] == pytest.approx(total["risk_margin"][0], rel=1e-12)
    record = json.loads((book / "output/tp/run_record.json").read_text())
    assert record["measurements"][0]["basis_version"] == "illustrative-2026.1"
    assert record["timings"]["count_projections"] > 0


def test_pooled_capital_and_margin_are_the_stress_capital_run(book):
    pooled = tables(run(provisions_config(book, "tp-pooled", Capital_Pooling="pooled")))
    capital_run = run(book / "capital.json")
    stress = pl.read_csv(
        next(p for p in capital_run.files if p.name == "TERM_StressCapital_aggregate_output.csv")
    )
    projected = pooled["technical_provisions_capital"].filter(pl.col("Group") == "Pooled")
    for ours, theirs in (
        ("total", "total_capital"),
        ("capital_mortality", "capital_mortality"),
        ("capital_lapse", "capital_lapse"),
        ("risk_margin", "pv_cost_of_capital"),
    ):
        np.testing.assert_allclose(
            projected[ours].to_numpy(), stress[theirs].to_numpy(), rtol=1e-9, atol=1e-6
        )
    wide = (
        pooled["technical_provisions"]
        .filter(pl.col("Item") == "risk_margin")
        .select("Group", "Amount")
    )
    margins = dict(zip(wide["Group"], wide["Amount"], strict=True))
    # Pooled margins are allocated to groups and add up to the pooled total.
    assert margins["Total"] == pytest.approx(stress["pv_cost_of_capital"][0], rel=1e-12)
    assert margins["other"] + margins["onerous"] == pytest.approx(margins["Total"], rel=1e-12)


def test_best_estimate_is_the_ifrs17_current_rate_bel_of_the_same_book(book):
    provisions = tables(run(provisions_config(book, "tp-be")))["technical_provisions"]
    cfg = json.loads((book / "measurement.json").read_text())
    cfg["Output_path"] = str(book / "output" / "ifrs-same-curve")
    cfg["IFRS17"]["Current_Curve"] = CURVE
    path = book / "ifrs-same-curve.json"
    path.write_text(json.dumps(cfg))
    ifrs = run(path)
    policy = pl.read_csv(next(p for p in ifrs.files if p.name == "TERM_IFRS17_policy_output.csv"))
    total = provisions.filter(pl.col("Group") == "Total")
    amounts = dict(zip(total["Item"], total["Amount"], strict=True))
    assert amounts["gross_best_estimate"] == pytest.approx(policy["bel_current"].sum(), rel=1e-10)
    assert amounts["reinsurance_recoverables"] == pytest.approx(
        -policy["ri_bel_current"].sum(), rel=1e-10, abs=1e-6
    )


def test_settings_are_checked(book):
    with pytest.raises(ConfigError, match="must equal Technical_Provisions.Current_Curve"):
        run(provisions_config(book, "tp-curve", Current_Curve="ifrs_current"))
    with pytest.raises(ConfigError, match="no policy column"):
        run(provisions_config(book, "tp-field", Group_Field="Not a field"))
    cfg = json.loads((book / "capital.json").read_text())
    with pytest.raises(ValueError, match="TechnicalProvisions requires Technical_Provisions"):
        RunConfig.model_validate({**cfg, "Technical_Provisions": SETTINGS})
