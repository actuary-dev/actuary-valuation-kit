"""The life underwriting risks against a second calculation.

Today's losses are compared for every product in test_requirement.py. Here, later years: a change
that lasts for good is projected from today, valued per policy still in force and put back on the
unchanged number of policies, which the run never does.
"""

import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import second_calculation as second
from projected import OUTPUT, Projection, changes

from avk.api import ConfigError, check
from avk.model.measures.stress import Array
from avk.runs.cases import Case, Shock, case_parameters
from avk.runs.solvency_ii import SolvencyII
from avk.runs.solvency_ii_life import CORRELATION, life_capital, run_off


@pytest.mark.parametrize("product", ["TERM", "NONPAR_SAVINGS", "UNIVERSAL_LIFE"])
def test_a_later_year_is_the_change_put_back_on_the_policies_expected_then(
    run_file, curve, product
):
    config = _started_only(run_file(product, "later", Capital={}))
    spots, year = np.array(pl.read_csv(curve)["rate"]), 5
    book = Projection(config, spots)
    unchanged = {**SolvencyII.parameters, **case_parameters(None, book.months)}
    found = run_off(book.report, book.factory, book.kernel, spots, unchanged, years=year + 1)
    month, scale = 12 * year, np.abs(book.base["benefit_outgo"]).sum()
    before = book.values(book.base, month)
    lives = book.base["lives_end"][:, month]

    def each(case: Case, at: int) -> tuple[list[tuple[float, float]], Array]:
        """The value of each policy in force at the end of month `at`, and how many there are."""
        grid = book.grid(case)
        count = grid["lives_end"][:, at]
        pairs = zip(book.values(grid, at), count, strict=True)
        return [(G / n, N / n) if n > 0 else (0.0, 0.0) for (G, N), n in pairs], count

    per_policy = [
        (G / n, N / n) if n > 0 else (0.0, 0.0) for (G, N), n in zip(before, lives, strict=True)
    ]
    table = changes(product, book.months)
    for name in ("mortality", "longevity", "up", "down"):
        after, _ = each(table[name], month)
        loss = second.policy_capital(lives.tolist(), per_policy, after, False)
        item = OUTPUT.get(name, name)
        assert max(found.net[item][year], 0) == pytest.approx(loss, rel=1e-6, abs=1e-8 * scale), (
            item
        )

    # The catastrophe lasts a year: charge it for ever, then take it back from the next year on.
    forever = Case("for ever", {"mortality": Shock(0.0015, 1.0)})
    (now, count), (then, left) = each(forever, month), each(forever, month + 12)
    after_a_year = book.base["lives_end"][:, month + 12]
    later = [
        (G / n, N / n) if n > 0 else (0.0, 0.0)
        for (G, N), n in zip(book.values(book.base, month + 12), after_a_year, strict=True)
    ]
    rates = [0.0, *book.rates[month + 1 : month + 13]]
    after = []
    for policy in range(book.policies):
        staying = left[policy] / count[policy] if count[policy] > 0 else 0.0
        after.append(
            tuple(
                second.restarted(
                    [now[policy][side], then[policy][side]],
                    [0.0, later[policy][side]],
                    [staying, 0.0],
                    rates,
                )[0]
                for side in (0, 1)
            )
        )
    loss = second.policy_capital(lives.tolist(), per_policy, after, False)
    assert max(found.net["catastrophe"][year], 0) == pytest.approx(loss, rel=1e-6, abs=1e-8 * scale)


def _started_only(config: Path) -> Path:
    """The same run on the policies already in force today."""
    raw = json.loads(config.read_text(encoding="utf-8"))
    policies = pl.read_csv(config.parent / "policies.csv", infer_schema=False)
    policies.filter(pl.col("Policy Start Date") <= raw["Valuation_Date"]).write_csv(
        config.parent / "started.csv"
    )
    text = json.dumps(raw).replace("policies.csv", "started.csv")
    path = config.with_name("started.json")
    path.write_text(text, encoding="utf-8")
    return path


def test_the_life_capital_by_hand():
    nil = np.zeros(1)
    losses = {
        "mortality": np.array([3.0]),
        "longevity": np.array([-1.0]),  # a gain needs no capital
        "disability": nil,
        "expense": np.array([4.0]),
        "revision": nil,
        "lapse_up": np.array([1.0]),
        "lapse_down": np.array([-2.0]),
        "lapse_mass": np.array([2.0]),
        "catastrophe": nil,
    }
    capital = life_capital(losses)
    assert capital["lapse"][0] == 2.0
    # 9 + 16 + 4 + 2 (0.25 x 3 x 4 + 0.5 x 4 x 2) = 43
    assert capital["life"][0] == pytest.approx(43**0.5, rel=1e-15)
    assert (CORRELATION == CORRELATION.T).all()


def test_a_wrong_product_name_is_refused_before_any_projection(run_file):
    for field, name in (("Group_Business", "TREM"), ("Annuities_Open_To_Revision", "TERM")):
        with pytest.raises(ConfigError, match=f"{field}: {name} is not one of"):
            check(run_file("TERM", "misnamed", Capital={field: [name]}))
