"""Universal life on identical paths through Valuation and Solvency II."""

import json
import shutil

import numba
import numpy as np
import polars as pl
import pytest
import second_calculation as second
from balance_reference import items
from conftest import edit
from projected import OUTPUT, Projection, changes, surrender_values
from test_best_estimate import _second_totals

from avk.api import ConfigError, check, guarantee_cost, run
from avk.extend.create import new_package
from avk.extend.packages import on_trial, read_package
from avk.runs.config import load_run_config
from avk.runs.solvency_ii import _kernel, basis
from avk.runs.solvency_ii_curve import monthly_forwards
from avk.runs.solvency_ii_life import run_off
from avk.runs.solvency_ii_paths import factors, project_paths, standard_error
from avk.runs.solvency_ii_settings import Guarantees
from avk.runs.valuation import kernel_label
from avk.runtime.errors import InputError

UL = "UNIVERSAL_LIFE"
G = dict(Paths=32, Seed=7, Mean_Reversion=0.05, Interest_Volatility=0.01)
TV = "time_value_of_guarantees"
TP = "solvency_ii_technical_provisions"
TREATY = """
    @override
    def reins_sum_assured(self, t):
        return 50000.0

    @override
    def reins_premiums(self, t):
        return 2.0 * self.lives_begin(t) * (t > 0)

    @override
    def reins_recoveries(self, t):
        return 50000.0 * self.deaths(t)
"""


def sample(f, capital=0):
    found = basis(load_run_config(f), f.parent)
    book = Projection(f, found.curve.basic)
    paths = found.paths
    args = book.report, book.factory, book.kernel, book.parameters
    values = project_paths(*args, np.array(book.rates), paths, capital, 0.4)
    return book, paths, values


def test_zero(run_file):
    plain = run_file(UL, "plain", Capital={})
    zero = run_file(
        UL, "zero", Capital={}, Guarantees=dict(G, Interest_Volatility=0, Mean_Reversion=0)
    )
    run(plain)
    run(zero)
    tp = items(zero, TP)
    assert abs(tp[UL, TV]) <= 1e-9 * abs(tp[UL, "gross_best_estimate"])
    assert items(zero, "solvency_ii_capital") == pytest.approx(
        items(plain, "solvency_ii_capital"), rel=1e-9, abs=1e-8
    )


def frame(rates):
    n, m = rates.shape
    ids = np.repeat(np.arange(1, n + 1), m)
    months = np.tile(np.arange(m), n)
    return pl.DataFrame(dict(Scenario=ids, Month=months, Seed=7, roi=rates.ravel()))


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
    independent = factors(Guarantees.model_validate(dict(G, Paths=64)), rates, tmp_path)[::2]
    other = project_paths(
        book.report, book.factory, book.kernel, book.parameters, rates, independent
    )
    assert standard_error(values.net) < other.net.std(ddof=1) / np.sqrt(len(other.net))
    file = tmp_path / "paths.parquet"
    data = frame((1 + rates) * paths - 1)
    data = data.with_columns(
        reference_forward=pl.col("roi"), vroi=rates[1], ifrs_reference_forward=0.0
    )
    data.write_parquet(file)
    inputs["Scenarios"] = dict(
        Source="parquet", Path=str(file), Settings=dict(Measure="risk_neutral")
    )
    plain = tmp_path / "plain.json"
    cfg.pop("Solvency_II")
    cfg.update(Run_Type="Valuation", Output_path=str(tmp_path / "plain"))
    plain.write_text(json.dumps(cfg))
    run(plain)
    table = pl.read_csv(tmp_path / "plain" / f"{UL}_Base_aggregate_output.csv")
    bel = -table.filter(pl.col("Projection_Step") == 0).sort("Scenario")["MCEV_BEL_BE"].to_numpy()
    np.testing.assert_allclose(values.net, bel, rtol=1e-9)
    tp = items(f, TP)
    assert tp[UL, "net_best_estimate"] == pytest.approx(bel.mean(), rel=1e-9)
    error = bel.reshape(-1, 2).mean(axis=1).std(ddof=1) / 4
    assert tp[UL, "standard_error_of_time_value"] == pytest.approx(error, rel=1e-9)
    cost = guarantee_cost(plain, output=tmp_path / "cost")
    off = run_file(UL, "off", **cfg_block(f))
    inputs.pop("Scenarios")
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
    floor = tp[UL, "net_best_estimate"] - items(off, TP)[UL, "net_best_estimate"]
    assert floor == pytest.approx(cost.cost, rel=1e-9)


def cfg_block(f):
    return json.loads(f.read_text())["Solvency_II"]


def test_file(run_file, tmp_path):
    f = run_file(UL, "gen", Guarantees=G)
    found = basis(load_run_config(f), f.parent)
    assert list(found.tests) == [1, 10, 30]
    rates = monthly_forwards(found.curve.basic, found.paths.shape[1])
    data = frame((1 + rates) * found.paths - 1)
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


@pytest.fixture(params=[UL, "MADE"])
def capital_file(request, run_file, curve, tmp_path, monkeypatch):
    """Universal life, and a user's own product made from it that a treaty covers."""
    block = dict(Capital={}, Guarantees=dict(G, Paths_For_Capital=4))
    if request.param == UL:
        yield run_file(UL, "capital", **block)
        return
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", str(tmp_path / "extensions.json"))
    folder = new_package(tmp_path, "made", UL)
    formulas = folder / "src" / "avk_ext_made" / "formulas.py"
    text = formulas.read_text(encoding="utf-8").rstrip()
    text = text.replace("\n\nfrom avk", "\n\nfrom avk.model.lang import override\nfrom avk", 1)
    formulas.write_text(text + "\n" + TREATY, encoding="utf-8")
    f = shutil.copy(folder / "example" / "run.json", folder / "example" / "capital.json")
    block |= {"Currency": "INR", "Curve": {"Path": str(curve)}}
    block["Reinsurer_Default_Probability"] = 0.004
    with on_trial(read_package(folder)):
        yield edit(
            f, Run_Type="SolvencyII", Solvency_II=block, Output_path=str(f.parent / "capital")
        )


def test_capital(capital_file):
    f = capital_file
    book, paths, values = sample(f, 4)
    curve = basis(load_run_config(f), f.parent).curve
    kernel = _kernel(book.factory, "cpu", capital=True)
    args = (book.report, book.factory, kernel, curve.basic, book.parameters)
    central = run_off(*args, years=6)
    measured = run_off(*args, years=6, paths=values)
    rates = np.array(book.rates)
    book.kernel = kernel
    book.names["account"] = kernel_label(kernel, "account_end_in_force", "be")
    accounts = book.grid(None)["account"].sum(axis=0)

    def driver(t):
        return (accounts[t + 1 :] / np.cumprod(1 + rates[t + 1 :])).sum()

    ratio = driver(60) / driver(0)
    cases = changes(UL, len(rates))
    losses = {key: [] for key in [*cases, "mass"]}
    run(f)
    table = pl.read_csv(f.parent / "capital" / "solvency_ii_paths.csv")
    for side, spots in {"interest_up": curve.up, "interest_down": curve.down}.items():
        changed = monthly_forwards(spots, len(rates))
        net = []
        for row in paths[:4]:
            grid = book.on_monthly_rates(((1 + changed) * row - 1).tolist())
            net.append(sum(n for _, n in book.values(grid)))
        actual = table.filter(pl.col("Item") == side)["MEAN"][0]
        assert actual == pytest.approx(np.mean(net - values.net[:4]), rel=1e-9)
    totals = []
    for row in paths:
        grid = book.on_monthly_rates(((1 + rates) * row - 1).tolist())
        totals.append(_second_totals(grid, book.rates))
    _, recoverable, duration = np.mean(totals, axis=0)
    probability = cfg_block(f)["Reinsurer_Default_Probability"]
    adjustment = second.default_adjustment(duration, probability)
    assert (adjustment > 0) == (book.factory.code == "MADE")
    tp = items(f, TP)
    for item, amount in (
        ("recoverables_before_default", recoverable),
        ("reinsurance_recoverables", recoverable - adjustment),
    ):
        assert tp["All", item] == pytest.approx(amount, rel=1e-6, abs=1e-8)
    for row in paths[:4]:
        book.base = book.on_monthly_rates(((1 + rates) * row - 1).tolist())
        before = np.array(book.values(book.base))
        for name, case in cases.items():
            losses[name].append(np.array(book.values(book.grid(case))) - before)
        lives, paid = map(np.array, surrender_values(book))
        losses["mass"].append(
            np.where(lives[:, None] > 0, 0.4 * ((lives * paid)[:, None] - before), 0)
        )
    for name, rows in losses.items():
        delta = np.mean(rows, axis=0)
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
        base[5] + (values.gross.mean() - base[0]) * ratio, rel=1e-9
    )


def test_movement_and_order(balance_book):
    g = dict(G, Paths_For_Capital=4)
    opts = dict(products=("TERM", UL), Capital={}, roll=True)
    first, _ = balance_book("first", Balance_Sheet={}, Guarantees=g, **opts)
    opts.update(
        Balance_Sheet={"Opening_Run": first.name}, Guarantees=dict(g, Interest_Volatility=0.015)
    )
    last, _ = balance_book("last", when="2026-12-31", **opts)
    run(first)
    previous = numba.get_num_threads()
    try:
        for size, threads in [(7, 1), (8192, 2)]:
            numba.set_num_threads(threads)
            order = [UL, "TERM"] if threads == 1 else ["TERM", UL]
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


def test_refuse(run_file):
    bad = dict(Paths=[2, 5], Paths_For_Capital=[2, 5, 34], Seed=[None, -1], File=["rates.parquet"])
    bad.update(Interest_Volatility=[-1, None], Mean_Reversion=[-1, None])
    for key, values in bad.items():
        for value in values:
            with pytest.raises(ConfigError, match="Guarantees"):
                check(run_file(UL, "invalid", Guarantees=G | {key: value}))
    with pytest.raises(ConfigError, match=UL):
        check(run_file("TERM", "none", Guarantees=G))
