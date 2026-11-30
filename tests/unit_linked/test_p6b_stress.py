"""PFB death strain and first-step equity treatment at state transfers."""

import pytest

from avk.runs.cases import Case, Shock


def test_pfb_death_strain_includes_funded_premiums(ul_projection):
    model, _ = ul_projection(
        0,
        V_pfb_on=1,
        V_pfb_sar_rate=0.05,
        Duration_in_Months=69,
        Policy_Term=8,
        Premium_Payment_Term=7,
    )
    mc = model["mc"]
    expected = (
        mc("A_end")[0]
        * (mc("pfb_lump_sum_pp")[0] + mc("pfb_annuity_pp")[0])
        / mc("eligible_reserve_lives")[0]
    )
    assert mc("pfb_annuity_pp")[0] > 0
    assert mc("death_strain_pp")[0] == pytest.approx(expected)


def test_no_non_unit_surrender_value_in_settlement(ul_projection):
    model, _ = ul_projection(
        0,
        Duration_in_Months=120,
        Policy_Term=10,
        V_settlement_on=1,
        V_settlement_instalments=3,
        V_settlement_take_up=1,
    )
    mc = model["mc"]
    assert mc("S_end")[1] == 1
    assert mc("lives_begin")[2] == 1
    assert mc("sv_non_unit_pp")[2] == 0


def test_no_non_unit_surrender_value_for_funded_lives(ul_projection):
    model, _ = ul_projection(
        0,
        V_pfb_on=1,
        Duration_in_Months=12,
        case=Case("first-step death", shocks={"mortality": Shock(1.0, 1.0, 1, 1)}),
    )
    mc = model["mc"]
    assert mc("A_end")[1] == 0 and mc("F_end")[1] == 1
    assert mc("lives_begin")[2] == 1
    assert mc("sv_non_unit_pp")[2] == 0


def test_step_one_equity_shock_flows_to_settlement_and_funded_slots(ul_projection):
    case = Case("equity", shocks={"equity": Shock(0.4, 1.0)})
    for row, state, fields in [
        (
            0,
            "stl",
            dict(
                Duration_in_Months=120,
                Policy_Term=10,
                V_settlement_on=1,
                V_settlement_instalments=2,
                V_settlement_take_up=1,
            ),
        ),
        (
            0,
            "pfb",
            dict(
                V_pfb_on=1,
                Duration_in_Months=70,
                Policy_Term=8,
                Premium_Payment_Term=7,
            ),
        ),
    ]:
        base, _ = ul_projection(row, **fields)
        shocked, _ = ul_projection(row, case=case, **fields)
        before, after = base["mc"], shocked["mc"]
        assert after(f"{state}_1_open")[1] == 0
        assert 0 < after(f"{state}_1_close")[1] < before(f"{state}_1_close")[1]
