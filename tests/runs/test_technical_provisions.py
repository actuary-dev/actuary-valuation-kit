"""The illustrative technical-provisions run on the common demo book.

Its best estimate is the IFRS 17 current-rate BEL of the same cashflows; its pooled capital
and margin are the stress-capital run's; each group's margin follows from its projected
capital by independent discounting.
"""

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from avk.api import ConfigError, check, diagnose, run
from avk.demo.generate import generate
from avk.runs.capital_settings import discount_curve
from avk.runs.config import RunConfig
from avk.runs.technical_provisions import check_provisions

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
    wide = provisions.pivot("Item", index=["Product", "Group"], values="AMOUNT")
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
        total_capital = capital.filter(pl.col("Group") == name)["TOTAL"].to_numpy()
        v = np.cumprod(1 / (1 + rates[1:]))
        expected = 0.06 / 12 * float(np.sum(total_capital[1:] * v))
        margin = groups.filter(pl.col("Group") == name)["risk_margin"][0]
        assert margin == pytest.approx(expected, rel=1e-12)

    # Pooling the groups' capital before diversifying lowers the margin.
    diversification = out["technical_provisions_diversification"]
    row = diversification.filter(pl.col("Group") == "Total").row(0, named=True)
    assert row["POOLED_RISK_MARGIN"] < row["STANDALONE_RISK_MARGIN"]
    assert row["STANDALONE_RISK_MARGIN"] == pytest.approx(total["risk_margin"][0], rel=1e-12)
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
        ("TOTAL", "TOTAL_CAPITAL"),
        ("CAPITAL_MORTALITY", "CAPITAL_MORTALITY"),
        ("CAPITAL_LAPSE", "CAPITAL_LAPSE"),
        ("RISK_MARGIN", "PV_COST_OF_CAPITAL"),
    ):
        np.testing.assert_allclose(
            projected[ours].to_numpy(), stress[theirs].to_numpy(), rtol=1e-9, atol=1e-6
        )
    wide = (
        pooled["technical_provisions"]
        .filter(pl.col("Item") == "risk_margin")
        .select("Group", "AMOUNT")
    )
    margins = dict(zip(wide["Group"], wide["AMOUNT"], strict=True))
    # Pooled margins are allocated to groups and add up to the pooled total.
    assert margins["Total"] == pytest.approx(stress["PV_COST_OF_CAPITAL"][0], rel=1e-12)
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
    amounts = dict(zip(total["Item"], total["AMOUNT"], strict=True))
    assert amounts["gross_best_estimate"] == pytest.approx(policy["BEL_CURRENT"].sum(), rel=1e-10)
    assert amounts["reinsurance_recoverables"] == pytest.approx(
        -policy["RI_BEL_CURRENT"].sum(), rel=1e-10, abs=1e-6
    )


def test_settings_are_checked(book):
    with pytest.raises(ConfigError, match="must equal Technical_Provisions.Current_Curve"):
        run(provisions_config(book, "tp-curve", Current_Curve="ifrs_current"))
    with pytest.raises(ConfigError, match="no policy column"):
        run(provisions_config(book, "tp-field", Group_Field="Not a field"))
    cfg = json.loads((book / "capital.json").read_text())
    with pytest.raises(ValueError, match="TechnicalProvisions requires Technical_Provisions"):
        RunConfig.model_validate({**cfg, "Technical_Provisions": SETTINGS})


# Settings and groups are checked before any projection -----------------------------------


@pytest.mark.parametrize(
    ("settings", "code", "message"),
    [
        ({"Group_Field": "Not a field"}, "provisions.group", "no policy column Not a field"),
        ({"Currency": " "}, "provisions.settings", "Currency must be nonempty text"),
    ],
)
def test_the_input_check_refuses_what_the_run_would(book, settings, code, message):
    path = provisions_config(book, "tp-check", **settings)
    with pytest.raises(ConfigError, match=message):
        check(path)
    result = diagnose(path)
    assert (result.ok, result.error) == (False, "ConfigError")
    assert [item.code for item in result.findings if item.severity == "error"] == [code]


def _checked(report) -> ConfigError:
    with pytest.raises(ConfigError) as caught:
        check_provisions(report)
    return caught.value


@pytest.fixture(scope="module")
def checked(book):
    """A passed check of the provisions run file, changed by each test through its config."""
    return check(provisions_config(book, "tp-gate"))


def _with(report, **settings):
    raw = {key: value for key, value in {**SETTINGS, **settings}.items() if value is not ...}
    config = report.config.model_copy(update={"technical_provisions": raw})
    return replace(report, config=config)


def test_every_wrong_setting_is_reported_at_once(checked):
    error = _checked(_with(checked, Currency=" ", Basis_Version=7, Capital_Pooling="all"))
    assert str(error).splitlines() == [
        "Technical_Provisions.Basis_Version must be nonempty text",
        "Technical_Provisions.Currency must be nonempty text",
        "Technical_Provisions.Capital_Pooling must be group or pooled",
    ]
    assert [item.column for item in error.findings] == [
        "Technical_Provisions.Basis_Version",
        "Technical_Provisions.Currency",
        "Technical_Provisions.Capital_Pooling",
    ]
    assert {item.code for item in error.findings} == {"provisions.settings"}
    assert error.findings[2].accepted == "group or pooled"


def test_missing_and_unknown_settings_name_the_remedy(checked):
    error = _checked(_with(checked, Currency=..., Curency="INR"))
    assert str(error).startswith("Technical_Provisions requires ['Basis_Version', 'Currency'")
    [finding] = error.findings
    assert finding.action == "Add Currency. Remove Curency"


def test_a_wrong_group_field_lists_the_policy_columns(checked):
    error = _checked(_with(checked, Group_Field="Not a field"))
    assert str(error) == "Technical_Provisions.Group_Field: no policy column Not a field"
    [finding] = error.findings
    assert (finding.code, finding.product) == ("provisions.group", "TERM")
    assert "IFRS_Profitability" in finding.action


def test_policies_without_a_group_are_counted_and_located(checked):
    frame = checked.points.frame.with_columns(
        pl.when(pl.int_range(pl.len()).is_in([4, 9]))
        .then(pl.lit(" "))
        .otherwise(pl.col("IFRS_Profitability"))
        .alias("IFRS_Profitability")
    )
    report = replace(checked, points=replace(checked.points, frame=frame))
    error = _checked(report)
    assert str(error) == "Technical_Provisions: every policy needs a group"
    [finding] = error.findings
    assert (finding.count, finding.total, finding.row) == (2, 300, 5)
    assert [item.policy_id for item in finding.sample] == ["DEMO4", "DEMO9"]


def test_capital_settings_and_products_are_checked(checked):
    assert "requires Stress_Set Correlation" in str(
        _checked(replace(checked, capital_settings=None))
    )
    modules = replace(checked.capital_settings, modules=(("m", "max", ("lapse",)),))
    assert "does not support stress modules" in str(
        _checked(replace(checked, capital_settings=modules))
    )
    error = _checked(_with(checked, Current_Curve="ifrs_current"))
    assert "must equal Technical_Provisions.Current_Curve" in str(error)
    assert error.findings[0].accepted == CURVE
    linked = checked.config.model_copy(update={"products_to_run": ("UNIT_LINKED",)})
    error = _checked(replace(checked, config=linked))
    assert "does not measure UNIT_LINKED; eligible products: TERM" in str(error)
    assert error.findings[0].code == "capability.unsupported"
