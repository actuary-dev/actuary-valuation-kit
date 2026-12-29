"""The time value of guarantees, calculated a second time from the method page alone."""

import json
from dataclasses import replace

import numpy as np
import polars as pl
import pytest
import second_calculation as second
import second_time_value as tv
from projected import EVERY, OUTPUT, Projection, changes, expected_life

from avk.api import run
from avk.runs.config import load_run_config
from avk.runs.solvency_ii import basis

PRODUCT = "UNIVERSAL_LIFE"
CODES = (PRODUCT, "All")
GUARANTEES = dict(Seed=7, Interest_Volatility=0.02, Mean_Reversion=0.05)


def factors(config):
    return np.asarray(basis(load_run_config(config), config.parent).paths)


@pytest.mark.parametrize("a", [0.0, 0.05])
def test_generator(run_file, a):
    sigma = 0.01
    settings = dict(Paths=20000, Seed=7, Interest_Volatility=sigma, Mean_Reversion=a)
    config = run_file(PRODUCT, f"generator-{a}", Guarantees=settings)
    y = np.log(factors(config))
    assert y.shape[0] == 20000
    np.testing.assert_array_equal(y[:, 0], 0)
    t = np.arange(y.shape[1])
    monthly_mean = np.diff(tv.mean(t, a, sigma), prepend=0)
    # Taking logs of rounded exp(Y) factors introduces floating-point error.
    assert np.max(np.abs(tv.pair_means(y) - monthly_mean)) <= 1e-15
    sums = y.cumsum(axis=1)
    for maturity, (average, error) in tv.path_test(-sums, 360).items():
        assert abs(average - 1) <= 4.5 * error, maturity
    centered = sums - tv.mean(t, a, sigma)
    for left, right in [(12, 12), (120, 120), (360, 360), (120, 360)]:
        product = centered[:, left] * centered[:, right]
        assert abs(product.mean() - tv.covariance(left, right, a, sigma)) <= (
            4.5 * tv.standard_error(product)
        ), (left, right)


def project(book, rates, cases, month=0):
    book.base = book.on_monthly_rates(rates.tolist())
    values = {"base": book.values(book.base, month)}
    for name, case in cases.items():
        if month:
            shocks = {}
            for key, shock in case.shocks.items():
                end = min(book.months - 1, (shock.end or book.months) + month)
                shocks[key] = replace(shock, start=(shock.start or 1) + month, end=end)
            case = replace(case, shocks=shocks)
        values[name] = book.values(book.grid(case), month)
    return {name: np.array(value) for name, value in values.items()}


def losses(values, surrender):
    base = values["base"]
    ordinary = {k: tv.policy_loss(base, v, k in EVERY) for k, v in values.items() if k != "base"}
    return {**ordinary, "mass": tv.mass_lapse(base, surrender, 0.4)}


def central_losses(values, grid, month):
    surrender = grid["surrender_value_pp"][:, month] * grid["lives_end"][:, month]
    return losses({k: v[None] for k, v in values.items()}, surrender)


def capital(values):
    return expected_life(
        {"disability": 0, "revision": 0, **{name: max(value, 0) for name, value in values.items()}}
    )


def margin(book, rates, spots, central, base, today, cases, old):
    account = book.base["account_end_in_force"]
    initial = tv.driver(account, rates, 0)
    today_gross = base[..., 0].sum(axis=1).mean()
    central_gross = central["base"][:, 0].sum()
    premiums = book.base["premium_income"].sum(axis=0)
    initial_losses = central_losses(central, book.base, 0)
    result = {}
    for year, rate in enumerate(spots[: book.months // 12]):
        month = year * 12
        values = project(book, rates, cases, month) if year else central
        current = central_losses(values, book.base, month)
        exposure = tv.driver(account, rates, month)
        moved = {
            k: tv.later_value(v[0], today[k].mean(), initial_losses[k][0], exposure, initial)
            for k, v in current.items()
        }
        life = capital(moved)["life"]
        gross = tv.later_value(
            values["base"][:, 0].sum(), today_gross, central_gross, exposure, initial
        )
        p = premiums[max(1, month - 11) : max(13, month + 1)].sum()
        q = premiums[max(1, month - 23) : max(13, month - 11)].sum()
        result[year,] = tv.margin_row(life, gross, p, q, rate, year, old)
    return result


def compare(out, table, keys, columns, expected, failures, scale):
    frame = pl.read_csv(out / f"solvency_ii_{table}.csv")
    actual = {
        tuple(row[: len(keys)]): row[len(keys) :]
        for row in frame.select(*keys, *columns).iter_rows()
    }
    if table == "capital":
        actual = {key: value for key, value in actual.items() if key in expected}
    assert actual.keys() == expected.keys(), (table, actual.keys() ^ expected.keys())
    for key, wanted in expected.items():
        for column, got, want in zip(columns, actual[key], wanted, strict=True):
            row_scale = 1 if column == "POLICIES" else scale
            if abs(got - want) > 1e-6 * abs(want) + 1e-8 * row_scale:
                failures.append((table, key, column, got, float(want)))


@pytest.mark.parametrize("old", [False, True], ids=["from_2027", "before_2027"])
def test_whole_run(run_file, curve, tmp_path, old):
    spots = pl.read_csv(curve)
    basic, adjusted, up, down = (
        spots[k].to_numpy() for k in ("rate", "rate_with_adjustment", "rate_up", "rate_down")
    )
    version = "before_2027" if old else "from_2027"
    path = tmp_path / "paths.parquet"
    settings = dict(File=str(path)) if old else dict(Paths_For_Capital=8, **GUARANTEES)
    options = dict(Rule_Version=version, Capital={}, Guarantees=dict(Paths=24, **settings))
    if old:
        options.update(Volatility_Adjustment="published", Reinsurer_Default_Probability=0.004)
    config = run_file(PRODUCT, version, **options)
    months = json.loads(config.read_text())["Projection_Term"] * 12

    def monthly(annual):
        return np.array(second.monthly_rates(annual, months))

    adjustment = adjusted - basic if old else 0
    rates, basic_rates = monthly(basic + adjustment), monthly(basic)
    if old:
        y = tv.paired_y(24, months, 0.05, 0.02, 7)
        paths_file = dict(Scenario=np.repeat(np.arange(1, 25), months), Seed=7)
        paths_file.update(Month=np.tile(np.arange(months), 24), roi=tv.path_rates(rates, y).ravel())
        pl.DataFrame(paths_file).write_parquet(path)
    else:
        y = np.log(factors(config))
    run(config)
    out = config.parent / version
    book = Projection(config, basic)
    cases = changes(PRODUCT, months)
    count = 24 if old else 8

    def paths(monthly_rates, shocks):
        rows = [
            project(book, rate, shocks if k < count else {})
            for k, rate in enumerate(tv.path_rates(monthly_rates, y))
        ]
        return {name: np.array([row[name] for row in rows if name in row]) for name in rows[0]}

    today = paths(rates, cases)
    base = today["base"]
    today["base"] = base[:count]
    central = project(book, rates, cases)
    surrender = book.base["lives_end"][:, 0] * book.base["surrender_value_pp"][:, 0]
    sampled = losses(today, surrender)
    for name, curve_rates in (("interest_up", up), ("interest_down", down)):
        moved = paths(monthly(curve_rates + adjustment), {})["base"][:count]
        sampled[name] = (moved - base[:count])[:, :, 1].sum(axis=1)
    if not old:
        central_gains = np.array([central[k][:, 0] - central["base"][:, 0] for k in cases])
        path_gains = np.array([(today[k] - base[:count]).mean(axis=0)[:, 0] for k in cases])
        # One policy at least gains on the central path and loses on the mean of the paths.
        assert (central_gains * path_gains < 0).any()

    basic_paths = paths(basic_rates, cases) if old else {**today, "base": base}
    basic_central = project(book, basic_rates, cases)
    basic_base = basic_paths["base"]
    basic_losses = losses({k: basic_paths[k][:count] for k in ("base", *cases)}, surrender)
    annual = margin(book, basic_rates, basic, basic_central, basic_base, basic_losses, cases, old)
    rm, basic_net = sum(row[-1] for row in annual.values()), basic_base[..., 1].sum(axis=1).mean()
    gross, time, error = tv.best_estimate(base[:, :, 0].sum(axis=1), central["base"][:, 0].sum())
    np.testing.assert_array_equal(base[..., 0], base[..., 1])
    provisions = tv.provisions(gross, gross, basic_net, rm, time, error, 24)
    provision_rows = {(p, k): (book.policies, v) for p in CODES for k, v in provisions.items()}
    path_rows = {}
    for t, (average, se) in tv.path_test(-y.cumsum(axis=1), (months - 1) // 12 * 12).items():
        assert abs(average - 1) <= 4 * se
        path_rows["All", "discount_ratio", t // 12] = (24, average, se)
    for k, v in sampled.items():
        for p in CODES:
            path_rows[p, OUTPUT.get(k, k), None] = (count, v.mean(), tv.standard_error(v))
    amounts = capital({k: v.mean() for k, v in sampled.items()})
    risks = {(p, OUTPUT.get(k, k)): (v,) for p in CODES for k, v in amounts.items()}
    risks["All", "interest"] = (max(amounts["interest_up"], amounts["interest_down"]),)
    failures = []
    item = ("Product", "Item")
    compare(
        out, "technical_provisions", item, ("POLICIES", "AMOUNT"), provision_rows, failures, gross
    )
    path_fields = ("PATHS", "MEAN", "STANDARD_ERROR")
    compare(out, "paths", (*item, "Maturity"), path_fields, path_rows, failures, 1)
    compare(out, "capital", item, ("AMOUNT",), risks, failures, gross)
    annual_fields = ("CAPITAL", "TIME_FACTOR", "DISCOUNT_FACTOR", "COST_OF_CAPITAL")
    compare(out, "risk_margin", ("Projection_Year",), annual_fields, annual, failures, gross)
    assert not failures, failures
