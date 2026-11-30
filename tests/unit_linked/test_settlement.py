"""Settlement elections, continuing unit investment and dated payouts."""

import numpy as np
import pytest

BASES = ("reserving", "be", "mc")


@pytest.mark.parametrize("elapsed", [118, 120])
def test_annual_instalments_and_val_month_maturity(ul_projection, elapsed):
    model, _ = ul_projection(
        0,
        Duration_in_Months=elapsed,
        Policy_Term=10,
        Premium_Payment_Term=10,
        V_settlement_on=1,
        V_settlement_instalments=5,
        V_settlement_frequency=1,
        V_settlement_take_up=0.4,
        V_gmmb_on=1,
        V_gmmb_premium_multiple=3,
    )
    first = max(120 - elapsed, 1)
    schedule = [first + 12 * j for j in range(5)]
    for basis in BASES:
        data = model[basis]
        gross = data("fund_close_total")[first] * data("maturities_A")[first]
        assert gross > 0
        assert data("maturity_unit_A")[first] == pytest.approx(gross * (0.6 + 0.4 / 5))
        assert data("settlement_instalment_outgo")[first] == pytest.approx(gross * 0.4 / 5)
        assert data("stl_close_total")[first] == pytest.approx(gross * 0.4 * 4 / 5)
        assert data("S_end")[first] == pytest.approx(data("maturities_A")[first] * 0.4)
        assert data("maturity_guarantee_A")[first] > 0
        assert np.flatnonzero(data("settlement_instalment_outgo")).tolist() == schedule
        for j, t in enumerate(schedule[1:], start=1):
            after_deaths = (
                data("stl_open_total")[t]
                + data("stl_growth_total")[t]
                - data("settlement_fmc_income")[t]
                - data("settlement_death_outgo")[t]
            )
            assert data("settlement_instalment_outgo")[t] == pytest.approx(after_deaths / (5 - j))
        next_month = first + 1
        assert data("invested")[next_month] == 0
        assert data("stl_growth_total")[next_month] != 0
        assert data("settlement_fmc_income")[next_month] > 0
        assert data("deaths_S")[next_month] > 0
        assert data("settlement_death_outgo")[next_month] > 0
        for name in ("stl_close_total", "S_end"):
            assert not data(name)[schedule[-1] :].any()
        for name in (
            "settlement_instalment_outgo",
            "settlement_death_outgo",
            "settlement_fmc_income",
        ):
            assert not data(name)[schedule[-1] + 1 :].any()
        assert not data("stl_2_close").any()
        if elapsed == 120:
            assert data("A_end")[0] == 1
            assert gross == pytest.approx(
                data("fund_close_total")[0]
                * (1 + data("fund_1_growth_rate")[1])
                * (1 - data("fund_1_fmc_rate")[1])
            )


@pytest.mark.parametrize(("row", "state"), [(4, "R"), (0, "F")])
def test_non_active_maturities_elect_settlement(ul_projection, row, state):
    fields = dict(
        Duration_in_Months=110,
        Policy_Term=10,
        Premium_Payment_Term=10,
        V_rpu_mode=1,
        V_settlement_on=1,
        V_settlement_instalments=4,
        V_settlement_frequency=4,
        V_settlement_take_up=0.5,
    )
    if state == "F":
        fields["V_pfb_on"] = 1
    plain, _ = ul_projection(row, **(fields | {"V_settlement_on": 0}))
    elected, _ = ul_projection(row, **fields)
    for basis in BASES:
        before, after = plain[basis], elected[basis]
        gross = before(f"maturity_unit_{state}")[10]
        assert gross > 0
        assert after(f"maturity_unit_{state}")[10] == pytest.approx(gross * 0.625)
        assert after(f"maturity_guarantee_{state}")[10] == before(f"maturity_guarantee_{state}")[10]
        assert after("stl_close_total")[10] >= gross * 0.375 - 1e-5


def test_highest_nav_top_up_is_paid_in_cash(ul_projection):
    model, _ = ul_projection(
        0,
        Duration_in_Months=120,
        Policy_Term=10,
        Fund_1_Value=50,
        Fund_1_Unit_Price=10,
        Fund_1_Guarantee_Type=1,
        Fund_1_Guaranteed_Price=20,
        V_highest_nav_start_month=1,
        V_settlement_on=1,
        V_settlement_instalments=2,
        V_settlement_frequency=12,
        V_settlement_take_up=1,
    )
    for basis in BASES:
        data = model[basis]
        gross = data("fund_close_total")[1]
        assert data("highest_nav_cost")[1] == pytest.approx(100 - gross)
        assert data("settlement_instalment_outgo")[1] == pytest.approx(gross / 2)
        assert data("stl_close_total")[1] == pytest.approx(gross / 2)
