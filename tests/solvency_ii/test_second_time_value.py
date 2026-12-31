"""Independent checks of the Solvency II time value and its run-off."""

import json
from dataclasses import replace

import numpy as np
import polars as pl
import pytest
import second_calculation as second
import second_capital as sc
import second_time_value as tv
from conftest import assets, single_premium
from projected import EVERY, OUTPUT, Case, Projection, Shock, changes, expected_life

from avk.api import run
from avk.runs.config import load_run_config
from avk.runs.solvency_ii import basis
from avk.runs.stress_capital import _grids, _lower_batch
from avk.runs.valuation import kernel_label

UNIVERSAL, LINKED, PAR = "UNIVERSAL_LIFE", "UNIT_LINKED", "PARTICIPATING"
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


def asset_settings(folder, vol=VOL, corr=CORR):
    names = ("interest_rate", *NAMES[: len(vol)])
    settings = assets(folder)
    pl.DataFrame(dict(variable=names, volatility=[SIGMA, *vol])).write_csv(settings["Assets"])
    rows = [(x, y, corr[i, j]) for i, x in enumerate(names) for j, y in enumerate(names)]
    pairs = pl.DataFrame(rows, schema=("risk", "other", "value"), orient="row")
    pairs.write_csv(settings["Correlations"])
    return settings


def sampled_check(values, expected):
    error = tv.standard_error(values)
    assert abs(values.mean() - expected) <= 4.5 * error, (values.mean(), expected, error)


@pytest.mark.parametrize("a,linked", [(0.0, False), (A, False), (A, True)])
def test_path_law(run_file, tmp_path, a, linked):
    settings = asset_settings(tmp_path) if linked else dict(GUARANTEES, Mean_Reversion=a)
    p = LINKED if linked else UNIVERSAL
    f = run_file(p, f"generator-{a}", Guarantees=dict(settings, Paths=20000))
    paths = basis(load_run_config(f), f.parent).paths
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
        for offset in (0, 11):
            sampled_check((z[:, offset::12] * total).mean(axis=1), CORR[0, i] * load[offset])


def supplied(path, rates, linked, count):
    vol, corr = (VOL, CORR) if linked else ((), np.eye(1))
    samples = tv.simulate(count, len(rates) - 1, A, SIGMA, corr, vol, 7)
    y, x = (np.stack(s, axis=1) for s in zip(*samples, strict=True))
    y = np.pad(y, ((0, 0), (1, 0)))
    x = np.exp(np.pad(x, ((0, 0), (1, 0), (0, 0)))).transpose(2, 0, 1)
    factors = (
        {k: np.ones_like(y) for k in RETURNS} | dict(zip(NAMES, x, strict=True)) if linked else {}
    )
    roi = np.expm1(np.log1p(rates) + y)
    columns = {"roi": roi, **{k: (1 + roi) * x - 1 for k, x in factors.items()}}
    index = dict(Scenario=np.repeat(np.arange(1, count+1), len(rates)), Seed=7,
                 Month=np.tile(np.arange(len(rates)), count))  # fmt: skip
    pl.DataFrame(index | {k: v.ravel() for k, v in columns.items()}).write_parquet(path)
    return y, factors


def later(case, month, horizon):
    shocks = {k: replace(s, start=(s.start or 1)+month, end=(s.end or horizon)+month)
              for k, s in case.shocks.items()}  # fmt: skip
    return replace(case, shocks=shocks)


def project(book, rates, cases, month=0, factors=None):
    book.base = book.on_monthly_rates(rates.tolist())
    if book.product == LINKED and factors is not None:
        child = book.child
        returns = {k: ((1 + rates) * factors.get(k, 1) - 1)[None, :] for k in RETURNS}
        child.scenarios = replace(
            child.scenarios, variables={**child.scenarios.variables, **returns}
        )
        mc = child.contexts["mc"]
        mc = mc.model_copy(update={"params": {**mc.params, "mc_fund_return_source": 1}})
        child.contexts = {**child.contexts, "mc": mc}
        child.points = replace(
            child.points, frame=book.points.with_columns(pl.col("^.*_Alpha$") * 0)
        )
        book.base = book.grid(None)
    values = {"base": np.asarray(book.values(book.base, month))}
    for name, case in cases.items():
        changed = book.grid(later(case, month, book.months) if month else case)
        values[name] = np.asarray(book.values(changed, month))
    if book.product == LINKED and factors is not None and cases:
        shocked = book.grid(Case("equity", {"equity": Shock(0.39, 1)}))
        unit_change = shocked["unit_reserve"][:, :1] - book.base["unit_reserve"][:, :1]
        values["equity_type_1"] = np.asarray(book.values(shocked)) - unit_change
    return values


def collect(book, rates, y, factors, weights, cap, cases, stressed=()):
    count = 2 * len(cap.w)
    if book.product == PAR:
        central, grid, _ = par_project(book, rates, {})
        paid, central = central["sv"][0, :, 0], par_values(central)[0]

        def paths(curve, n, shocks):
            result, _, moved = par_project(book, curve, shocks, y[:n], factors[NAMES[0]][:n], count)
            fdb = weights.mean(tv.future_bonuses(result, grid, 0)) if shocks else 0
            return par_values(result), moved, fdb
    else:
        central = project(book, rates, {})["base"]
        paid = tv.surrender(book.base, 0, book.product == LINKED)

        def paths(curve, n, shocks):
            monthly = np.expm1(np.log1p(curve) + y[:n])
            rows = [project(book, r, shocks if i < count else {},
                            factors={k: x[i] for k, x in factors.items()})
                    for i, r in enumerate(monthly)]  # fmt: skip
            moved = {k: np.array([r[k] for r in rows[:count]]) for k in rows[0] if k != "base"}
            return np.array([r["base"] for r in rows]), moved, 0

    base, moved, fdb = paths(rates, len(y), cases)
    raw = tv.losses(base[:count], moved, paid, cap.mean, EVERY_CHANGE)
    for name, curve in stressed:
        changed, _, _ = paths(curve, count, {})
        raw[name] = (changed - base[:count])[..., 1].sum(axis=1)
    return base.sum(axis=1), weights.mean(base[..., 0]) - central[:, 0], raw, fdb


def par_values(result, month=0):
    return np.repeat(result["value"][..., month, None], 2, axis=-1)


def par_project(book, curve, cases, y=0, shares=1, count=1, month=0):
    for k in ("surrenders_active", "surrenders_paid_up", "q_monthly_be"):
        book.names[k] = kernel_label(book.kernel, k, "mc")
    grid = book.on_monthly_rates(curve.tolist())
    context = book.child.contexts["mc"]

    def p(k):
        return book.points[k].to_numpy()

    def scales(completed, year):
        def lookup(name, years, key):
            data = context.tables[name].table.values
            return data[(years - 1).clip(0, len(data) - 1), p(key)[:, None]]

        return (lookup("par_bonus_scales/terminal_in_force", completed, "Variant_Id"),
                lookup("par_bonus_scales/terminal_paid_up", completed, "Variant_Id"),
                lookup("par_gsv_scales", year, "Regime_Id"))  # fmt: skip

    rates = np.atleast_2d(np.expm1(np.log1p(curve) + y))
    shares = np.broadcast_to(shares, rates.shape)

    def value(g, n):
        return tv.participating(
            p,
            g,
            scales,
            curve,
            rates[:n],
            shares[:n],
            context.params,
        )

    result = value(grid, len(rates))
    moved = {}
    for name, case in cases.items():
        if name == "expenses":
            inflation = context.params["expense_inflation"]
            elapsed = np.arange(1, len(curve) - month)
            uplift = 1.1 * ((1 + inflation + 0.01) / (1 + inflation)) ** (elapsed / 12) - 1
            future = slice(month + 1, None)
            discount = result["discount"][:count]
            opening = (grid["acquisition_expense"] + grid["maintenance_expense"])[:, future]
            closing = grid["claim_expense_outgo"][:, future]
            # The participating expense stress is an addition to the cashflows.
            extra = opening * discount[..., month:-1] + closing * discount[..., future]
            loss = (extra * uplift).sum(axis=-1) / discount[..., month]
            moved[name] = par_values(result, month)[:count] + loss[..., None]
        else:
            shocked = book.grid(later(case, month, book.months)) if month else book.grid(case)
            moved[name] = par_values(value(shocked, count), month)
    return result, grid, moved


def capital(raw):
    return expected_life({"disability": 0, "revision": 0, **{k: max(v, 0) for k, v in raw.items()}})


def runoff(book, rates, cases, cap, time, raw, fdb):
    linked, par = book.product == LINKED, book.product == PAR
    if not par:
        book.base = book.on_monthly_rates(rates.tolist())
    central, grid, _ = par_project(book, rates, {}) if par else ({}, book.base, {})
    balance = "unit_reserve" if linked else "account_end_in_force"
    account = central["account"][0] if par else grid[balance]
    premium = grid["premium_income"].sum(axis=0)
    ports = ("acquisition_cost", "expense_outgo", "claim_expenses")
    expense = sum(grid[k].sum(axis=0) for k in ports) if linked else np.zeros_like(premium)
    cash = ("mc_net_cf", "unit_reserve") if linked else (*ports, "premium_income", "benefit_outgo")
    active = np.any([grid[k] != 0 for k in cash if k in grid], axis=(0, 1))
    yearly, financials, bonuses = [], [], []
    for month in range(0, len(rates), 12):
        if par:
            _, _, moved = par_project(book, rates, cases, month=month)
            base, paid = par_values(central, month), central["sv"][0, :, month]
            bonuses.append(tv.future_bonuses(central, grid, month).item())
        else:
            moved = {k: v[None] for k, v in project(book, rates, cases, month).items()}
            base = moved.pop("base")
            paid = tv.surrender(book.base, month, linked)
        yearly.append(tv.losses(base, moved, paid, lambda v: v[0], EVERY_CHANGE))
        start, end = max(1, month - 11), max(13, month + 1)
        p, q = premium[start:end].sum(), premium[max(1, month - 23) : max(13, month - 11)].sum()
        amounts = (0, 0, 0, expense[start:end].sum()) if linked else (base[..., 0].sum(), p, q, 0)
        financials.append((*amounts, active[month + 1 :].any()))
    delta = {k: cap.mean(raw[k]) - v.item() for k, v in yearly[0].items()}
    driver = tv.guarantee_driver(abs(time) if par else time, account, rates)
    return driver, delta, yearly, np.array(financials), 0 if linked else time.sum(), bonuses, fdb


def margin(parts, spots, old):
    rows = {}
    for y, (gross, p, q, expense, active) in enumerate(sum(part[3] for part in parts)):
        raw, shared, time, fdb = {}, {}, 0, 0
        for driver, delta, yearly, _, amount, bonuses, today in parts:
            ratio = 1 if y == 0 else driver[y] / driver[0] if driver[0] else 0
            losses = {k: v.item() + delta[k] * ratio for k, v in yearly[y].items()}
            raw = tv.add([raw, losses])
            time += amount * ratio
            if bonuses:
                shared, fdb = losses, max(bonuses[y] + (today - bonuses[0]) * ratio, 0)
        life, net, _ = bonus_capital(raw, shared, fdb)
        amount = life["life"] - sc.bonus_relief(life["life"], net["life"], fdb)
        amount += sc.operational(life["life"], p, 0, q, 0, gross + time, 0, expense * (active > 0))
        factor, discount = 1 if old else max(0.96**y, 0.5), (1 + spots[y]) ** (-y - 1)
        rows[y,] = amount, factor, discount, (0.06 if old else 0.0475) * factor * discount * amount
    return rows, sum(row[-1] for row in rows.values())


def bonus_capital(raw, shared, fdb):
    after = {k: sc.after_bonuses(v, shared.get(k, 0), 0.5, fdb) if k != "equity_type_1" else v
             for k, v in raw.items()}  # fmt: skip
    life, net = capital(raw), capital(after)
    lapse = ("up", "down", "mass")
    chosen = max(lapse, key=net.get)
    gross = expected_life(life | {k: 0 for k in lapse if k != chosen})
    return life | {k: gross[k] for k in ("lapse", "life")}, net, after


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


def participating_inputs(config, folder, policies=(3, 4, 6, 16, 18, 19, 21, 23)):
    for name, edit in (
        ("policies_par", lambda frame: frame[list(policies)]),
        ("par_bonus_rates", lambda frame: frame.with_columns(
            pl.when(pl.col("field") == "dynamic_bonus")
            .then((pl.col("key") == "PAR_ENDOWMENT").cast(float)).otherwise("value").alias("value")
        )),
    ):  # fmt: skip
        source = config["Inputs"]["Replace"][name]
        path = folder / f"{name}.csv"
        edit(pl.read_csv(source["Path"], infer_schema_length=None)).write_csv(path)
        source["Path"] = str(path)


def test_participating_months(run_file, curve, tmp_path):
    config = run_file(PAR, "one-policy")
    data = json.loads(config.read_text())
    participating_inputs(data, tmp_path, policies=(3,))
    config.write_text(json.dumps(data), encoding="utf-8")
    book = Projection(config, pl.read_csv(curve)["rate"].to_numpy())
    rates = np.array(book.rates)
    book.names.update({k: kernel_label(book.kernel, k, "mc") for k in (
        "as_close", "as_expected_value", "rb_rate_held",
    )})  # fmt: skip

    shares, y = np.ones_like(rates), np.zeros_like(rates)
    for central in (True, False):
        if not central:
            # Shares fall before the anniversary and recover after it. Interest also
            # moves, so using the path for the transfer or reference would change the result.
            shares[1], shares[13] = 0.85, 1 / 0.85
            y[1], y[13] = 0.001, -0.0005
        result, grid, _ = par_project(book, rates, {}, y=y, shares=shares)
        path_rates = np.expm1(np.log1p(rates) + y)
        if not central:
            weight = book.points["F_equity_weight"][0]
            fund = (1 + path_rates) * ((1 - weight) + weight * shares) - 1
            scenarios = book.child.scenarios
            child = replace(book.child, scenarios=replace(scenarios, variables={
                **scenarios.variables, "par_fund_return": fund[None, :],
            }))  # fmt: skip
            inputs = _lower_batch(child, book.kernel, book.parameters | {"mc_bonus_rule": 1}, 0, 1)
            grid = _grids(book.kernel, inputs, book.names, batch_size=1)
            assert result["held"][0, 0, 12] < result["held"][0, 0, 0]
        columns = {
            "asset": grid["as_close"],
            "held": grid["rb_rate_held"],
            "vest": grid["rb_vested"],
            "sv": grid["active_end"] * grid["sv_pp"] + grid["paid_up_end"] * grid["pup_sv_payable"],
            "benefits": grid["benefit_outgo"],
        }
        if not central:
            columns["reference"] = grid["as_expected_value"]
        for name, values in columns.items():
            np.testing.assert_allclose(
                values, result[name][0], rtol=1e-6, atol=1e-8 * abs(values).max(), err_msg=name
            )
        book.rates = path_rates.tolist()
        expected = np.asarray(book.values(grid))
        np.testing.assert_allclose(
            expected, par_values(result)[0], rtol=1e-6, atol=1e-8 * abs(expected).max()
        )


def test_bonus_sense():
    def time(returns, rule):
        held = tv.declare(0.038, 0.038, np.array(returns), 0.5, *rule)
        return np.mean(1000 * (1 + held)) - 1038

    rule, returns = (0.002, 0.001, 0.001, 0, 0.0385), [-0.02, 0.02]
    assert time([0, 0], rule) == 0
    demo = time(returns, rule)
    assert demo == pytest.approx(-0.75, abs=1e-8)
    assert abs(time(returns, (0.02, 0.02, 0.00001, 0, 0.5))) < abs(demo) / 100


@pytest.mark.parametrize("products,old,count,prefix,fit", [
    ((UNIVERSAL,), False, 24, 24, (True, True)),
    ((UNIVERSAL,), True, 32, 4, (True, False)),
    ((LINKED,), False, 32, 16, (False, False)),
    ((LINKED,), True, 32, 16, (True, False)),
    ((UNIVERSAL, LINKED), False, 32, 16, (False, False)),
    ((PAR,), False, 32, 16, None),
    ((PAR,), True, 32, 16, None),
    ((UNIVERSAL, LINKED, PAR), False, 32, 16, None),
], ids=["universal-new", "universal-old", "linked-new", "linked-old", "combined",
        "participating-new", "participating-old", "three-products"])  # fmt: skip
def test_whole_run(run_file, curve, tmp_path, products, old, count, prefix, fit):
    linked, par = LINKED in products, PAR in products
    path, out = tmp_path / "paths.parquet", tmp_path / "result"
    g = dict(File=str(path)) if old else asset_settings(tmp_path) if linked or par else GUARANTEES
    g = g | {"Participating_Shares": NAMES[0]} if par else g
    options = dict(Rule_Version="before_2027" if old else "from_2027",
                   Capital={"Bonus_Cut": 0.5} if par else {},
                   Guarantees=dict(g, Paths=count, Paths_For_Capital=prefix))  # fmt: skip
    options |= {"Volatility_Adjustment": "published"} if old else {}
    solo = options | dict(Capital={}, Guarantees={k: v for k, v in options["Guarantees"].items()
                                                 if k != "Participating_Shares"})  # fmt: skip
    configs = [run_file(p, "reference", **(options if p == PAR else solo)) for p in products]
    inputs = [json.loads(f.read_text()) for f in configs]
    if par:
        participating_inputs(inputs[products.index(PAR)], tmp_path)
    if linked:
        funds = inputs[products.index(LINKED)]["Inputs"]["Replace"]["ul_funds"]
        field = pl.col("field")
        other = field.str.starts_with("w_") & ~field.is_in([k.replace("ret_", "w_") for k in NAMES])
        cash = pl.when(other).then(pl.col("value")).otherwise(0).sum().over("key")
        value = pl.when(field == "w_money_market").then(cash).when(other).then(0).otherwise("value")
        target = tmp_path / "funds.csv"
        pl.read_csv(funds["Path"]).with_columns(value=value).write_csv(target)
        funds["Path"] = str(target)
    for path_config, data in zip(configs, inputs, strict=True):
        path_config.write_text(json.dumps(data), encoding="utf-8")
    config = inputs[0]
    config["Solvency_II"].update(options)
    if len(products) > 1:
        sources = [item["Inputs"]["Replace"] for item in inputs]
        params = [pl.read_csv(i["product_parameters"]["Path"]).filter(pl.col("product") == p)
                  for i, p in zip(sources, products, strict=True)]  # fmt: skip
        target = tmp_path / "parameters.csv"
        pl.concat(params).write_csv(target)
        merged = {k: v for source in reversed(sources) for k, v in source.items()}
        config["Inputs"]["Replace"] = merged | {
            "product_parameters": merged["product_parameters"] | {"Path": str(target)}
        }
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
        y, factors = supplied(path, rates, linked or par, count)
    else:
        paths = basis(load_run_config(combined), combined.parent).paths
        y, factors = np.log(paths.rates), paths.assets
    tests = {k: tv.path_test(np.log(v)) for k, v in factors.items()}
    tests["discount_ratio"] = tv.path_test(-y)
    controls = np.column_stack(list(tests["discount_ratio"].values()))
    weights, cap = tv.Weights(controls), tv.Weights(controls[:prefix])
    assert fit is None or (weights.fitted, cap.fitted) == fit
    results, parts, bonuses = {}, [], {}
    stressed = (("interest_up", up), ("interest_down", down))
    for product, f in zip(products, configs, strict=True):
        book = Projection(f, basic)
        cases = changes(product, months)
        current = collect(book, rates, y, factors, weights, cap, cases, stressed)
        base, time, raw, bonuses[product] = current
        assert product != PAR or time.sum() < 0
        basic_result = (
            collect(book, base_rates, y, factors, weights, cap, cases) if old else current
        )
        parts.append(runoff(book, base_rates, cases, cap, *basic_result[1:]))
        results[product] = (base, time.sum(), raw, basic_result[0], book.policies)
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
        rm = shares[product]
        zeros = ("recoverables_before_default", "default_adjustment", "reinsurance_recoverables")
        items = dict(dict.fromkeys(zeros, 0), gross_best_estimate=gross, net_best_estimate=net,
                     risk_margin=rm,
                     effect_of_volatility_adjustment=net-basic_net, technical_provisions=gross+rm,
                     net_technical_provisions=net+rm, time_value_of_guarantees=time,
                     paths=count, standard_error_of_time_value=error)  # fmt: skip
        provisions.update({(product, k): (policies, v) for k, v in items.items()})
        for k, v in raw.items():
            path_rows[product, OUTPUT.get(k, k), None] = (prefix, cap.mean(v), cap.error(v))
        losses = {k: cap.mean(v) for k, v in raw.items()}
        fdb = bonuses.get(PAR, 0) if product in (PAR, "All") else 0
        shared = {k: cap.mean(v) for k, v in results[PAR][2].items()} if fdb else {}
        amounts, net, after = bonus_capital(losses, shared, fdb)
        risks.update({(product, OUTPUT.get(k, k)): (v,) for k, v in amounts.items()})
    directions = ("interest_up", "interest_down")
    interest, worst = sc.interest(*(losses[k] for k in directions), *(after[k] for k in directions))
    equity = amounts.get("equity_type_1", 0)
    risks.update({("All", "interest"): (interest,), ("All", "equity"): (equity,)})
    if par:
        args = (equity, 0, worst, options["Rule_Version"])
        bscr = sc.bscr(sc.market(interest, *args), 0, amounts["life"])
        net_bscr = sc.bscr(sc.market(max(after["interest_" + worst], 0), *args), 0, net["life"])
        risks["All", "basic_requirement"] = (bscr,)
        risks["All", "relief_from_bonuses"] = (-sc.bonus_relief(bscr, net_bscr, bonuses[PAR]),)
    failures, item = [], ("Product", "Item")
    tables = [
        ("technical_provisions", item, ("POLICIES", "AMOUNT"), provisions, gross),
        ("paths", (*item, "Maturity"), ("PATHS", "MEAN", "STANDARD_ERROR"), path_rows, 1),
        ("capital", item, ("AMOUNT",), risks, gross),
        ("risk_margin", ("Projection_Year",), ("CAPITAL", "TIME_FACTOR", "DISCOUNT_FACTOR",
                                              "COST_OF_CAPITAL"), annual, gross),
    ]  # fmt: skip
    run(combined)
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
    assert abs(closed - engine) <= 4 * error
    assert abs(closed - payoff.mean()) <= 4 * tv.standard_error(payoff)
