"""Equity shocks affect carried holdings at step 1."""

import numpy as np
import pytest

from avk.runs.cases import Case, Shock, _parse_shock
from avk.runtime.errors import ConfigError

BASES = ("be", "reserving", "mc")
SHOCK = Case("Equity", {"equity": Shock(0.3, 1.0)})


@pytest.mark.parametrize("basis", BASES)
def test_active_open_and_premium(ul_projection, basis):
    base, frame = ul_projection(1)
    stressed, _ = ul_projection(1, case=SHOCK)
    before, after = base[basis], stressed[basis]
    assert before("allocated_pp")[1] > 0
    for k in (1, 2):
        w = sum(
            frame[f"Fund_{k}_W_{asset}"][0]
            for asset in ("eq_large", "eq_mid", "eq_small", "eq_global")
        )
        assert after(f"fund_{k}_open")[1] == pytest.approx(
            before(f"fund_{k}_open")[1] * (1 - 0.3 * w)
        )
        assert after(f"fund_{k}_after_premium")[1] - after(f"fund_{k}_open")[1] == pytest.approx(
            before(f"fund_{k}_after_premium")[1] - before(f"fund_{k}_open")[1]
        )


@pytest.mark.parametrize("basis", BASES)
def test_rpu_and_dpf(ul_projection, basis):
    base, frame = ul_projection(4)
    stressed, _ = ul_projection(4, case=SHOCK)
    w = sum(
        frame[f"Fund_1_W_{asset}"][0] for asset in ("eq_large", "eq_mid", "eq_small", "eq_global")
    )
    assert w > 0
    assert stressed[basis]("rpu_1_open")[1] == pytest.approx(
        base[basis]("rpu_1_open")[1] * (1 - 0.3 * w)
    )
    base, _ = ul_projection(3)
    stressed, _ = ul_projection(3, case=SHOCK)
    before, after = base[basis], stressed[basis]
    assert after("dpf_return")[1] == pytest.approx((1 + before("dpf_return")[1]) * 0.7 - 1)
    assert after("dpf_guarantee_cost")[1] == pytest.approx(
        after("dpf_open")[1] * (after("dpf_guaranteed")[1] - after("dpf_return")[1])
    )
    assert after("dpf_guarantee_cost")[1] > before("dpf_guarantee_cost")[1]


def test_zero_shock_is_bit_exact(ul_projection):
    base, _ = ul_projection()
    neutral, _ = ul_projection(case=Case("Neutral", {"equity": Shock(0.0, 1.0)}))
    assert len(base.columns) >= 655
    assert base.columns.keys() == neutral.columns.keys()
    for name, column in base.columns.items():
        assert np.array_equal(column.view(np.uint64), neutral.columns[name].view(np.uint64)), name


@pytest.mark.parametrize(
    "factors",
    [
        {"Multiplicative": 0.6},
        {"Additive": 0.3, "Start_Month": 1, "End_Month": 2},
        {"Additive": -0.1},
        {"Additive": 1.0},
    ],
)
def test_invalid_equity_shock(factors):
    with pytest.raises(ConfigError, match=r"^Equity: equity: expected Additive in \[0, 1\)$"):
        _parse_shock(factors, "equity", "Equity", 12)
