"""The capital requirement of every product, in both rule versions, against a second calculation.

`second_capital.py` was written from section 4 of docs/solvency-ii.md alone. This file takes the
projected cashflows of `projected.py` through it to every figure of the capital table, and takes the
run's own capital for each later year apart again.
"""

from datetime import date
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import second_calculation as second
import second_capital as cap
from projected import OUTPUT, Projection, expected_life, expected_losses

from avk.api import ConfigError, check, run
from avk.model.measures.stress import Array
from avk.runs.cases import Case, Shock, case_parameters
from avk.runs.solvency_ii import SolvencyII
from avk.runs.solvency_ii_assets import read_assets, spread_fall
from avk.runs.solvency_ii_capital import default
from avk.runs.solvency_ii_cashflows import CASHFLOWS
from avk.runs.solvency_ii_life import LOSSES, RunOff, run_off
from avk.runs.solvency_ii_requirement import requirement, shared_margin
from avk.runs.solvency_ii_settings import CapitalSettings

HEADER = "asset,class,market_value,credit_quality_step,nominal,coupon,payments_per_year,maturity\n"
ASSETS = {
    "First Bank": ("cash", 90_000.0, 2, None),
    "Second Bank": ("cash", 40_000.0, None, None),
    "State loan": ("government_bond", 500_000.0, None, (520_000, 0.03, 1, date(2036, 6, 30))),
    "Loan": ("bond", 300_000.0, 3, (290_000, 0.05, 2, date(2041, 3, 15))),
    "Unrated loan": ("bond", 100_000.0, None, (130_000, 0.0, 4, date(2029, 12, 31))),
    "Shares": ("equity_type_1", 60_000.0, None, None),
    "Private shares": ("equity_type_2", 20_000.0, None, None),
}
SHARES, SYMMETRIC, DEFAULT, TAX = 0.39, -0.05, 0.002, 0.25
PAST = {
    "Premiums": 900_000.0,
    "Premiums_Year_Before": 500_000.0,
    "Unit_Linked_Premiums": 100_000.0,
    "Unit_Linked_Premiums_Year_Before": 90_000.0,
    "Unit_Linked_Expenses": 7_000.0,
}
# What an insured event costs in the next month: policies in force, and the amount for each.
AT_RISK = {
    "NONPAR_SAVINGS": (("lives_end", "death_benefit_pp"),),
    "UNIVERSAL_LIFE": (("lives_end", "death_benefit_pp"),),
    "DEFERRED_ANNUITY": (("lives_end", "death_benefit_pp"),),
    "IMMEDIATE_ANNUITY": (),
    "UNIT_LINKED": (("eligible_reserve_lives", "death_strain_pp"),),
    "PARTICIPATING": (("active_end", "death_benefit"), ("paid_up_end", "pup_death_payable")),
    "TERM": (("lives_end", "sum_assured"),),
    "CREDIT_LIFE": (("lives_end", "sum_assured"),),
}
RIDER_AT_RISK = (("lives_end", "reinsured_benefit"),)


@pytest.fixture(scope="module")
def assets(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("assets") / "assets.csv"
    lines = []
    for name, (kind, value, step, bond) in ASSETS.items():
        terms = ("", "", "", "") if bond is None else (*bond[:3], bond[3].isoformat())
        lines.append(",".join(map(str, (name, kind, value, "" if step is None else step, *terms))))
    path.write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")
    return path


def months_until(valued: date, repaid: date) -> int:
    """Every date here is on or before the valuation date's month end, except a month end."""
    return 12 * (repaid.year - valued.year) + repaid.month - valued.month


def asset_losses(valued: date, basic: list[float], up: list[float], down: list[float]):
    def fall(terms, value: float, scenario: list[float]) -> float:
        nominal, coupon, per_year, repaid = terms
        paid = cap.payments(months_until(valued, repaid), nominal, coupon, per_year)
        months = 12 * len(basic) + 1
        now, then = (second.monthly_rates(curve, months) for curve in (basic, scenario))
        return value - cap.bond_value(paid, value, now, then)

    bonds = [(value, step, kind, terms) for kind, value, step, terms in ASSETS.values() if terms]
    spread = 0.0
    for value, step, kind, (nominal, coupon, per_year, repaid) in bonds:
        if kind == "bond":
            paid = cap.payments(months_until(valued, repaid), nominal, coupon, per_year)
            spread += value * cap.spread_fall(cap.modified_duration(paid, value), step)
    rises, falls = (sum(fall(t, v, curve) for v, _, _, t in bonds) for curve in (up, down))
    return rises, falls, spread


def future_bonuses(book: Projection) -> float:
    """The bonuses that the with-profits policies have not been given yet."""
    if book.product != "PARTICIPATING":
        return 0.0
    grid, total, factor = book.base, 0.0, 1.0
    for t in range(1, book.months):
        factor /= 1 + book.rates[t]
        now = {name: values[:, t] for name, values in grid.items()}
        declared = grid["rb_vested"][:, 0]
        paid = now["deaths_active"] * (now["death_benefit"] - now["sa_on_death"] - declared)
        at_maturity = now["maturity_benefit"] - now["guaranteed_benefit"] + now["rb_vested"]
        paid = paid + now["maturities_active"] * (at_maturity - declared)
        ended = now["deaths_paid_up"] + now["maturities_paid_up"]
        paid = paid + ended * now["pup_rb_open"] * now["pup_tb_rate"]
        total += factor * float(paid.sum())
    return total


def capital_at_risk(book: Projection) -> float:
    grid, total = book.base, 0.0
    amounts = np.zeros(book.policies)
    for lives, benefit in AT_RISK.get(book.product, RIDER_AT_RISK):
        amounts = amounts + grid[lives][:, 0] * grid[benefit][:, 1]
    if "reins_sum_assured" in grid:
        amounts = amounts - grid["lives_end"][:, 0] * grid["reins_sum_assured"][:, 1]
    if book.product == "UNIT_LINKED":
        amounts = amounts + grid["unit_reserve"][:, 0]
    assert book.report.points is not None
    policies = book.report.points.frame
    start = next(name for name in policies.columns if name.lower() == "policy start date")
    started = (policies[start].cast(pl.Date) <= book.report.config.valuation_date).to_list()
    for amount, (_, N), now in zip(amounts, book.values(book.base), started, strict=True):
        if amount > 0 and now:
            total += max(float(amount) - N, 0.0)
    return total


def next_year(book: Projection, *columns: str) -> float:
    return float(sum(book.base[c][:, 1:13].sum() for c in columns if c in book.base))


@pytest.mark.parametrize("version", ["before_2027", "from_2027"])
@pytest.mark.parametrize("product", sorted(CASHFLOWS))
def test_every_figure_agrees_with_the_second_calculation(run_file, curve, assets, product, version):
    old, annuity = version == "before_2027", product.endswith("ANNUITY")
    linked, shared = product == "UNIT_LINKED", product == "PARTICIPATING"
    share_of_loss = 0.5 if shared else 0.0
    config = run_file(
        product,
        f"capital_{version}",
        Rule_Version=version,
        Reinsurer_Default_Probability=DEFAULT,
        Capital={
            "Group_Business": [] if old else [product],
            "Annuities_Open_To_Revision": [product] if annuity else [],
            "Assets": str(assets),
            "Symmetric_Adjustment": SYMMETRIC,
            "Bonus_Cut": share_of_loss,
            "Tax_Rate": TAX,
            "Net_Deferred_Tax_Liability": 1e4 if old else 1e12,
            "Minimum_Capital_Floor": 1e3,
            **({"Past_Years": PAST} if old else {}),
        },
    )
    result = run(config)
    out = config.parent / f"capital_{version}"
    frame = pl.read_csv(out / "solvency_ii_capital.csv")
    actual = {(p, i): a for p, i, a in frame.select("Product", "Item", "AMOUNT").iter_rows()}

    rates = pl.read_csv(curve)
    basic, up, down = (rates[name].to_list() for name in ("rate", "rate_up", "rate_down"))
    book = Projection(config, np.array(basic))
    before = book.values(book.base)
    G, N = (sum(value[side] for value in before) for side in (0, 1))
    scale = max(abs(G), 1.0)
    FDB = future_bonuses(book)

    # The life risks, for the product and for the run, which is the same business here.
    share = 0.40 if old else 0.70
    losses = expected_losses(book, share=share, revision=annuity)
    gross = expected_losses(book, share=share, revision=annuity, gross=True)
    # With one product the same share of each loss goes to policyholders, so the order of the
    # three lapse changes can only move once the relief reaches FDB: the page's rule decides.
    after = {
        name: cap.after_bonuses(loss, loss if shared else 0.0, share_of_loss, FDB)
        for name, loss in losses.items()
    }
    life = expected_life(losses)
    worst = max(("up", "down", "mass"), key=lambda name: after[name])
    if after[worst] > 0:
        assert max(losses[name] for name in ("up", "down", "mass")) == losses[worst]
    life_after = expected_life(after)

    # Market risk.
    def rise(scenario: list[float]) -> float:
        moved = Projection(config, np.array(scenario))
        return sum(value for _, value in moved.values(moved.base)) - N

    valued = book.report.config.valuation_date
    bonds_up, bonds_down, spread = asset_losses(valued, basic, up, down)
    own_up, own_down = rise(up), rise(down)
    whole_up, whole_down = own_up + bonds_up, own_down + bonds_down
    after_up, after_down = (
        cap.after_bonuses(whole, own if shared else 0.0, share_of_loss, FDB)
        for whole, own in ((whole_up, own_up), (whole_down, own_down))
    )
    interest, worse = cap.interest(whole_up, whole_down, after_up, after_down)
    interest_after = max(after_up if worse == "up" else after_down, 0.0)
    linked_loss = 0.0
    if linked:
        fallen = book.grid(Case("equity", {"equity": Shock(SHARES + SYMMETRIC, 1.0)}))
        linked_loss = sum(value for _, value in book.values(fallen)) - N
        assert linked_loss > 0
    E1 = max(linked_loss + (SHARES + SYMMETRIC) * 60_000, 0.0)
    E2 = (0.49 + SYMMETRIC) * 20_000
    E = cap.equity(E1, E2)
    market = cap.market(interest, E, spread, worse, version)
    market_after = cap.market(interest_after, E, spread, worse, version)

    # Default, the basic requirement and the reliefs.
    LGD = cap.reinsurer_lgd(G - N, expected_life(gross)["life"], life["life"])
    banks = [(90_000.0, cap.bank_pd(2)), (40_000.0, cap.bank_pd(None))]
    defaults = cap.default([(LGD, DEFAULT), *banks])
    BSCR = cap.bscr(market, defaults, life["life"])
    bonus = cap.bonus_relief(BSCR, cap.bscr(market_after, defaults, life_after["life"]), FDB)
    if old:
        P, Q, Pu, Qu, X = PAST.values()
    else:
        P = Q = next_year(book, "premium_income", "premiums")
        Pu = Qu = P if linked else 0.0
        X = (
            next_year(book, "acquisition_cost", "expense_outgo", "claim_expenses")
            if linked
            else 0.0
        )
    operational = cap.operational(BSCR, P, Pu, Q, Qu, G, G if linked else 0.0, X)
    tax = cap.tax_relief(BSCR, bonus, operational, TAX, 1e4 if old else 1e12)
    SCR = BSCR - bonus + operational - tax

    # The Minimum Capital Requirement, on the best estimate after the reinsurer's default.
    M = sum(float(book_duration(book, policy)) for policy in range(book.policies))
    net = N + second.default_adjustment(M, DEFAULT)
    T = [net - FDB if shared else 0.0, FDB, net if linked else 0.0]
    T.append(0.0 if shared or linked else net)
    CAR = capital_at_risk(book)
    MCR = cap.mcr(*T, CAR, SCR, 1e3)

    expected = {
        **{OUTPUT.get(name, name): amount for name, amount in life.items()},
        "interest_up": max(whole_up, 0.0),
        "interest_down": max(whole_down, 0.0),
        "interest": interest,
        "equity_type_1": E1,
        "equity_type_2": E2,
        "equity": E,
        "spread": spread,
        "market": market,
        "default": defaults,
        "basic_requirement": BSCR,
        "relief_from_bonuses": -bonus,
        "operational": operational,
        "relief_from_deferred_tax": -tax,
        "solvency_capital_requirement": SCR,
        "capital_at_risk": CAR,
        "minimum_capital_requirement": MCR,
    }
    for item, amount in expected.items():
        got = actual["All", item]
        assert got == pytest.approx(
            max(amount, 0.0) if item in LOSSES else amount, rel=1e-6, abs=1e-8 * scale
        ), item
    assert life["life"] > 0 and (bonus > 0) == shared
    for item, amount in (("interest_up", own_up), ("interest_down", own_down)):
        assert actual[product, item] == pytest.approx(max(amount, 0), rel=1e-6, abs=1e-8 * scale)
    assert actual[product, "life"] == actual["All", "life"]
    notes = " ".join(result.notes)
    assert ("no Past_Years" in notes) == (not old)
    assert "no Assets" not in notes
    assert ("prescribed" in notes) == (product == "CREDIT_LIFE")

    # The risk margin adds up the cost of the capital of each year.
    margin = pl.read_csv(out / "solvency_ii_risk_margin.csv")
    provisions = pl.read_csv(out / "solvency_ii_technical_provisions.csv")
    items = {(p, i): a for p, i, a in provisions.select("Product", "Item", "AMOUNT").iter_rows()}
    RM = second.risk_margin(margin["CAPITAL"].to_list(), basic, version)
    assert RM > 0
    for code in (product, "All"):
        assert items[code, "risk_margin"] == pytest.approx(RM, rel=1e-9)
        assert items[code, "technical_provisions"] == pytest.approx(G + RM, rel=1e-6)


def book_duration(book: Projection, policy: int) -> float:
    grid = book.base
    if "reins_premiums" not in grid:
        return 0.0
    ceded, recovered = (
        grid[name][policy].tolist() for name in ("reins_premiums", "reins_recoveries")
    )
    nil = [0.0] * book.months
    flows = second.Flows(
        premiums=nil,
        expenses=nil,
        ceded=ceded,
        benefits=nil,
        claim_expenses=nil,
        recoveries=recovered,
    )
    return second.duration(flows, book.rates)


@pytest.mark.parametrize("product", ["TERM", "PARTICIPATING", "UNIT_LINKED"])
def test_the_capital_of_a_later_year(run_file, curve, product):
    """The exposures of year 3 from the projected book, and each year's capital from the losses."""
    config, version = run_file(product, "later_capital", Capital={}), "before_2027"
    spots, years = np.array(pl.read_csv(curve)["rate"]), 4
    book = Projection(config, spots)
    unchanged = {**SolvencyII.parameters, **case_parameters(None, book.months)}
    found = run_off(book.report, book.factory, book.kernel, spots, unchanged, years=years)
    month = 36
    G, N = (sum(value[side] for value in book.values(book.base, month)) for side in (0, 1))
    premiums = sum(book.base["premium_income"][:, t].sum() for t in range(month - 11, month + 1))
    now = found.exposures
    assert now["best_estimate"][3] == pytest.approx(G, rel=1e-9)
    assert now["recoverable"][3] == pytest.approx(G - N, rel=1e-6, abs=1e-8 * abs(G))
    assert now["premiums"][3] == pytest.approx(float(premiums), rel=1e-9)
    assert now["premiums"][0] == now["premiums"][1]  # the first year stands in for the last one

    cut = 0.4 if product == "PARTICIPATING" else 0.0
    asked = CapitalSettings.model_validate({"Bonus_Cut": cut})
    capital = requirement({product: found}, asked, version, DEFAULT)["requirement"]
    linked = product == "UNIT_LINKED"
    names = {"expense": "expenses", "lapse_up": "up", "lapse_down": "down", "lapse_mass": "mass"}
    for year in range(years):
        amounts = {key: float(values[year]) for key, values in now.items()}

        def floored(
            losses: dict[str, Array], relief: float = 0.0, year: int = year, now: dict = amounts
        ) -> float:
            each = {
                names.get(key, key): max(
                    cap.after_bonuses(values[year], values[year], relief, now["bonuses"]), 0.0
                )
                for key, values in losses.items()
            }
            return expected_life(each)["life"]

        life, gross = floored(found.net), floored(found.gross)
        lost = cap.reinsurer_lgd(amounts["recoverable"], gross, life)
        defaults = cap.default([(lost, DEFAULT)])
        BSCR = cap.bscr(0.0, defaults, life)
        nBSCR = cap.bscr(0.0, defaults, floored(found.net, cut))
        bonus = cap.bonus_relief(BSCR, nBSCR, amounts["bonuses"])
        P, Q = now["premiums"][year], now["premiums"][max(year - 1, 0)]
        best, spent = amounts["best_estimate"], amounts["linked_expenses"]
        parts = (P, P, Q, Q, best, best) if linked else (P, 0.0, Q, 0.0, best, 0.0)
        expected = BSCR - bonus + cap.operational(BSCR, *parts, spent)
        assert capital[year] == pytest.approx(expected, rel=1e-9)


def test_products_share_the_margin_and_not_the_capital(run_file, tmp_path):
    """Two products in one run: the capital is one insurer's, the margins add up."""
    nothing = RunOff.nil(3)
    first, second_ = RunOff.nil(3), RunOff.nil(3)
    for part, loss in ((first, "longevity"), (second_, "mortality")):
        part.net[loss][:] = part.gross[loss][:] = 100.0
        part.exposures["policies"][:2] = 1.0
        part.exposures["best_estimate"][:] = 1000.0
    asked = CapitalSettings.model_validate({})
    parts = {"IMMEDIATE_ANNUITY": first, "TERM": second_, "CREDIT_LIFE": nothing}
    whole = requirement(parts, asked, "from_2027", None)["requirement"]
    # Mortality and longevity have a correlation of -0.25; operational risk is 0.0045 x 2000.
    assert whole[0] == pytest.approx((100**2 * 1.5) ** 0.5 + 9.0, rel=1e-12)
    assert whole[2] == 0.0  # nobody is left
    basic = np.array([0.02, 0.02, 0.02])
    capital, shares = shared_margin(parts, asked, "from_2027", None, basic)
    np.testing.assert_array_equal(capital, whole)
    assert shares["CREDIT_LIFE"] == 0.0
    assert shares["TERM"] == pytest.approx(shares["IMMEDIATE_ANNUITY"], rel=1e-12)
    RM = second.risk_margin(whole.tolist(), basic.tolist(), "from_2027")
    assert sum(shares.values()) == pytest.approx(RM, rel=1e-12)


def test_random_counterparties_and_bonds_agree(tmp_path):
    draw = np.random.default_rng(3)
    for _ in range(200):
        names = [
            (float(draw.uniform(0, 100)), float(draw.choice([0.0, 0.00002, 0.0005, 0.005, 0.042])))
            for _ in range(draw.integers(0, 9))
        ]
        ours = default([(np.array([loss]), chance) for loss, chance in names], 1)[0]
        assert ours == pytest.approx(cap.default(names), rel=1e-12)
        D, step = float(draw.uniform(0, 40)), draw.choice([*range(7), None])
        assert spread_fall(D, step) == pytest.approx(cap.spread_fall(D, step), rel=1e-12)
    for D in (1.0, 5.0, 10.0, 15.0, 20.0):  # the end of a band belongs to the band
        for step in (*range(7), None):
            assert spread_fall(D, step) == pytest.approx(cap.spread_fall(D, step), rel=1e-12)


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("A,gold,1,,,,,", "class one of cash"),
        (",cash,1,,,,,", "needs a name"),
        ("A,cash,-1,,,,,", "must be positive"),
        ("A,cash,1,7,,,,", "credit_quality_step is 0 to 6"),
        ("A,equity_type_1,1,2,,,,", "leave credit_quality_step empty"),
        ("A,cash,1,,5,,,", "leave nominal empty"),
        ("A,bond,1,,5,0.1,3,2030-01-01", "payments_per_year is 1, 2, 4 or 12"),
        ("A,bond,1,,5,0.1,1,2020-01-01", "after the valuation date"),
        ("A,bond,1,,5,0.1,1,2090-01-01", "within 20 years"),
        ("A,bond,1,,5,0.1,1,1 May", "line 2"),
        ("A,bond,1,,,0.1,1,2030-01-01", "nominal"),
        ("A,cash,1,,,,,\nA,cash,2,,,,,", "a name of its own"),
        ("A,cash,1", "one value for each column"),
    ],
)
def test_a_wrong_asset_is_refused_with_its_line(tmp_path, line, reason):
    path = tmp_path / "assets.csv"
    path.write_text(HEADER + line + "\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=reason) as error:
        read_assets(path, date(2025, 12, 31), 20)
    assert "assets.csv" in str(error.value)


def test_the_months_of_a_bond(tmp_path):
    path = tmp_path / "assets.csv"
    path.write_text(
        HEADER
        + "Month end,bond,100,,100,0.12,2,2026-06-30\n"
        + "One day more,bond,100,,100,0.12,4,2026-07-01\n",
        encoding="utf-8",
    )
    end, more = read_assets(path, date(2025, 12, 31), 20)
    assert (end.months.tolist(), end.payments.tolist()) == ([6], [106])
    assert (more.months.tolist(), more.payments.tolist()) == ([1, 4, 7], [3, 3, 103])


def test_wrong_capital_settings_are_refused_before_any_projection(run_file, tmp_path):
    plain = tmp_path / "plain.csv"
    rows = "".join(f"{year},0.02\n" for year in range(1, 121))
    plain.write_text("maturity,rate\n" + rows, encoding="utf-8")
    for block, message in (
        ({"Capital": {"Symmetric_Adjustment": 0.11}}, "between -10% and 10%"),
        ({"Capital": {"Bonus_Cut": 0.5}}, "Bonus_Cut needs PARTICIPATING"),
        ({"Capital": {"Assets": "nowhere.csv"}}, "cannot read the file"),
        ({"Capital": {}, "Curve": {"Path": str(plain)}}, "columns rate_up and rate_down"),
    ):
        with pytest.raises(ConfigError, match=message):
            check(run_file("TERM", "wrong_capital", Rule_Version="before_2027", **block))
