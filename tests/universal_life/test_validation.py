"""Policy rows and parameters UNIVERSAL_LIFE rejects before projection, and its capability
matrix: one acceptance or rejection per cell."""

import json

import polars as pl
import pytest

from avk.api import ConfigError, InputError, capabilities, check, run
from avk.products.capabilities import RUN_MODES

from .conftest import CODE, policy_row

SUPPORTED = {"Valuation", "Cases"}
CELLS = [(mode, basis) for mode in RUN_MODES for basis in ("reserving", "be")]
REJECTED = {
    "StressCapital": {"Run_Type": "StressCapital", "Stress_Set": "stress-source.yaml"},
    "IFRS17": {"Run_Type": "IFRS17", "IFRS17": {"Reporting_Months": 6}},
    "IFRS17 roll-forward": {
        "Run_Type": "IFRS17",
        "IFRS17": {"Reporting_Months": 6, "Roll_Forward": {"Opening": {}}},
    },
}


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"Death Benefit Option": "Both"}, r"unrecognised Death Benefit Option"),
        ({"Gender": "X"}, r"unrecognised Gender"),
        ({"Face Amount": 0.0}, r"'Face Amount' must be above 0"),
        ({"Account Value": -1.0}, r"'Account Value' must be at least 0"),
        ({"Planned Premium": -5.0}, r"'Planned Premium' must be at least 0"),
        ({"Minimum Credited Rate": 3.0}, r"must be below 0.25"),
        ({"Minimum Credited Rate": -0.6}, r"'Minimum Credited Rate' must be above -0.5"),
        ({"Grace Months Elapsed": 1.5}, r"must hold whole numbers"),
        ({"Grace Months Elapsed": 1}, r"needs an 'Account Value' of 0"),
        ({"Premium Payment Term": 25}, r"'Premium Payment Term' exceeds"),
        ({"Policy Start Date": "2000-01-01"}, r"matured before the valuation date"),
        ({"Product Code": "TERM"}, r"product code|must be UNIVERSAL_LIFE"),
        ({"Premium Pattern": 9}, r"premium pattern not in"),
        ({"Distribution Channel": 4}, r"channel not in"),
        ({"Premium Frequency": 3}, r"premium frequency not in"),
        (
            {"Policy Start Date": "2026-03-01", "Account Value": 10.0},
            r"starts after the valuation date has no account",
        ),
        (
            {"Account Value": 0.0, "Grace Months Elapsed": 2},
            r"must be below the grace period \(2 months",
        ),
        ({"Age at Policy Start": 10, "Policy Term (Years)": 30}, None),
    ],
)
def test_invalid_policy_is_rejected(book, values, message):
    book.policies([policy_row("OK"), policy_row("BAD", **values)])
    if message is None:  # a valid edge: a young entrant
        check(book.run_file())
        return
    with pytest.raises(InputError, match=message):
        check(book.run_file())


def test_duplicate_policy_and_missing_column(book):
    book.policies([policy_row("A"), policy_row("A")])
    with pytest.raises(InputError, match="duplicate value"):
        check(book.run_file())
    rows = [{k: v for k, v in policy_row("A").items() if k != "Minimum Credited Rate"}]
    book.policies(rows)
    with pytest.raises(InputError, match=r"missing required column\(s\): \['Minimum Credited"):
        check(book.run_file())


@pytest.mark.parametrize(
    ("parameters", "message"),
    [
        ({"crediting_floor_applies": 0.5}, "crediting_floor_applies must be 0"),
        ({"grace_period_months": 0.0}, "grace_period_months must be a whole number"),
        ({"grace_period_months": 1.5}, "grace_period_months must be a whole number"),
    ],
)
def test_invalid_parameters_are_rejected(book, parameters, message):
    book.policies([policy_row("P")]).parameters(**parameters)
    with pytest.raises(InputError, match=message):
        check(book.run_file())


def test_negative_premium_pattern_is_rejected(book):
    path = book.basis / "premium_patterns_universal_life.csv"
    frame = pl.read_csv(path)
    frame.with_columns(
        pl.when(pl.col("key") == 2).then(-0.5).otherwise(pl.col("value")).alias("value")
    ).write_csv(path)
    book.policies([policy_row("P")])
    with pytest.raises(InputError, match="premium fraction may not be negative"):
        check(book.run_file())


def test_short_horizon_is_rejected(book):
    book.policies([policy_row("P", 1, **{"Policy Term (Years)": 30})])
    with pytest.raises(InputError, match="ends before the maturity"):
        check(book.run_file(Projection_Term=20))


def test_public_matrix_lists_every_cell():
    table = capabilities().filter(pl.col("Product") == CODE)
    assert table.height == len(CELLS)
    for mode, basis in CELLS:
        cell = table.filter((pl.col("Run_Mode") == mode) & (pl.col("Basis") == basis))
        assert cell["Supported"].to_list() == [mode in SUPPORTED]


@pytest.mark.parametrize("run_type", ["Valuation", "Sensitivities"])
def test_cases_report_both_bases(book, demo_folder, run_type):
    book.policies(pl.read_csv(demo_folder / "policies.csv").head(10).to_dicts())
    cases = json.loads((demo_folder / "cases.json").read_text())["Cases"]
    result = run(book.run_file(Run_Type=run_type, Cases=cases, Output_seriatim_cf_flag=0))
    impact = pl.read_csv(next(p for p in result.files if p.name == "cases_impact.csv"))
    assert impact["Case"].to_list() == ["Base", "mortality increase", "surrender increase"]
    for metric in ("cashflows_gross_reserve_pp_reserving", "MCEV_bel_BE"):
        assert impact[metric].is_finite().all()
    # Heavier mortality costs more death benefit: the best-estimate liability value falls.
    assert impact["MCEV_bel_BE_change"][1] < 0


@pytest.mark.parametrize(("mode", "basis"), [c for c in CELLS if c[0] not in SUPPORTED])
def test_unsupported_mode_fails_in_preflight(book, mode, basis):
    """Rejected before any input is read: the policy table does not even exist."""
    path = book.run_file(**REJECTED[mode])
    with pytest.raises(ConfigError, match=f"{CODE} does not support {mode}; it supports"):
        check(path)
