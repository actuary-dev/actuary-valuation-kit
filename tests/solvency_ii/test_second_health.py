"""Independent checks of whole Solvency II runs with health business."""

import json
from datetime import date
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import second_calculation as second
import second_capital as cap
from projected import OUTPUT, Projection, expected_life, expected_losses
from second_health import (
    MASS_ACCIDENT_WEIGHTS,
    basic_requirement,
    catastrophes,
    health_capital,
    rider_losses,
    underwriting,
)
from test_requirement import book_duration

from avk.api import run
from avk.runs.solvency_ii_life import run_off

VERSIONS = ("before_2027", "from_2027")
RIDERS = tuple(MASS_ACCIDENT_WEIGHTS)
DISABILITY = "DISABILITY_RIDER"
CRITICAL_ILLNESS = "CRITICAL_ILLNESS_RIDER"
LATER_YEARS = (1, 5, 10)
MIXED = ("TERM", *RIDERS)
NAMED = ("ACCIDENTAL_DEATH_RIDER", DISABILITY)
DEFAULT, TAX, TAX_LIMIT, FLOOR, ACCIDENT_RATIO = 0.001, 0.25, 100_000.0, 1000.0, 0.002


@pytest.fixture(scope="module")
def equity_file(tmp_path_factory):
    path = tmp_path_factory.mktemp("health-assets") / "assets.csv"
    path.write_text(
        "asset,class,market_value,credit_quality_step,nominal,coupon,payments_per_year,maturity\n"
        "Shares,equity_type_1,60000,,,,,\n"
        "Other shares,equity_type_2,20000,,,,,\n"
        "Bank,cash,40000,,,,,\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture(scope="module")
def health_runs(run_file, curve, equity_file, tmp_path_factory):
    rates = pl.read_csv(curve)
    basic = np.array(rates["rate"])
    folder = tmp_path_factory.mktemp("second-health")
    cached = {}

    def prepare(products, version, future=False):
        key = (products, version, future)
        if key in cached:
            return cached[key]
        named = NAMED if products == MIXED else products
        capital = {
            "Health": {"Products": list(named), "Mass_Accident_Ratio": ACCIDENT_RATIO},
            "Group_Business": list(named),
            "Assets": str(equity_file),
            "Tax_Rate": TAX,
            "Net_Deferred_Tax_Liability": TAX_LIMIT,
            "Minimum_Capital_Floor": FLOOR,
        }
        label = f"{'-'.join(products)}-{version}-{future}"
        configs, inputs = {}, {}
        for product in products:
            source = run_file(
                product,
                label,
                Rule_Version=version,
                Reinsurer_Default_Probability=DEFAULT,
                Capital=capital,
            )
            config = json.loads(source.read_text(encoding="utf-8"))
            parts = config["Inputs"]["Replace"]
            policy_key = next(name for name in parts if name.startswith("policies"))
            policies = pl.read_csv(parts[policy_key]["Path"])
            start = pl.col("Policy Start Date")
            if future:
                policies = policies.head(1).with_columns(
                    pl.lit("2026-01-01").alias("Policy Start Date")
                )
            else:
                policies = policies.filter(start <= config["Valuation_Date"])
            path = folder / f"{label}-{product}.csv"
            policies.write_csv(path)
            parts[policy_key]["Path"] = str(path)
            inputs.update(parts)
            projection_capital = config["Solvency_II"]["Capital"]
            if product in named:
                projection_capital["Health"]["Products"] = [product]
                projection_capital["Group_Business"] = [product]
            else:
                del projection_capital["Health"]
                projection_capital["Group_Business"] = []
            configs[product] = config

        books, shifts = {}, {}
        for product, data in configs.items():
            single = folder / f"{label}-{product}.json"
            single.write_text(json.dumps(data), encoding="utf-8")
            books[product] = Projection(single, basic)
            shifts[product] = [
                sum(n for _, n in shifted.values(shifted.base))
                for name in ("rate_up", "rate_down")
                for shifted in (Projection(single, np.array(rates[name])),)
            ]
        output = folder / label
        config = {
            **config,
            "Products_to_run": list(products),
            "Inputs": {"Replace": inputs},
            "Output_path": str(output),
        }
        config["Solvency_II"]["Capital"] = capital
        path = folder / f"{label}.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        run(path)
        cached[key] = output, books, shifts, basic.tolist()
        return cached[key]

    return prepare


def csv_items(output: Path, table: str):
    rows = pl.read_csv(output / f"solvency_ii_{table}.csv").select("Product", "Item", "AMOUNT")
    items = {(product, item): amount for product, item, amount in rows.iter_rows()}
    assert len(rows) == len(items)
    return items


def check_figures(actual, expected, best):
    errors = []
    for key in sorted(actual.keys() | expected.keys()):
        got, want = actual.get(key), expected.get(key)
        scale = abs(best[key[0]])
        if got is None or want is None or not abs(got - want) <= 1e-6 * abs(want) + 1e-8 * scale:
            errors.append(f"{key}: AVK {got!r}, second calculation {want!r}")
    assert not errors, "\n" + "\n".join(errors)


def event_amounts(book, year):
    """Expected gross and ceded payments on the next month's insured event."""
    month, grid = 12 * year, book.base
    if month + 1 == book.months:
        return np.zeros(book.policies), np.zeros(book.policies)
    valued = book.report.config.valuation_date
    year_end = date(valued.year + year, valued.month, valued.day)
    starts = book.points["Policy Start Date"].cast(pl.Date)
    lives = grid["lives_end"][:, month] * (starts <= year_end).to_numpy()
    benefit = "reinsured_benefit" if book.product in RIDERS else "sum_assured"
    return lives * grid[benefit][:, month + 1], lives * grid["reins_sum_assured"][:, month + 1]


def total_losses(losses, empty):
    return {name: sum(row[name] for row in losses) for name in empty}


def modules(books, named):
    life_losses, gross_life_losses, health_losses, gross_health_losses = [], [], [], []
    accident = pandemic = gross_accident = gross_pandemic = 0.0
    for book in books:
        if book.product not in named:
            life_losses.append(expected_losses(book, share=0.4, revision=False))
            gross_life_losses.append(expected_losses(book, share=0.4, revision=False, gross=True))
            continue
        net, gross = rider_losses(book, 0)
        health_losses.append(net)
        gross_health_losses.append(gross)
        paid, ceded = event_amounts(book, 0)
        a, p = catastrophes(book.product, float((paid - ceded).sum()), ACCIDENT_RATIO)
        ga, gp = catastrophes(book.product, float(paid.sum()), ACCIDENT_RATIO)
        accident += a
        pandemic += p
        gross_accident += ga
        gross_pandemic += gp

    empty = dict.fromkeys(
        ("mortality", "longevity", "disability", "expenses", "revision", "up", "down", "mass"),
        0.0,
    )
    life_items = {**empty, "catastrophe": 0.0}
    life = expected_life(total_losses(life_losses, life_items))
    gross_life = expected_life(total_losses(gross_life_losses, life_items))["life"]
    losses = total_losses(health_losses, empty)
    lapse, slt, cat, health = health_capital(losses, accident, pandemic)
    gross_health = health_capital(
        total_losses(gross_health_losses, empty), gross_accident, gross_pandemic
    )[-1]
    rows = {
        **{OUTPUT.get(name, name): value for name, value in life.items()},
        **{f"health_{OUTPUT.get(name, name)}": value for name, value in losses.items()},
        "health_lapse": lapse,
        "health_like_life": slt,
        "health_catastrophe": cat,
        "health_mass_accident": accident,
        "health_pandemic": pandemic,
        "health": health,
    }
    return rows, underwriting(gross_life, gross_health)


def expected_capital(books, shifts, named, version, *, whole):
    rows, gross_underwriting = modules(books, named)
    gross = net = adjustment = car = premiums = 0.0
    for book in books:
        values = book.values(book.base)
        gross += sum(g for g, _ in values)
        net += sum(n for _, n in values)
        adjustment += second.default_adjustment(
            sum(book_duration(book, i) for i in range(book.policies)), DEFAULT
        )
        paid, ceded = event_amounts(book, 0)
        car += sum(
            max(d - r - n, 0.0) for d, r, (_, n) in zip(paid, ceded, values, strict=True) if d > 0
        )
        premiums += float(book.base["premium_income"][:, 1:13].sum())
    up, down = (sum(values[i] for values in shifts) - net for i in range(2))
    interest, worse = cap.interest(up, down, up, down)
    rows.update(interest_up=max(up, 0.0), interest_down=max(down, 0.0))
    if not whole:
        # Product rows carry their own underwriting module and liability market shocks.
        is_health = books[0].product in named
        return {
            **{
                item: value
                for item, value in rows.items()
                if item.startswith("health") == is_health
                or item in ("interest_up", "interest_down")
            },
            "equity_type_1": 0.0,
        }, gross
    equity1, equity2 = 60_000 * 0.39, 20_000 * 0.49
    equity = cap.equity(equity1, equity2)
    market = cap.market(interest, equity, 0.0, worse, version)
    lgd = cap.reinsurer_lgd(
        gross - net, gross_underwriting, underwriting(rows["life"], rows["health"])
    )
    default = cap.default([(lgd, DEFAULT), (40_000, cap.bank_pd(None))])
    bscr = basic_requirement(market, default, rows["life"], rows["health"])
    operational = cap.operational(bscr, premiums, 0, premiums, 0, gross, 0, 0)
    tax = cap.tax_relief(bscr, 0.0, operational, TAX, TAX_LIMIT)
    scr = bscr + operational - tax
    linear = 0.021 * max(net + adjustment, 0.0) + 0.0007 * car
    rows.update(
        interest=interest,
        equity_type_1=equity1,
        equity_type_2=equity2,
        equity=equity,
        spread=0.0,
        market=market,
        default=default,
        basic_requirement=bscr,
        relief_from_bonuses=0.0,
        operational=operational,
        relief_from_deferred_tax=-tax,
        solvency_capital_requirement=scr,
        capital_at_risk=car,
        mcr_linear=linear,
        mcr_combined=min(max(linear, 0.25 * scr), 0.45 * scr),
        minimum_capital_requirement=cap.mcr(0, 0, 0, net + adjustment, car, scr, FLOOR),
    )
    return rows, gross


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("products", [(rider,) for rider in RIDERS] + [MIXED])
def test_capital(health_runs, products, version):
    output, books, shifts, _ = health_runs(products, version)
    named = NAMED if products == MIXED else products
    expected, best = {}, {}
    for code in (*products, "All"):
        selected = products if code == "All" else (code,)
        rows, best[code] = expected_capital(
            [books[p] for p in selected],
            [shifts[p] for p in selected],
            named,
            version,
            whole=code == "All",
        )
        expected.update({(code, item): amount for item, amount in rows.items()})
    check_figures(csv_items(output, "capital"), expected, best)


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("product", (DISABILITY, CRITICAL_ILLNESS))
def test_later_losses_and_risk_margin(health_runs, version, product):
    output, books, _, spots = health_runs((product,), version)
    book = books[product]
    runoff = run_off(
        book.report, book.factory, book.kernel, np.asarray(spots), book.parameters, years=11
    )
    actual, expected, scales, capital = {}, {}, {}, {}
    for year in range((book.months - 1) // 12 + 1):
        month = 12 * year
        g, net = map(sum, zip(*book.values(book.base, month), strict=True))
        scales[str(year)] = g
        if month + 1 == book.months:
            capital[year] = 0.0
            break
        net_losses, gross_losses = rider_losses(book, year, life_catastrophe=year in LATER_YEARS)
        if year in LATER_YEARS:
            for side, losses in (("net", net_losses), ("gross", gross_losses)):
                for name, loss in losses.items():
                    item = OUTPUT.get(name, name)
                    key = (str(year), f"{side} {item}")
                    actual[key] = float(getattr(runoff, side)[item][year])
                    expected[key] = loss
        paid, ceded = event_amounts(book, year)
        health = health_capital(
            net_losses, *catastrophes(product, float((paid - ceded).sum()), ACCIDENT_RATIO)
        )[-1]
        gross_health = health_capital(
            gross_losses, *catastrophes(product, float(paid.sum()), ACCIDENT_RATIO)
        )[-1]
        lgd = cap.reinsurer_lgd(g - net, gross_health, health)
        bscr = basic_requirement(0, cap.default([(lgd, DEFAULT)]), 0, health)
        end = max(month, 12)
        premiums = book.base["premium_income"]
        p = float(premiums[:, end - 11 : end + 1].sum())
        q = float(premiums[:, end - 23 : end - 11].sum()) if end > 12 else p
        capital[year] = bscr + cap.operational(bscr, p, 0, q, 0, g, 0, 0)
    reported = dict(
        pl.read_csv(output / "solvency_ii_risk_margin.csv")
        .select("Projection_Year", "CAPITAL")
        .iter_rows()
    )
    provisions = csv_items(output, "technical_provisions")
    margin = second.risk_margin(list(capital.values()), spots, version)
    for year in (0, *LATER_YEARS):
        key = (str(year), "CAPITAL")
        actual[key], expected[key] = reported[year], capital[year]
    for code in (product, "All"):
        key = (code, "risk_margin")
        actual[key], expected[key], scales[code] = provisions[key], margin, scales["0"]
    check_figures(actual, expected, scales)


@pytest.mark.parametrize("version", VERSIONS)
def test_catastrophes_exclude_a_policy_before_its_start(health_runs, version):
    output, books, _, _ = health_runs((DISABILITY,), version, future=True)
    book = books[DISABILITY]
    assert book.base["premium_income"].sum() > 0
    assert book.base["reinsured_benefit"][0, 1] > book.base["reins_sum_assured"][0, 1]
    figures = csv_items(output, "capital")
    for code in (DISABILITY, "All"):
        for item in ("health_mass_accident", "health_pandemic"):
            assert figures[code, item] == 0.0
