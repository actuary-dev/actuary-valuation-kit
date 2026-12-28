"""Books where the policy selection, shock duration and margin floor matter."""

from math import fsum

import numpy as np
import polars as pl
import pytest
import second_calculation as second
from projected import Projection, changes, expected_losses

from avk.api import run
from avk.runs.cases import Case, Shock, case_parameters
from avk.runs.solvency_ii import SolvencyII
from avk.runs.solvency_ii_life import run_off


def totals(config, table):
    run(config)
    frame = pl.read_csv(config.with_suffix("") / f"solvency_ii_{table}.csv")
    rows = frame.filter(pl.col("Product") == "All").select("Item", "AMOUNT")
    return dict(rows.iter_rows())


def test_lapses_in_opposite_directions(run_file, curve):
    config = run_file("TERM", "opposite", Capital={})
    book = Projection(config, np.array(pl.read_csv(curve)["rate"]))
    before = book.values(book.base)
    cases = changes(book.product, book.months)
    up, down = (book.values(book.grid(cases[key])) for key in ("up", "down"))
    rise = np.array(up) - before
    fall = np.array(down) - before
    lose_up = ((rise > 0) & (fall < 0)).all(axis=1)
    lose_down = ((fall > 0) & (rise < 0)).all(axis=1)
    assert lose_up.any() and lose_down.any()

    # The cashflows already include the expected numbers of policies.
    ones = [1.0] * book.policies
    selected = [second.policy_capital(ones, before, after, False) for after in (up, down)]
    all_policies = [second.policy_capital(ones, before, after, True) for after in (up, down)]
    mass = expected_losses(book, share=0.4, revision=False)["mass"]
    lapse, _ = second.lapse_capital(*selected, mass)
    for loss, unfiltered in zip(selected, all_policies, strict=True):
        assert loss != pytest.approx(unfiltered)
    actual = totals(config, "capital")
    assert [actual[key] for key in ("lapse_up", "lapse_down", "lapse")] == pytest.approx(
        [*selected, lapse]
    )


@pytest.mark.parametrize("product", ["DISABILITY_RIDER", "CRITICAL_ILLNESS_RIDER"])
def test_first_twelve_months_after_year_four(run_file, curve, product):
    config = run_file(product, "windows", Capital={})
    spots = np.array(pl.read_csv(curve)["rate"])
    book = Projection(config, spots)
    year = 4
    month = 12 * year
    assert book.months > month + 13 and book.base["lives_end"][:, month].sum() > 0
    before = book.values(book.base, month)
    ones = [1.0] * book.policies

    def loss(rate, *windows):
        # Nothing changes through month 48, so both grids carry the same exposure.
        case = Case(rate, {rate: Shock(0.0, 1.0, windows=windows)})
        after = book.values(book.grid(case), month)
        return second.policy_capital(ones, before, after, rate == "morbidity")

    first, end, last = month + 1, month + 12, book.months - 1
    disability = loss("morbidity", Shock(0.0, 1.35, first, end), Shock(0.0, 1.25, end + 1, last))
    flat = loss("morbidity", Shock(0.0, 1.25, first, last))
    catastrophe = loss("mortality", Shock(0.0015, 1.0, first, end))
    permanent = loss("mortality", Shock(0.0015, 1.0, first, last))
    assert disability > 0 and catastrophe > 0
    assert disability != pytest.approx(flat)
    assert catastrophe != pytest.approx(permanent)

    unchanged = {**SolvencyII.parameters, **case_parameters(None, book.months)}
    found = run_off(book.report, book.factory, book.kernel, spots, unchanged, years=year + 1)
    actual = [max(found.net[key][year], 0.0) for key in ("disability", "catastrophe")]
    assert actual == pytest.approx([disability, catastrophe])


def test_margin_floor_after_sixteen_years(run_file, curve):
    version = "from_2027"
    config = run_file("IMMEDIATE_ANNUITY", "floor", Rule_Version=version, Capital={})
    actual = totals(config, "technical_provisions")["risk_margin"]
    capital = pl.read_csv(config.with_suffix("") / "solvency_ii_risk_margin.csv")[
        "CAPITAL"
    ].to_list()
    assert len(capital) > 18 and capital[17] > 0 and any(amount > 0 for amount in capital[18:])
    rates = pl.read_csv(curve)["rate"].to_list()
    discounted = [0.0475 * amount / (1 + rates[y]) ** (y + 1) for y, amount in enumerate(capital)]
    floored = fsum(cost * (0.96**y if y < 17 else 0.5) for y, cost in enumerate(discounted))
    unfloored = fsum(cost * 0.96**y for y, cost in enumerate(discounted))
    assert floored != pytest.approx(unfloored)
    assert actual == pytest.approx(second.risk_margin(capital, rates, version), rel=1e-9)
    assert actual == pytest.approx(floored, rel=1e-9)
