"""Independent checks of the Solvency II time value and its run-off."""

import json
from dataclasses import replace

import numpy as np
import polars as pl
import pytest
import second_calculation as second
import second_time_value as tv
from conftest import assets, single_premium
from projected import EVERY, OUTPUT, Case, Projection, Shock, changes, expected_life

from avk.api import run
from avk.runs.config import load_run_config
from avk.runs.solvency_ii import basis

UNIVERSAL, LINKED = "UNIVERSAL_LIFE", "UNIT_LINKED"
NAMES = ("ret_eq_large", "ret_eq_mid", "ret_corp_bond")
RETURNS = (*NAMES, "ret_eq_small", "ret_eq_global", "ret_gov_long", "ret_gov_short",
           "ret_money_market", "ret_gold", "ret_real_assets")  # fmt: skip
VOL = (0.13, 0.11, 0.08)
CORR = np.array(
    [[1, 0.5, -0.6, 0.2], [0.5, 1, -0.2, 0.1], [-0.6, -0.2, 1, -0.1], [0.2, 0.1, -0.1, 1]]
)
A, SIGMA = 0.05, 0.02
GUARANTEES = dict(Seed=7, Interest_Volatility=SIGMA, Mean_Reversion=A)
EVERY_CHANGE = (*EVERY, "equity_type_1")


def arrays(config):
    return basis(load_run_config(config), config.parent).paths


def asset_settings(folder, vol=VOL, corr=CORR):
    names = ("interest_rate", *NAMES[: len(vol)])
    settings = assets(folder)
    pl.DataFrame(dict(variable=names, volatility=[SIGMA, *vol])).write_csv(settings["Assets"])
    rows = [(x, y, corr[i, j]) for i, x in enumerate(names) for j, y in enumerate(names)]
    table = pl.DataFrame(rows, schema=("risk", "other", "value"), orient="row")
    table.write_csv(settings["Correlations"])
    return settings


def sampled_check(values, expected):
    error = tv.standard_error(values)
    assert abs(values.mean() - expected) <= 4.5 * error, (values.mean(), expected, error)


@pytest.mark.parametrize("a,linked", [(0.0, False), (A, False), (A, True)])
def test_path_law(run_file, tmp_path, a, linked):
    settings = asset_settings(tmp_path) if linked else dict(GUARANTEES, Mean_Reversion=a)
    p = LINKED if linked else UNIVERSAL
    paths = arrays(run_file(p, f"generator-{a}", Guarantees=dict(settings, Paths=20000)))
    y = np.log(paths.rates[:, :361])
    assert y.shape == (20000, 361)
    np.testing.assert_array_equal(y[:, 0], 0)
    m = tv.mean(np.arange(361), a, SIGMA)
    assert np.max(abs(tv.pair_means(y) - np.diff(m, prepend=0))) <= 1e-15
    for ratio in tv.path_test(-y).values():
        sampled_check(ratio, 1)
    centered = y.cumsum(axis=1) - m
    for left, right in ((12, 12), (120, 120), (360, 360), (120, 360)):
        sampled_check(centered[:, left] * centered[:, right], tv.covariance(left, right, a, SIGMA))
    if not linked:
        return
    shocks, load = [], tv.rate_covariance(12, A, SIGMA)
    total = y[:, 1:].reshape(-1, 30, 12).sum(axis=2)
    for i, (name, vol) in enumerate(zip(NAMES, VOL, strict=True), 1):
        x = paths.assets[name][:, :361]
        np.testing.assert_array_equal(x[:, 0], 1)
        for ratio in tv.path_test(np.log(x)).values():
            sampled_check(ratio, 1)
        s = vol / np.sqrt(12)
        z = (np.log(x[:, 1:]) + s * s / 2) / s
        assert np.max(abs(tv.pair_means(z))) <= 1e-13
        sampled_check(((x[:, 1:] - 1) ** 2).mean(axis=1), np.expm1(s * s))
        for j, other in enumerate(shocks, 1):
            sampled_check((z * other).mean(axis=1), CORR[i, j])
        shocks.append(z)
        # Correlation with the latent endpoint innovation implies these observable covariances.
        for offset in (0, 11):
            sampled_check((z[:, offset::12] * total).mean(axis=1), CORR[0, i] * load[offset])


def supplied(path, rates, linked, count):
    vol, corr = (VOL, CORR) if linked else ((), np.eye(1))
    samples = tv.simulate(count, len(rates) - 1, A, SIGMA, corr, vol, 7)
    y, x = (np.stack(s, axis=1) for s in zip(*samples, strict=True))
    y = np.pad(y, ((0, 0), (1, 0)))
    x = np.exp(np.pad(x, ((0, 0), (1, 0), (0, 0)))).transpose(2, 0, 1)
    # Every class with a column in the file is tested, also one that earns the path's rate.
    factors = (
        {k: np.ones_like(y) for k in RETURNS} | dict(zip(NAMES, x, strict=True)) if linked else {}
    )
    roi = np.expm1(np.log1p(rates) + y)
    columns = {"roi": roi}
    if linked:
        columns.update({k: (1 + roi) * factors[k] - 1 for k in RETURNS})
    index = dict(Scenario=np.repeat(np.arange(1, count+1), len(rates)), Seed=7,
                 Month=np.tile(np.arange(len(rates)), count))  # fmt: skip
    pl.DataFrame(index | {k: v.ravel() for k, v in columns.items()}).write_parquet(path)
    return y, factors


def project(book, rates, cases, month=0, factors=None):
    book.base = book.on_monthly_rates(rates.tolist())
    if book.product == LINKED and factors is not None:
        child = book.child
        returns = {k: ((1 + rates) * factors.get(k, 1) - 1)[None, :] for k in RETURNS}
        variables = dict(child.scenarios.variables) | returns
        child.scenarios = replace(child.scenarios, variables=variables)
        mc = child.contexts["mc"]
        mc = mc.model_copy(update={"params": {**mc.params, "mc_fund_return_source": 1}})
        child.contexts = {**child.contexts, "mc": mc}
        points = book.points.with_columns(pl.col("^.*_Alpha$") * 0)
        child.points = replace(child.points, frame=points)
        book.base = book.grid(None)
    values = {"base": np.asarray(book.values(book.base, month))}
    for name, case in cases.items():
        if month:
            shocks = {k: replace(s, start=(s.start or 1)+month, end=(s.end or book.months)+month)
                      for k, s in case.shocks.items()}  # fmt: skip
            case = replace(case, shocks=shocks)
        values[name] = np.asarray(book.values(book.grid(case), month))
    if book.product == LINKED and factors is not None and cases:
        shocked = book.grid(Case("equity", {"equity": Shock(0.39, 1)}))
        unit_change = shocked["unit_reserve"][:, :1] - book.base["unit_reserve"][:, :1]
        values["equity_type_1"] = np.asarray(book.values(shocked)) - unit_change
    return values


def collect(book, rates, y, factors, weights, cap, cases, stressed=()):
    central = project(book, rates, {})["base"]
    paid, count = tv.surrender(book.base, 0, book.product == LINKED), 2 * len(cap.w)
    returns = [{k: x[i] for k, x in factors.items()} for i in range(len(y))]

    def project_paths(curve, n, shocks):
        monthly = np.expm1(np.log1p(curve) + y[:n])
        return [project(book, r, shocks if i < count else {}, factors=f)
                for i, (r, f) in enumerate(zip(monthly, returns[:n], strict=True))]  # fmt: skip

    rows = project_paths(rates, len(y), cases)
    base = np.array([r["base"] for r in rows])
    moved = {k: np.array([r[k] for r in rows[:count]]) for k in rows[0] if k != "base"}
    raw = tv.losses(base[:count], moved, paid, cap.mean, EVERY_CHANGE)
    for name, curve in stressed:
        changed = np.array([r["base"] for r in project_paths(curve, count, {})])
        raw[name] = (changed - base[:count])[..., 1].sum(axis=1)
    return base.sum(axis=1), weights.mean(base[..., 0]) - central[:, 0], raw


def capital(raw):
    return expected_life({"disability": 0, "revision": 0, **{k: max(v, 0) for k, v in raw.items()}})


def runoff(book, rates, cases, time, raw, cap):
    project(book, rates, {})
    grid, linked = book.base, book.product == LINKED
    account = grid["unit_reserve" if linked else "account_end_in_force"]
    driver = tv.guarantee_driver(time, account, rates)
    premium = grid["premium_income"].sum(axis=0)
    ports = ("acquisition_cost", "expense_outgo", "claim_expenses")
    expense = sum(grid[k].sum(axis=0) for k in ports) if linked else np.zeros_like(premium)
    cash = ("mc_net_cf", "unit_reserve") if linked else (*ports, "premium_income", "benefit_outgo")
    active = np.any([grid[k] != 0 for k in cash], axis=(0, 1))
    yearly, financials = [], []
    for month in range(0, len(rates), 12):
        moved = {k: v[None] for k, v in project(book, rates, cases, month).items()}
        base = moved.pop("base")
        paid = tv.surrender(book.base, month, linked)
        yearly.append(tv.losses(base, moved, paid, lambda v: v[0], EVERY_CHANGE))
        start, end = max(1, month - 11), max(13, month + 1)
        p, q = premium[start:end].sum(), premium[max(1, month - 23) : max(13, month - 11)].sum()
        amounts = (0, 0, 0, expense[start:end].sum()) if linked else (base[..., 0].sum(), p, q, 0)
        financials.append((*amounts, active[month + 1 :].any()))
    delta = {k: cap.mean(raw[k]) - v.item() for k, v in yearly[0].items()}
    return driver, delta, yearly, np.array(financials), 0 if linked else time.sum()


def margin(parts, spots, old):
    financials, rows = sum(p[3] for p in parts), {}
    for y, (gross, p, q, expense, active) in enumerate(financials):
        ratios = [tv.runoff_ratio(part[0], y) for part in parts]  # each product has its own
        extra = [
            {k: v * r for k, v in part[1].items()} for part, r in zip(parts, ratios, strict=True)
        ]
        raw = tv.add([*(part[2][y] for part in parts), *extra])
        time = sum(part[4] * r for part, r in zip(parts, ratios, strict=True))
        life = capital({k: v.item() for k, v in raw.items()})["life"]
        expenses = expense if active else 0
        rows[y,] = tv.margin_row(life, gross + time, p, q, expenses, spots[y], y, old)
    return rows, sum(row[-1] for row in rows.values())


def compare(out, table, keys, fields, expected, scale, failures):
    frame = pl.read_csv(out / f"solvency_ii_{table}.csv").select(*keys, *fields)
    n = len(keys)
    actual = {row[:n]: row[n:] for row in frame.iter_rows()}
    missing = expected.keys() - actual.keys()
    extra = actual.keys() - expected.keys() if table != "capital" else set()
    if missing or extra:
        failures.append((table, "missing", missing, "extra", extra))
    for key in actual.keys() & expected.keys():
        for field, got, want in zip(fields, actual[key], expected[key], strict=True):
            unit = field in ("POLICIES", "PATHS") or key[-1] == "paths"
            if abs(got - want) > 1e-6 * abs(want) + 1e-8 * (1 if unit else scale):
                failures.append((table, key, field, got, float(want)))


@pytest.mark.parametrize("products,old,count,prefix,fit", [
    ((UNIVERSAL,), False, 24, 24, (True, True)),
    ((UNIVERSAL,), True, 32, 4, (True, False)),
    ((LINKED,), False, 32, 16, (False, False)),
    ((LINKED,), True, 32, 16, (True, False)),
    ((UNIVERSAL, LINKED), False, 32, 16, (False, False)),
], ids=["universal-new", "universal-old", "linked-new", "linked-old", "combined"])  # fmt: skip
def test_whole_run(run_file, curve, tmp_path, products, old, count, prefix, fit):
    linked = LINKED in products
    path, out = tmp_path / "paths.parquet", tmp_path / "result"
    g = dict(File=str(path)) if old else asset_settings(tmp_path) if linked else GUARANTEES
    options = dict(Rule_Version="before_2027" if old else "from_2027", Capital={},
                   Guarantees=dict(g, Paths=count, Paths_For_Capital=prefix))  # fmt: skip
    if old:
        options["Volatility_Adjustment"] = "published"
    configs = [run_file(p, "reference", **options) for p in products]
    inputs = [json.loads(f.read_text()) for f in configs]
    config = inputs[0]
    if linked:
        funds = inputs[-1]["Inputs"]["Replace"]["ul_funds"]
        field = pl.col("field")
        other = field.str.starts_with("w_") & ~field.is_in([k.replace("ret_", "w_") for k in NAMES])
        cash = pl.when(other).then(pl.col("value")).otherwise(0).sum().over("key")
        value = pl.when(field == "w_money_market").then(cash).when(other).then(0).otherwise("value")
        target = tmp_path / "funds.csv"
        pl.read_csv(funds["Path"]).with_columns(value=value).write_csv(target)
        funds["Path"] = str(target)
        configs[-1].write_text(json.dumps(inputs[-1]), encoding="utf-8")
    if len(products) > 1:
        a, b = [item["Inputs"]["Replace"] for item in inputs]
        params = [pl.read_csv(i["product_parameters"]["Path"]).filter(pl.col("product") == p)
                  for i, p in zip((a, b), products, strict=True)]  # fmt: skip
        target = tmp_path / "parameters.csv"
        pl.concat(params).write_csv(target)
        config["Inputs"]["Replace"] = b | a
        config["Inputs"]["Replace"]["product_parameters"]["Path"] = str(target)
    config.update(Products_to_run=list(products), Output_path=str(out))
    combined = tmp_path / "run.json"
    combined.write_text(json.dumps(config), encoding="utf-8")
    names = ("rate", "rate_with_adjustment", "rate_up", "rate_down")
    basic, adjusted, up, down = pl.read_csv(curve).select(*names).to_numpy().T
    adjustment = adjusted - basic if old else 0
    months = config["Projection_Term"] * 12
    curves = (basic, basic + adjustment, up + adjustment, down + adjustment)
    base_rates, rates, up, down = [np.array(second.monthly_rates(s, months)) for s in curves]
    if old:
        y, factors = supplied(path, rates, linked, count)
    else:
        paths = arrays(combined)
        y, factors = np.log(paths.rates), paths.assets
    tests = {k: tv.path_test(np.log(v)) for k, v in factors.items()}
    tests["discount_ratio"] = tv.path_test(-y)
    controls = np.column_stack(list(tests["discount_ratio"].values()))
    weights, cap = tv.Weights(controls), tv.Weights(controls[:prefix])
    assert (weights.fitted, cap.fitted) == fit
    run(combined)
    results, parts = {}, []
    stressed = (("interest_up", up), ("interest_down", down))
    for product, f in zip(products, configs, strict=True):
        book = Projection(f, basic)
        cases = changes(product, months)
        base, time, raw = collect(book, rates, y, factors, weights, cap, cases, stressed)
        basic_result = (base, time, raw)
        if old:
            basic_result = collect(book, base_rates, y, factors, weights, cap, cases)
        basic_base, basic_time, basic_raw = basic_result
        parts.append(runoff(book, base_rates, cases, basic_time, basic_raw, cap))
        results[product] = (base, time.sum(), raw, basic_base, book.policies)
    annual, cost = margin(parts, basic, old)
    standalone = np.array([margin([part], basic, old)[1] for part in parts])
    shares = dict(zip(products, cost * standalone / standalone.sum(), strict=True)) | {"All": cost}
    base, time, raw, basic_base, policies = zip(*results.values(), strict=True)
    results["All"] = (sum(base), sum(time), tv.add(raw), sum(basic_base), sum(policies))
    provisions, risks = {}, {}
    path_rows = {("All", k, t//12): (count, v.mean(), tv.standard_error(v))
                 for k, checks in tests.items() for t, v in checks.items()}  # fmt: skip
    for product, (base, time, raw, basic_base, policies) in results.items():
        gross, net = weights.mean(base)
        error, basic_net = weights.error(base[:, 0]), weights.mean(basic_base)[1]
        items = tv.provisions(gross, net, basic_net, shares[product], time, error, count)
        provisions.update({(product, k): (policies, v) for k, v in items.items()})
        for k, v in raw.items():
            path_rows[product, OUTPUT.get(k, k), None] = (prefix, cap.mean(v), cap.error(v))
        amounts = capital({k: cap.mean(v) for k, v in raw.items()})
        risks.update({(product, OUTPUT.get(k, k)): (v,) for k, v in amounts.items()})
    risks["All", "interest"] = (max(amounts["interest_up"], amounts["interest_down"]),)
    risks["All", "equity"] = (amounts.get("equity_type_1", 0),)
    failures, item = [], ("Product", "Item")
    tables = [
        ("technical_provisions", item, ("POLICIES", "AMOUNT"), provisions, gross),
        ("paths", (*item, "Maturity"), ("PATHS", "MEAN", "STANDARD_ERROR"), path_rows, 1),
        ("capital", item, ("AMOUNT",), risks, gross),
        ("risk_margin", ("Projection_Year",), ("CAPITAL", "TIME_FACTOR", "DISCOUNT_FACTOR",
                                              "COST_OF_CAPITAL"), annual, gross),
    ]  # fmt: skip
    for table, keys, fields, rows, scale in tables:
        compare(out, table, keys, fields, rows, scale, failures)
    assert not failures, failures


@pytest.mark.parametrize("rho,vol", [(0.5, 0.13), (-0.6, 0.23)])
def test_bond(run_file, curve, tmp_path, rho, vol):
    corr = np.array([[1, rho], [rho, 1]])
    settings = dict(asset_settings(tmp_path, (vol,), corr), Paths=2000)
    config = run_file(LINKED, "bond", Guarantees=settings)
    strike = single_premium(config, tmp_path)
    book = Projection(config, pl.read_csv(curve)["rate"].to_numpy())
    months = int(book.points["Policy_Term"][0] * 12 - book.points["Duration_in_Months"][0])
    pv = strike / np.prod(1 + np.array(book.rates[1 : months + 1]))
    fund = book.base["unit_reserve"][0, 0]
    closed = tv.guarantee(fund, pv, months, A, SIGMA, vol, rho)
    run(config)
    frame = pl.read_csv(config.parent / "bond" / "solvency_ii_technical_provisions.csv")
    output = dict(frame.filter(pl.col("Product") == "All").select("Item", "AMOUNT").iter_rows())
    engine, error = output["gross_best_estimate"] - fund, output["standard_error_of_time_value"]
    y, x = np.zeros(200000), np.zeros(200000)
    for rate, share in tv.simulate(len(y), months, A, SIGMA, corr, (vol,), 13):
        y += rate
        x += share[:, 0]
    payoff = np.maximum(pv * np.exp(-y) - fund * np.exp(x), 0)
    se = tv.standard_error(payoff)
    assert abs(closed - engine) <= 4 * error
    assert abs(closed - payoff.mean()) <= 4 * se
