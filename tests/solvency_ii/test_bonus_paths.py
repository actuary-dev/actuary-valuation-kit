"""Participating declarations, the guarantees they change and the run-off of their cost."""

from dataclasses import replace
from math import floor

import numpy as np
import polars as pl
import pytest
from balance_reference import items
from conftest import G, assets, edit
from projected import OUTPUT, Projection, changes, surrender_values
from test_one_projection import changed_inputs
from test_requirement import future_bonuses
from test_time_value import EQ, LINK, TP, TV, UL, cfg_block, frame, sample

from avk.api import ConfigError, check, run
from avk.extend.create import new_package
from avk.extend.packages import on_trial, read_package
from avk.runs.cases import case_parameters
from avk.runs.compile import product_kernel
from avk.runs.config import load_run_config
from avk.runs.solvency_ii import basis
from avk.runs.solvency_ii_cashflows import on_rates
from avk.runs.solvency_ii_curve import monthly_forwards
from avk.runs.solvency_ii_life import run_off
from avk.runs.stress_capital import _grids, _lower_batch
from avk.runs.valuation import kernel_label

PAR = "PARTICIPATING"


def rule(f, **fields):
    value = pl.col("value")
    for name, amount in {"dynamic_bonus": 1, **fields}.items():
        value = pl.when(pl.col("field") == name).then(amount).otherwise(value)
    return changed_inputs(f, {"par_bonus_rates": {"value": value}})


def grid(book, fund, case=None):
    params = {**book.parameters, **case_parameters(case, book.months), "mc_bonus_rule": 1.0}
    inputs = _lower_batch(book.child, book.kernel, params, 0, book.policies)
    variables = {**inputs.scenarios, "par_fund_return": fund[None, :]}
    return _grids(book.kernel, replace(inputs, scenarios=variables), book.names, batch_size=7)


def test_curve(run_file, tmp_path):
    g = dict(assets(tmp_path, rate=0, sigma=0), Participating_Shares=EQ, Paths=4)
    f = rule(run_file(PAR, "zero", Capital={}, Guarantees=g))
    book, _, values = sample(f, 4)
    curve = basis(load_run_config(f), f.parent).curve
    rates = monthly_forwards(curve.basic, book.months)
    for name, actual in grid(book, rates).items():
        np.testing.assert_allclose(actual, book.base[name], rtol=1e-12, atol=0, err_msg=name)
    args = book.report, book.factory, book.kernel, curve.basic, book.parameters
    central = run_off(*args, years=6)
    on = run_off(*args, years=6, paths=values)
    np.testing.assert_allclose(on.exposures["bonuses"], central.exposures["bonuses"], rtol=1e-12)
    for name in central.net:
        np.testing.assert_allclose(on.net[name], central.net[name], rtol=1e-9, atol=1e-8)
    run(f)
    assert items(f, TP)[PAR, TV] == pytest.approx(0, abs=1e-6)


def test_declarations(run_file):
    f = rule(run_file(PAR, "moves"))
    book = Projection(f, basis(load_run_config(f), f.parent).curve.basic)
    book.kernel = product_kernel(book.factory.definition())
    columns = (
        "as_before_return",
        "rb_rate_held",
        "rb_closed_form_dynamic",
        "rb_vested",
        "gsv_vested_bonus",
        "pup_entry_bonus",
        "rb_vested_static",
    )
    book.names = {n: kernel_label(book.kernel, n, "mc") for n in columns}
    book.names["contract"] = kernel_label(book.kernel, "rb_vested_static", "be")
    row = book.points.row(3, named=True)
    assert row["Duration_in_Months"] % 12 == 0
    fund = np.array(book.rates)
    fund[1:73] = 0.01
    fund[73:121] = -0.08
    path = {n: v[3] for n, v in grid(book, fund).items()}
    close = reference = row["Opening_Asset_Share"]
    guarantee = row["Sum_Assured"] + row["Vested_Bonus"]
    rate = base = row["B_rate_mc"]
    step = row["B_rule_rate_step"]
    net = 1 - book.report.contexts["mc"].params["tax_rate"]
    for t in range(1, 1 + 12 * row["Policy_Term"] - row["Duration_in_Months"]):
        if t % 12 == 0:
            experience = (close - reference) / guarantee
            change = base + row["B_rule_sensitivity"] * experience - rate
            change = max(-row["B_rule_max_cut"], min(change, row["B_rule_max_rise"]))
            new = rate + step * floor(change / step + 0.5)
            rate = max(row["B_rule_rate_floor"], min(new, row["B_rule_rate_cap"]))
            guarantee *= 1 + rate
        assert path["rb_rate_held"][t] == pytest.approx(rate, rel=1e-12)
        before = path["as_before_return"][t]
        reference = (reference + before - close) * (1 + net * book.rates[t])
        close = before * (1 + net * fund[t])
    assert max(path["rb_rate_held"]) == row["B_rule_rate_cap"]
    assert min(path["rb_rate_held"]) < base
    np.testing.assert_allclose(path["rb_closed_form_dynamic"], path["rb_vested"], rtol=1e-12)
    vested = path["contract"] + (path["rb_vested"] - path["rb_vested_static"])
    for name in ("gsv_vested_bonus", "pup_entry_bonus"):
        np.testing.assert_array_equal(path[name], vested)


def test_capital_and_run_off(run_file, tmp_path):
    g = dict(assets(tmp_path), Participating_Shares=EQ, Paths_For_Capital=4)
    f = rule(run_file(PAR, "capital", Capital={"Bonus_Cut": 0.5}, Guarantees=g))
    book, paths, values = sample(f, 4)
    curve = basis(load_run_config(f), f.parent).curve
    args = book.report, book.factory, book.kernel, curve.basic, book.parameters
    central = run_off(*args, years=6)
    actual = run_off(*args, years=6, paths=values)
    rates = np.array(book.rates)
    original = np.array(book.values(book.base))[:, 0]
    served = book.base["active_end"] * book.base["guaranteed_benefit"]
    served += book.base["paid_up_end"] * book.base["pup_death_payable"]

    def driver(t):
        return (served[:, t + 1 :] / np.cumprod(1 + rates[t + 1 :])).sum(axis=1)

    def amounts(data):
        return np.array(book.values(data))[:, 0]

    w = book.points["F_equity_weight"][0]

    def project(k, spots):
        forwards = monthly_forwards(spots, book.months)
        book.child = on_rates(book.report, forwards)
        accumulation = (1 + forwards) * paths.rates[k]
        book.rates = (accumulation - 1).tolist()
        fund = accumulation * (1 - w + w * paths.assets[EQ][k]) - 1
        book.base = grid(book, fund)
        return fund

    cases = changes(PAR, book.months)
    losses = {key: [] for key in [*cases, "mass"]}
    gross, bonuses = [], []
    for k in range(g["Paths"]):
        fund = project(k, curve.basic)
        before = amounts(book.base)
        gross.append(before)
        bonuses.append(future_bonuses(book))
        if k < 4:
            for name, case in cases.items():
                after = book.later_expenses() if name == "expenses" else grid(book, fund, case)
                losses[name].append(amounts(after) - before)
            lives, paid = map(np.array, surrender_values(book))
            losses["mass"].append(np.where(lives > 0, 0.4 * (paid * lives - before), 0))
    weights = paths.weights(len(gross))
    tv = weights @ gross - original
    assert tv.sum() < 0
    scale = np.divide(abs(tv), driver(0), where=driver(0) > 0, out=np.zeros_like(tv))
    ratio = (scale @ driver(60)) / (scale @ driver(0))

    def compare(found, base, today):
        assert found[0] == pytest.approx(today, rel=1e-9, abs=1e-8)
        assert found[5] == pytest.approx(base[5] + (today - base[0]) * ratio, rel=1e-9, abs=1e-8)

    for name, rows in losses.items():
        delta = np.mean(rows, axis=0)
        key = OUTPUT.get(name, name)
        today = delta.sum() if name == "expenses" else delta.clip(min=0).sum()
        compare(actual.net[key], central.net[key], today)
    for key, today in (
        ("best_estimate", weights @ np.sum(gross, axis=1)),
        ("bonuses", weights @ bonuses),
    ):
        compare(actual.exposures[key], central.exposures[key], today)
    run(f)
    table = pl.read_csv(f.parent / "capital" / "solvency_ii_paths.csv").filter(Product=PAR)
    assert "equity_type_1" not in table["Item"]
    for name, spots in [("interest_up", curve.up), ("interest_down", curve.down)]:
        rises = []
        for k in range(4):
            project(k, spots)
            rises.append((amounts(book.base) - gross[k]).sum())
        assert table.filter(Item=name)["MEAN"][0] == pytest.approx(np.mean(rises), rel=1e-9)


def test_settings(run_file, tmp_path):
    g = assets(tmp_path)
    paths = tmp_path / "paths.parquet"
    frame(np.zeros((4, 372))).with_columns(ret_eq_mid=0.0).write_parquet(paths)
    supplied = dict(File=str(paths), Paths=4, Participating_Shares=EQ)
    for product, settings, match in [
        (PAR, g, "Participating_Shares"),
        (UL, dict(g, Participating_Shares=EQ), "Participating_Shares"),
        (PAR, dict(g, Participating_Shares="interest_rate"), "Participating_Shares"),
        (PAR, dict(G, Participating_Shares=EQ), "Assets and Correlations"),
        (PAR, dict(g, Participating_Shares="ret_missing"), "ret_missing"),
        (PAR, supplied, EQ),
    ]:
        with pytest.raises(ConfigError, match=match):
            check(run_file(product, "invalid", Guarantees=settings))
    f = run_file(PAR, "cap", Guarantees=dict(g, Participating_Shares=EQ))
    with pytest.raises(ConfigError, match=r"PAR_ENDOWMENT.*rate_mc 0.04.*floor 0.0.*cap 0.0385"):
        check(rule(f, rate_mc=0.04))
    with pytest.raises(ConfigError, match=r"rate_mc 0.01.*floor 0.02"):
        check(rule(f, rate_mc=0.01, rule_rate_floor=0.02))


def test_fixed_variant(run_file, tmp_path):
    g = dict(assets(tmp_path), Participating_Shares=EQ)
    f = run_file(PAR, "fixed", Guarantees=g)
    book, paths, values = sample(f)
    shocked = grid(book, paths.assets[EQ][0] - 1)
    np.testing.assert_array_equal(shocked["rb_vested"], book.base["rb_vested"])
    assert np.any(shocked["sv_pp"] != book.base["sv_pp"])
    rates = (1 + np.array(book.rates)) * paths.rates - 1
    file = tmp_path / "given.parquet"
    shares = (1 + rates) * paths.assets[EQ] - 1
    frame(rates).with_columns(ret_eq_large=shares.ravel()).write_parquet(file)
    given = dict(Paths=g["Paths"], Participating_Shares=EQ, File=str(file))
    other = run_file(PAR, "given", Guarantees=given)
    np.testing.assert_allclose(sample(other)[2].gross, values.gross, rtol=1e-12)


def test_together(balance_book, tmp_path):
    g = dict(assets(tmp_path), Paths_For_Capital=4, Participating_Shares=EQ)
    f, books = balance_book("together", [LINK, PAR, UL], Capital={}, Guarantees=g)
    for file in (f, books[PAR]):
        rule(file, dynamic_bonus=(pl.col("key") == "PAR_ENDOWMENT").cast(float))
    notes = run(edit(f, Batch_Size=7)).notes
    (note,) = [n for n in notes if "dynamic_bonus = 0" in n]
    assert "PAR_ENDOWMENT_PLUS" in note and note.count("PAR_ENDOWMENT") == 1
    for code, single in books.items():
        block = cfg_block(single)
        if code != PAR:
            del block["Guarantees"]["Participating_Shares"]
        folder = str(single.with_suffix(""))
        run(edit(single, Solvency_II=block, Batch_Size=8192, Output_path=folder))
        for table in (TP, "solvency_ii_capital"):
            together = items(f, table)
            for key, value in items(single, table).items():
                if key[0] == code and "margin" not in key[1] and "technical" not in key[1]:
                    assert together[key] == value


def test_copy(curve, tmp_path, monkeypatch):
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", str(tmp_path / "extensions.json"))
    folder = new_package(tmp_path, "made", PAR)
    g = dict(assets(tmp_path), Participating_Shares=EQ, Paths_For_Capital=4)
    block = dict(Currency="INR", Curve={"Path": str(curve)}, Guarantees=g, Capital={})
    f = folder / "example" / "run.json"
    with on_trial(read_package(folder)):
        edit(f, Run_Type="SolvencyII", Solvency_II=block, Output_path=str(f.with_suffix("")))
        run(f)
        assert items(f, TP)["MADE", "paths"] == g["Paths"]
        assert items(f, TP)["MADE", TV] != 0
