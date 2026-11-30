"""Funded deaths, contributions and maturity across all three bases."""

import numpy as np
import pytest

BASES = ("reserving", "be", "mc")


@pytest.mark.parametrize("frequency", [1, 12])
@pytest.mark.parametrize("rate", [0, 0.05])
def test_funded_policy_roll(ul_projection, frequency, rate):
    model, _ = ul_projection(
        0,
        V_pfb_on=1,
        V_pfb_sar_rate=rate,
        Duration_in_Months=70,
        Policy_Term=8,
        Premium_Payment_Term=7,
        Premium_Frequency=frequency,
        Instalment_Premium=100000 / frequency,
        V_gmmb_on=1,
        V_gmmb_premium_multiple=2,
        V_guarantee_charge=0.004,
    )
    for basis in BASES:
        data = model[basis]
        lump_sum = max(data("sa_eff")[1], data("floor_db")[1])
        deaths = data("deaths_A")[1]
        assert deaths > 0
        assert data("deaths_pfb")[1] == deaths
        assert data("death_unit_A")[1] == 0
        assert data("death_non_unit_A")[1] == deaths * lump_sum
        assert data("F_end")[1] == deaths
        assert data("pfb_1_close")[1] == deaths * data("fund_1_close")[1]
        assert data("pfb_2_close").tolist() == [0] * len(data("F_end"))
        assert data("pfb_premium_outgo")[1] == 0
        paying_steps = [t for t in range(2, 15) if (70 + t - 1) % (12 // frequency) == 0]
        assert np.flatnonzero(data("pfb_premium_outgo")).tolist() == paying_steps
        for t in paying_steps:
            assert data("pfb_premium_outgo")[t] == data("F_begin")[t] * (100000 / frequency)
            assert data("pfb_pac_income")[t] > 0
        assert data("pfb_admin")[2] > 0
        assert data("pfb_gc")[2] > 0
        assert data("pfb_fmc_total")[2] > 0
        annuity = sum(
            (100000 / frequency) * (1 + rate) ** (-j / frequency) for j in range(len(paying_steps))
        )
        assert data("pfb_annuity_pp")[1] == pytest.approx(annuity)
        assert data("sar")[1] == pytest.approx(
            max(lump_sum + annuity - data("fund_before_mortality")[1], 0)
        )
        assert data("death_unit_A")[15] > 0
        assert data("deaths_pfb")[15] == 0
        assert data("maturities_F")[26] == data("F_begin")[26] > 0
        assert data("maturity_unit_F")[26] == data("pfb_after_fmc_total")[26]
        assert data("maturity_guarantee_F")[26] == pytest.approx(
            2 * data("pfb_tpp_funded")[26] - data("maturity_unit_F")[26]
        )
        assert data("pfb_close_total")[26] == data("F_end")[26] == 0
        np.testing.assert_allclose(
            data("pfb_open_total")
            + data("pfb_allocated_premium")
            - data("pfb_admin")
            - data("pfb_gc")
            + data("pfb_growth_total")
            - data("pfb_fmc_total")
            + data("deaths_pfb") * data("fund_close_total")
            - data("maturity_unit_F"),
            data("pfb_close_total"),
            rtol=1e-6,
            atol=1e-5,
        )
        exits = (
            data("deaths_A")
            - data("deaths_pfb")
            + data("deaths_R")
            + data("deaths_D")
            + data("lockin_exits_D")
            + data("paid_out_A")
            + data("surrenders_R")
            + data("expiries_R")
            + data("maturities_A")
            + data("maturities_R")
            + data("maturities_F")
        )
        np.testing.assert_allclose(
            data("A_end") + data("D_end") + data("R_end") + data("F_end") + np.cumsum(exits),
            1,
            rtol=1e-9,
            atol=1e-10,
        )


@pytest.mark.parametrize(("policy", "deaths"), [(3, "deaths_D"), (4, "deaths_R")])
def test_pfb_does_not_fund_dpf_or_rpu_deaths(ul_projection, policy, deaths):
    old, _ = ul_projection(policy)
    new, _ = ul_projection(policy, V_pfb_on=1, V_pfb_sar_rate=0.05)
    for basis in BASES:
        assert old[basis](deaths)[1] > 0
        np.testing.assert_array_equal(new[basis](deaths), old[basis](deaths))
        assert not new[basis]("deaths_pfb").any()
