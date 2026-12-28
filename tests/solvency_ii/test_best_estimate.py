"""The best estimate of every product against a second calculation.

`second_calculation.py` was written from docs/solvency-ii.md alone. It receives the projected
cashflows of each policy and the curve file's rates, and shares no formula with the run.
"""

import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import second_calculation as second

from avk.api import ConfigError, check, run
from avk.model.measures.stress import Array
from avk.runs.cases import case_parameters
from avk.runs.check import run_factory
from avk.runs.compile import product_kernel, read_columns
from avk.runs.config import load_run_config
from avk.runs.solvency_ii import SolvencyII, _kernel, basis
from avk.runs.solvency_ii_cashflows import CASHFLOWS, on_curve, present_values
from avk.runs.solvency_ii_settings import VolatilityAdjustment
from avk.runs.stress_capital import _grids, _lower_batch
from avk.runs.valuation import kernel_label

DEFAULT = 0.004
MACRO = {
    "Sensitivity_Ratio": 0.8,
    "Risk_Corrected_Spread": 0.005,
    "First_Smoothing_Point": 20,
    "Ultimate_Forward_Rate": 0.033,
    "Last_Liquid_Forward_Rate": 0.036,
    "Last_Forward_Weight": 0.3,
}
# Where the page's cashflows are in each product's projection, as a reader of the product
# pages finds them: premiums, expenses, benefits, claim expenses, ceded premiums, recoveries.
PAGE = {
    "premiums": ("premium_income",),
    "expenses": ("acquisition_cost", "expense_outgo"),
    "benefits": ("benefit_outgo", "net_cashflows", "total_net_cashflows"),
    "claim_expenses": ("claim_expenses", "claim_expense_outgo"),
    "ceded": ("reins_premiums",),
    "recoveries": ("reins_recoveries",),
}


def amounts(path: Path) -> dict[tuple[str, str], float]:
    frame = pl.read_csv(path / "solvency_ii_technical_provisions.csv")
    return {(p, i): a for p, i, a in frame.select("Product", "Item", "AMOUNT").iter_rows()}


def cashflows(config: Path, spots: Array) -> tuple[dict[str, Array], Array]:
    """The projected columns the run values, on a curve, and the monthly rates."""
    report = check(load_run_config(config))
    factory = run_factory(report.config)
    kernel = _kernel(factory, "cpu")
    child, rates = on_curve(report, spots)
    parameters = {**SolvencyII.parameters, **case_parameters(None, len(rates))}
    assert report.points is not None
    inputs = _lower_batch(child, kernel, parameters, 0, report.points.frame.height)
    names = {
        name: kernel_label(kernel, *source)
        for name, source in CASHFLOWS[factory.made_from].sources().items()
    }
    return _grids(kernel, inputs, names, batch_size=8192), rates


@pytest.mark.parametrize("version", ["before_2027", "from_2027"])
@pytest.mark.parametrize("product", sorted(CASHFLOWS))
def test_every_product_agrees_with_the_second_calculation(run_file, curve, product, version):
    adjustment = "published" if version == "before_2027" else MACRO
    config = run_file(
        product,
        version,
        Rule_Version=version,
        Volatility_Adjustment=adjustment,
        Reinsurer_Default_Probability=DEFAULT,
    )
    run(config)
    actual = amounts(config.parent / version)

    file = pl.read_csv(curve)
    basic, used = file["rate"].to_list(), file["rate_with_adjustment"].to_list()
    if version == "from_2027":
        amount = 0.85 * 0.8 * 0.005
        used = second.adjusted_rates_from_2027(basic, 20, 0.033, 0.036, 0.3, 0.11, amount)
    totals = {}
    for name, spots in (("used", used), ("basic", basic)):
        grid, _ = cashflows(config, np.array(spots))
        totals[name] = _second_totals(grid, second.monthly_rates(spots, _months(grid)))
    gross, recoverable, duration = totals["used"]
    loss = second.default_adjustment(duration, DEFAULT)
    expected = {
        "gross_best_estimate": gross,
        "recoverables_before_default": recoverable,
        "default_adjustment": -loss,
        "reinsurance_recoverables": recoverable - loss,
        "net_best_estimate": gross - recoverable + loss,
        "effect_of_volatility_adjustment": gross
        - recoverable
        - (totals["basic"][0] - totals["basic"][1]),
    }
    scale = abs(gross)
    for item, value in expected.items():
        assert actual[product, item] == pytest.approx(value, rel=1e-6, abs=1e-8 * scale), item
        assert actual["All", item] == actual[product, item]


def _months(grid: dict[str, Array]) -> int:
    return int(next(iter(grid.values())).shape[1])


def _second_totals(grid: dict[str, Array], i: list[float]) -> tuple[float, float, float]:
    months = _months(grid)
    policies = len(next(iter(grid.values())))
    result = [0.0, 0.0, 0.0]
    for policy in range(policies):
        flows = second.Flows(
            **{
                name: [
                    sum(float(grid[column][policy, t]) for column in columns if column in grid)
                    if t
                    else 0.0
                    for t in range(months)
                ]
                for name, columns in PAGE.items()
            }
        )
        if "mc_net_cf" in grid:  # unit-linked: the insurer's own income, less its outgo
            flows.benefits = [0.0, *(-grid["mc_net_cf"][policy, 1:]).tolist()]
        gross, recoverable = second.best_estimate(flows, i)
        units = grid["unit_reserve"][policy, 0] if "unit_reserve" in grid else 0.0
        result[0] += gross[0] + float(units)
        result[1] += recoverable[0]
        result[2] += second.duration(flows, i)
    return result[0], result[1], result[2]


def test_the_engine_s_own_value_on_the_same_curve_is_the_same(run_file, curve):
    """The reference value of a critical illness rider, net of reinsurance, at every month."""
    config = run_file("CRITICAL_ILLNESS_RIDER", "own")
    report = check(load_run_config(config))
    factory = run_factory(report.config)
    sources = {**CASHFLOWS[factory.made_from].sources(), "bel": ("bel", None)}
    definition = factory.definition()
    kernel = product_kernel(definition, outputs=read_columns(definition, sources.values()))
    child, rates = on_curve(report, pl.read_csv(curve)["rate"].to_numpy())
    parameters = {**SolvencyII.parameters, **case_parameters(None, len(rates))}
    assert report.points is not None
    inputs = _lower_batch(child, kernel, parameters, 0, report.points.frame.height)
    names = {name: kernel_label(kernel, *source) for name, source in sources.items()}
    grid = _grids(kernel, inputs, names, batch_size=8192)
    np.testing.assert_allclose(present_values(factory, grid, rates).net, -grid["bel"], atol=1e-8)


def test_batches_and_policy_files_give_the_total(run_file):
    config = run_file("CREDIT_LIFE", "small")
    whole = amounts(Path(run(config).files[0]).parent)
    settings = load_run_config(config)
    folder = config.parent / "batched"
    run(
        settings.model_copy(
            update={"batch_size": 7, "output_path": folder, "output_seriatim_cf_flag": 1}
        )
    )
    assert amounts(folder) == whole
    policies = pl.read_csv(folder / "solvency_ii_policies.csv")
    provisions = pl.read_csv(folder / "solvency_ii_technical_provisions.csv")
    assert provisions["POLICIES"].unique().to_list() == [policies.height]
    assert policies["GROSS_BEST_ESTIMATE"].sum() == pytest.approx(
        whole["CREDIT_LIFE", "gross_best_estimate"], rel=1e-12
    )


def test_what_is_wrong_is_said_before_any_projection(run_file, curve, tmp_path):
    with pytest.raises(ConfigError, match="Policy data has Currency INR"):
        check(run_file("TERM", "currency", Currency="EUR"))
    short = tmp_path / "short.csv"
    short.write_text("maturity,rate\n1,0.02\n2,0.02\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="has 2 years and the projection needs"):
        check(run_file("TERM", "short", Curve={"Path": str(short)}))
    unset = json.loads(run_file("TERM", "none").read_text(encoding="utf-8"))
    del unset["Solvency_II"]
    path = tmp_path / "none.json"
    path.write_text(json.dumps(unset), encoding="utf-8")
    with pytest.raises(ConfigError, match="requires Solvency_II settings"):
        check(path)


def test_the_output_says_what_it_leaves_out(run_file):
    notes = " ".join(run(run_file("TERM", "notes")).notes)
    assert "not an approved regulatory tool" in notes
    assert "time value of options and guarantees is not included" in notes
    assert "Reinsurer_Default_Probability is 0" in notes


def test_a_treaty_needs_the_probability_of_default(run_file):
    """Every product with a treaty is refused without it, and no other product."""
    refused = set()
    for product in CASHFLOWS:
        try:
            check(run_file(product, "unstated", Reinsurer_Default_Probability=None))
        except ConfigError as error:
            assert f"basis of {product} reinsures" in str(error) and "or 0 for no" in str(error)
            refused.add(product)
    riders = {"ACCIDENTAL_DEATH_RIDER", "CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER"}
    assert refused == {"TERM", "CREDIT_LIFE", *riders}


def test_a_treaty_with_settings_of_its_own_needs_it_too(run_file, monkeypatch):
    """The check before the projection knows one name. The ceded cashflows show any other treaty."""
    monkeypatch.setattr("avk.runs.solvency_ii.CEDED_SHARE", "a name that no basis has")
    path = run_file("TERM", "own_treaty", Reinsurer_Default_Probability=None)
    check(path)
    with pytest.raises(ConfigError, match="basis of TERM reinsures"):
        run(path)
    assert not list((path.parent / "own_treaty").glob("*.csv"))


def test_the_figures_say_what_they_leave_out(run_file):
    for product, words in (
        ("UNIVERSAL_LIFE", "without the time value of options and guarantees"),
        ("DISABILITY_RIDER", "health cover, counted with the life risks"),
        ("TERM", ""),
    ):
        path = run_file(product, "remarks", Capital={})
        notes = " ".join(run(path).notes)
        assert ("health module" in notes) == (product == "DISABILITY_RIDER")
        for name in ("technical_provisions", "capital"):
            frame = pl.read_csv(path.parent / "remarks" / f"solvency_ii_{name}.csv")
            each = dict(frame.select("Product", "Remark").iter_rows())
            assert each[product] == words
            assert each["All"] == (f"{product}: {words}" if words else "")


def test_a_currency_with_two_smoothing_points_is_named(run_file):
    config = load_run_config(run_file("TERM", "points", Rule_Version="from_2027"))
    settings = config.solvency_ii.model_copy(
        update={"currency": "USD", "volatility_adjustment": VolatilityAdjustment(**MACRO)}
    )
    for currency, named in (("USD", True), ("EUR", False)):
        asked = settings.model_copy(update={"currency": currency})
        found = basis(config.model_copy(update={"solvency_ii": asked}), Path())
        assert any("20 years, and its curve" in note for note in found.notes) == named
