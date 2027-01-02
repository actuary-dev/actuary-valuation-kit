"""Universal life and unit-linked business on identical paths through Valuation and Solvency II."""

import json
from dataclasses import replace
from statistics import NormalDist

import numba
import numpy as np
import polars as pl
import pytest
import second_calculation as second
from balance_reference import items
from conftest import G, assets, edit, single_premium
from projected import OUTPUT, Projection, changes, surrender_values
from test_best_estimate import _second_totals
from test_one_projection import changed_inputs

from avk.api import ConfigError, check, guarantee_cost, run
from avk.esg.short_rate import MonthlyScheme, _draws, convexity
from avk.products.unit_linked.bindings import SCENARIO_ASSETS
from avk.runs.cases import Case, Shock
from avk.runs.config import load_run_config
from avk.runs.solvency_ii import basis
from avk.runs.solvency_ii_curve import monthly_forwards
from avk.runs.solvency_ii_life import run_off
from avk.runs.solvency_ii_paths import factors, project_paths, standard_error
from avk.runs.solvency_ii_settings import Guarantees
from avk.runtime.errors import InputError

UL, LINK, EQ = "UNIVERSAL_LIFE", "UNIT_LINKED", "ret_eq_large"
SE = "standard_error_of_time_value"
TV = "time_value_of_guarantees"
TP = "solvency_ii_technical_provisions"


def sample(f, capital=0):
    found = basis(load_run_config(f), f.parent)
    book, paths = Projection(f, found.curve.basic), found.paths
    args = book.report, book.factory, book.kernel, book.parameters
    values = project_paths(*args, np.array(book.rates), paths, capital, 0.4)
    return book, paths, values


@pytest.mark.parametrize("product", [UL, LINK])
def test_zero(run_file, product, tmp_path):
    plain = run_file(product, "plain", Capital={})
    g = (
        dict(G, Interest_Volatility=0, Mean_Reversion=0)
        if product == UL
        else assets(tmp_path, sigma=0, rate=0)
    )
    zero = run_file(product, "zero", Capital={}, Guarantees=dict(g, Paths=4))
    run(plain)
    notes = run(zero).notes
    assert any("no market data" in note for note in notes)
    assert any("best estimate uses equal weights" in note for note in notes)
    tp = items(zero, TP)
    assert abs(tp[product, TV]) <= 1e-9 * abs(tp[product, "gross_best_estimate"])
    assert items(zero, "solvency_ii_capital") == pytest.approx(
        items(plain, "solvency_ii_capital"), rel=1e-9, abs=1e-8
    )


def frame(rates):
    n, m = rates.shape
    ids = np.repeat(np.arange(1, n + 1), m)
    months = np.tile(np.arange(m), n)
    return pl.DataFrame(dict(Scenario=ids, Month=months, Seed=7, roi=rates.ravel()))


def valuation(f, file, tmp_path, product, basis):
    cfg = json.loads(f.read_text())
    cfg["Inputs"]["Scenarios"] = dict(
        Source="parquet", Path=str(file), Settings=dict(Measure="risk_neutral")
    )
    plain = tmp_path / "plain.json"
    cfg.pop("Solvency_II")
    cfg.update(Run_Type="Valuation", Output_path=str(tmp_path / "plain"))
    plain.write_text(json.dumps(cfg))
    run(plain)
    table = pl.read_csv(tmp_path / "plain" / f"{product}_Base_aggregate_output.csv")
    today = table.filter(pl.col("Projection_Step") == 0).sort("Scenario")
    return today[f"MCEV_BEL_{basis}"].to_numpy()


def test_engine_floor_and_pairs(run_file, tmp_path):
    curve = tmp_path / "flat.csv"
    pl.DataFrame({"maturity": range(1, 61), "rate": 0.038}).write_csv(curve)
    f = run_file(UL, "floor", Curve={"Path": str(curve)}, Guarantees=G)
    cfg = json.loads(f.read_text())
    inputs = cfg["Inputs"]
    source = inputs["Replace"]["interest_rates"]
    target = tmp_path / "rates.csv"
    pl.read_csv(source["Path"]).with_columns(value=0.038).write_csv(target)
    source["Path"] = str(target)
    # Valuation masks future starts at step zero. Compare the policies already in force.
    source = inputs["Replace"]["policies_universal_life"]
    target = tmp_path / "active.csv"
    active = pl.col("Policy Start Date") <= cfg["Valuation_Date"]
    pl.read_csv(source["Path"]).filter(active).write_csv(target)
    source["Path"] = str(target)
    edit(f, Inputs=inputs)
    run(f)
    book, paths, values = sample(f)
    rates = np.array(book.rates)
    independent = factors(Guarantees.model_validate(dict(G, Paths=64)), rates, tmp_path)
    other = project_paths(
        book.report, book.factory, book.kernel, book.parameters, rates, independent
    )
    assert standard_error(values.net) < other.net[::2].std(ddof=1) / np.sqrt(32)
    file = tmp_path / "paths.parquet"
    data = frame((1 + rates) * paths.rates - 1)
    data = data.with_columns(
        reference_forward=pl.col("roi"), vroi=rates[1], ifrs_reference_forward=0.0
    )
    data.write_parquet(file)
    bel = -valuation(f, file, tmp_path, UL, "BE")
    np.testing.assert_allclose(values.net, bel, rtol=1e-9)
    tp = items(f, TP)
    assert tp[UL, "net_best_estimate"] == pytest.approx(paths.weights(32) @ bel, rel=1e-9)
    assert tp[UL, SE] == pytest.approx(paths.error(bel), rel=1e-9)
    cost = guarantee_cost(tmp_path / "plain.json", output=tmp_path / "cost")
    off = run_file(UL, "off", **cfg_block(f))
    source = inputs["Replace"]["product_parameters"]
    target = tmp_path / "parameters.csv"
    pl.read_csv(source["Path"]).with_columns(
        value=pl.when(pl.col("parameter") == "crediting_floor_applies")
        .then(0)
        .otherwise(pl.col("value"))
    ).write_csv(target)
    source["Path"] = str(target)
    run(edit(off, Inputs=inputs))
    high = run_file(
        UL, "high", **(cfg_block(f) | {"Guarantees": dict(G, Interest_Volatility=0.02)})
    )
    run(edit(high, Inputs=json.loads(f.read_text())["Inputs"]))
    assert items(off, TP)[UL, TV] < tp[UL, TV] < items(high, TP)[UL, TV]
    floor = (bel - sample(off)[2].net).mean()
    assert floor == pytest.approx(cost.cost, rel=1e-9)


def cfg_block(f):
    return json.loads(f.read_text())["Solvency_II"]


def test_file(run_file, tmp_path):
    f = run_file(UL, "gen", Guarantees=G)
    found = basis(load_run_config(f), f.parent)
    assert [t for _, t in found.paths.tests] == [1, 10, 30]
    rates = monthly_forwards(found.curve.basic, found.paths.rates.shape[1])
    data = frame((1 + rates) * found.paths.rates - 1)
    path = tmp_path / "rates.parquet"
    supplied = run_file(UL, "supplied", Guarantees={"Paths": 32, "File": str(path)})
    data.write_parquet(path)
    run(supplied)
    run(f)
    assert items(supplied, TP) == pytest.approx(items(f, TP), rel=1e-9)
    data.with_columns(roi=pl.Series(np.tile(rates, 32))).write_parquet(path)
    run(supplied)  # no volatility: the paths miss the curve by rounding alone
    assert items(supplied, TP)[UL, TV] == pytest.approx(0, abs=1e-6)
    for bad, match in [
        (data.with_columns(roi=pl.col("roi") + 1.005 ** (1 / 12) - 1), "maturity 1"),
        (data.with_columns(Weight=pl.col("Scenario") / 528), "equal weights"),
        (data.with_columns(extra=0), "one rate"),
        (data.head(10), "months"),
    ]:
        bad.write_parquet(path)
        with pytest.raises((InputError, ConfigError), match=match):
            check(supplied)


def test_capital(guarantee_book):
    f = guarantee_book
    count = cfg_block(f)["Guarantees"]["Paths_For_Capital"]
    book, paths, values = sample(f, count)
    weights = paths.weights(count)
    assert (np.ptp(weights) == 0) == (count == 4)
    curve = basis(load_run_config(f), f.parent).curve
    args = (book.report, book.factory, book.kernel, curve.basic, book.parameters)
    central = run_off(*args, years=6)
    measured = run_off(*args, years=6, paths=values)
    rates = np.array(book.rates)
    accounts = book.base[book.flows.guaranteed]
    original = np.array(book.values(book.base))[:, 0]

    def driver(t):
        return (accounts[:, t + 1 :] / np.cumprod(1 + rates[t + 1 :])).sum(axis=1)

    cases = changes(book.product, len(rates))
    losses = {key: [] for key in [*cases, "mass"]}
    result = run(f)
    assert any("capital uses equal" in note for note in result.notes) == (count == 4)
    table = pl.read_csv(f.parent / "capital" / "solvency_ii_paths.csv")
    sides = {"interest_up": curve.up, "interest_down": curve.down}
    if book.product == LINK:
        sides["equity_type_1"] = curve.basic
        mc = book.report.contexts["mc"]
        book.report.contexts["mc"] = mc.model_copy(
            update={"params": {**mc.params, "mc_fund_return_source": 1}}
        )
        book.report.points = replace(
            book.report.points,
            frame=book.points.with_columns(
                pl.lit(0.0).alias(n) for n in book.points.columns if n.endswith("_Alpha")
            ),
        )

    def project(k, r, case=None):
        base = book.on_monthly_rates(((1 + r) * paths.rates[k] - 1).tolist())
        if not paths.assets and not case:
            return base
        sc = book.child.scenarios
        changed = {
            n: ((1 + np.array(book.rates)) * x[k] - 1)[None, :] for n, x in paths.assets.items()
        }
        book.child.scenarios = replace(sc, variables={**sc.variables, **changed})
        return book.grid(case)

    for side, spots in sides.items():
        changed = monthly_forwards(spots, len(rates))
        case = Case("equity", {"equity": Shock(0.39, 1.0)}) if side == "equity_type_1" else None
        net = [sum(n for _, n in book.values(project(k, changed, case))) for k in range(count)]
        actual = table.filter(pl.col("Item") == side).row(0, named=True)
        loss = net - values.net[:count]
        assert actual["MEAN"] == pytest.approx(weights @ loss, rel=1e-9)
        assert actual["STANDARD_ERROR"] == pytest.approx(paths.error(loss), rel=1e-9, abs=1e-8)
    totals, gross = [], []
    for k in range(len(paths.rates)):
        grid = project(k, rates)
        totals.append(_second_totals(grid, book.rates))
        gross.append(np.array(book.values(grid))[:, 0])
    full = paths.weights(len(paths.rates))
    tv = np.maximum(full @ gross - original, 0)
    scale = np.divide(tv, driver(0), out=np.zeros_like(tv), where=driver(0) > 0)
    ratio = (scale @ driver(60)) / (scale @ driver(0)) if scale.any() else 0
    _, recoverable, duration = full @ totals
    adjustment = second.default_adjustment(duration, cfg_block(f)["Reinsurer_Default_Probability"])
    assert (adjustment > 0) == (book.factory.code == "MADE" and book.product == UL)
    tp = items(f, TP)
    for item, amount in (
        ("recoverables_before_default", recoverable),
        ("reinsurance_recoverables", recoverable - adjustment),
    ):
        assert tp["All", item] == pytest.approx(amount, rel=1e-6, abs=1e-8)
    for k in range(count):
        book.base = project(k, rates)
        before = np.array(book.values(book.base))
        for name, case in cases.items():
            losses[name].append(np.array(book.values(book.grid(case))) - before)
        lives, paid = map(np.array, surrender_values(book))
        losses["mass"].append(
            np.where(lives[:, None] > 0, 0.4 * ((lives * paid)[:, None] - before), 0)
        )
    for name, rows in losses.items():
        delta = np.einsum("k,kpi->pi", weights, rows)
        expected = delta[(delta[:, 0] > 0) | (name == "expenses")].sum(axis=0)
        key = OUTPUT.get(name, name)
        for part, today in zip(("gross", "net"), expected, strict=True):
            base = getattr(central, part)[key]
            actual = getattr(measured, part)[key]
            assert actual[0] == pytest.approx(today, rel=1e-6, abs=1e-8)
            assert actual[5] == pytest.approx(
                base[5] + (today - base[0]) * ratio, rel=1e-6, abs=1e-8
            )
    base = central.exposures["best_estimate"]
    assert measured.exposures["best_estimate"][5] == pytest.approx(
        base[5] + (full @ np.sum(gross, axis=1) - base[0]) * ratio, rel=1e-9
    )


def test_movement_and_order(balance_book, tmp_path):
    g = dict(assets(tmp_path), Paths_For_Capital=4, Participating_Shares=EQ)
    products = ["TERM", LINK, "ACCIDENTAL_DEATH_RIDER", "PARTICIPATING", UL]
    opts = dict(products=products, Capital={}, roll=True)
    first, _ = balance_book("first", Balance_Sheet={}, Guarantees=g, **opts)
    opts.update(Balance_Sheet={"Opening_Run": first.name}, Guarantees=g)
    last, _ = balance_book("last", when="2026-12-31", **opts)
    notes = run(first).notes
    assert any("ret_gov_long" in note and "no volatility" in note for note in notes)
    assert not any("not included for PARTICIPATING" in note for note in notes)
    remarks = pl.read_csv(first.parent / "first" / f"{TP}.csv").filter(pl.col("Product") == "All")[
        "Remark"
    ][0]
    assert LINK not in remarks and "PARTICIPATING" not in remarks
    previous = numba.get_num_threads()
    try:
        for size, threads in [(7, 1), (8192, 2)]:
            numba.set_num_threads(threads)
            order = products if threads == 1 else products[::-1]
            out = str(last.parent / str(size))
            run(edit(last, Batch_Size=size, Products_to_run=order, Output_path=out))
    finally:
        numba.set_num_threads(previous)
    for file in (last.parent / "7").glob("solvency_ii*.csv"):
        assert file.read_bytes() == (last.parent / "8192" / file.name).read_bytes()
    closing = last.with_name("7.json")
    steps = {
        i: a for (p, i), a in items(closing, "solvency_ii_own_funds_movement").items() if p == "All"
    }
    assert items(first, TP)["TERM", "paths"] == 0
    assert steps[TV] == pytest.approx(items(first, TP)["All", TV] - items(closing, TP)["All", TV])
    assert steps.pop("closing_own_funds") == pytest.approx(sum(steps.values()), rel=1e-9)
    edit(first, Solvency_II=dict(cfg_block(first), Guarantees=None))
    with pytest.raises(ConfigError, match="both dates"):
        check(last)


def test_refuse(run_file, tmp_path):
    bad = dict(Paths=[2, 5], Paths_For_Capital=[2, 5, 34], Seed=[None, -1], File=["rates.parquet"])
    bad.update(Assets=["vol.csv"], Correlations=["corr.csv"])
    bad.update(Interest_Volatility=[-1, None], Mean_Reversion=[-1, None])
    for key, values in bad.items():
        for value in values:
            with pytest.raises(ConfigError, match="Guarantees"):
                check(run_file(UL, "invalid", Guarantees=G | {key: value}))
    with pytest.raises(ConfigError, match=UL):
        check(run_file("TERM", "none", Guarantees=G))

    g = assets(tmp_path, names=(EQ,))
    for settings, key in [
        (G, "Assets"),
        (dict(g, Interest_Volatility=0.01), "Interest_Volatility"),
        (g, "interest_rate"),
    ]:
        with pytest.raises((InputError, ConfigError), match=key):
            check(run_file(LINK, "bad", Guarantees=settings))


@pytest.mark.parametrize("rho", [0.4, -0.4])
def test_formula(run_file, tmp_path, rho):
    f = run_file(LINK, f"put{rho}", Guarantees=dict(assets(tmp_path, rho), Paths=2000))
    g = single_premium(f, tmp_path)
    row = check(f).points.frame.row(0, named=True)
    t = row["Policy_Term"] * 12 - row["Duration_in_Months"]
    run(f)
    tp = items(f, TP)
    m = MonthlyScheme.build(0.05, 0.01, 0)
    c = m.l10 + m.l00 * m.slope * np.r_[0, np.cumsum(m.decay ** np.arange(t - 1))]
    s = np.sqrt(
        2 * convexity(0.05, 0.01, t).sum()
        + 0.18**2 * t / 12
        + 2 * rho * 0.18 / np.sqrt(12) * sum(c)
    )
    gp = g / np.prod(1 + monthly_forwards(basis(load_run_config(f), f.parent).curve.basic, t + 1))
    stock = row["Fund_1_Value"]
    h = np.log(gp / stock) / s
    phi = NormalDist().cdf
    exact = gp * phi(h + s / 2) - stock * phi(h - s / 2) - max(gp - stock, 0)
    value, error = tp[LINK, TV], tp[LINK, SE]
    assert tp[LINK, "gross_best_estimate"] - value == pytest.approx(max(stock, gp), rel=1e-9)
    assert abs(value - exact) < 4 * error < 0.2 * exact


def test_law_and_weights(tmp_path):
    g = assets(tmp_path)

    def draw(count):
        return factors(Guarantees.model_validate(dict(g, Paths=count)), np.zeros(372), tmp_path)

    small, medium, paths = map(draw, (8, 32, 2000))
    np.testing.assert_array_equal(small.rates, medium.rates[:8])
    simple = Guarantees.model_validate(dict(G, Seed=g["Seed"]))
    np.testing.assert_array_equal(medium.rates, factors(simple, np.zeros(372), tmp_path).rates)
    for name, x in small.assets.items():
        np.testing.assert_array_equal(x, medium.assets[name][:8])
    draws = np.stack([_draws(g["Seed"], j, 371)[:, 0] for j in range(1, 1001)])
    logs = np.log([x[:, 1:] for x in paths.assets.values()])
    np.testing.assert_allclose(logs.mean(axis=(1, 2)), -(0.18**2) / 24, atol=1e-14)
    np.testing.assert_allclose(logs.var(axis=(1, 2)), 0.18**2 / 12, rtol=0.01)
    corr = np.corrcoef([draws.ravel(), *logs[:, ::2].reshape(2, -1)])
    np.testing.assert_allclose(corr, 0.4 + 0.6 * np.eye(3), atol=0.006)
    w = paths.weights(2000)
    x = np.stack([v for (n, _), v in paths.tests.items() if n == "discount_ratio"])
    np.testing.assert_allclose([w.sum(), *(x @ w)], 1, rtol=0, atol=1e-12)
    z = np.column_stack([np.ones(1000), x.reshape(3, -1, 2).mean(axis=2).T - 1])
    y = paths.assets[EQ].prod(axis=1)
    fit, residuals, p, _ = np.linalg.lstsq(z, y.reshape(-1, 2).mean(axis=1), rcond=1e-9)
    assert w @ y == pytest.approx(fit[0], abs=1e-12)
    assert paths.error(y) == pytest.approx(
        np.sqrt(residuals[0] / (1000 - p) * 2 * (w @ w)), rel=1e-12
    )
    np.testing.assert_array_equal(paths.weights(4), 0.25)
    assert paths.error(y[:4]) == standard_error(y[:4])


def test_linked_file(run_file, tmp_path):
    g = assets(tmp_path)
    f = run_file(LINK, "generated", Guarantees=g)
    book, paths, values = sample(f)
    rates = (1 + np.array(book.rates)) * paths.rates - 1
    data = frame(rates)
    file = tmp_path / "linked.parquet"
    supplied = run_file(LINK, "given", Guarantees=dict(Paths=32, File=str(file)))
    data.write_parquet(file)
    with pytest.raises(ConfigError, match="ret_"):
        check(supplied)
    data.with_columns(ret_eq_large=0.2).write_parquet(file)
    with pytest.raises(InputError, match="ret_eq_large.*maturity 1"):
        check(supplied)
    returns = {n: ((1 + rates) * paths.assets.get(n, 1) - 1).ravel() for n in SCENARIO_ASSETS}
    data = data.with_columns(**returns)
    data.write_parquet(file)
    np.testing.assert_allclose(sample(supplied)[2].net, values.net, rtol=1e-9)
    data.with_columns(reference_forward=pl.col("roi"), vroi=pl.col("roi")).write_parquet(file)
    param = pl.col("parameter") == "mc_fund_return_source"
    changed_inputs(
        f,
        {
            "product_parameters": {"value": pl.when(param).then(1.0).otherwise(pl.col("value"))},
            "ul_funds": {
                "value": pl.when(pl.col("field") == "alpha").then(0.0).otherwise(pl.col("value"))
            },
        },
    )
    with pytest.raises(ConfigError, match="mc_fund_return_source"):
        check(f)
    bel = valuation(f, file, tmp_path, LINK, "MC")
    np.testing.assert_allclose(values.net, bel, rtol=1e-9)
