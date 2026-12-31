"""Five invented groups with hand-calculated checks for the two account products."""

import numpy as np
from numpy.testing import assert_allclose, assert_raises_regex
from second_us_gaap_accounts import second_accounts


def life_policy(**changes):
    return {
        "Policy Start Date": "2030-01-01",
        "Age at Policy Start": 40,
        "Gender": "F",
        "Smoking Status": "NS",
        "Distribution Channel": 1,
        "Account Value": 0.0,
        "Face Amount": 1000.0,
        "Death Benefit Option": "Level",
        "Planned Premium": 0.0,
        "Premium Frequency": 12,
        "Premium Payment Term": 0,
        "Premium Pattern": 1,
        "Policy Term (Years)": 1,
        "Guarantee Term (Years)": 1,
        "Minimum Credited Rate": 0.0,
        "Guarantee Account": 0.0,
        "Guarantee Monthly Charge": 0.0,
        "Grace Months Elapsed": 0,
        **changes,
    }


def life_tables(mortality=1.0, fee=10.0, surrender_charge=0.0, guarantee_lapse=0.0):
    return {
        "product_parameters": {
            "premium_load": 0.0,
            "monthly_policy_fee": fee,
            "crediting_spread": 0.0,
            "crediting_floor_applies": True,
            "guarantee_premium_load": 0.0,
            "guarantee_interest_rate": 0.0,
            "grace_period_months": 2,
            "lapses_after_payment_term": True,
        },
        "interest_rates": {"roi": [0.0]},
        "us_mortality": {"female_nonsmoker": {0: mortality}},
        "premium_frequency_factors": {12: 1.0},
        "premium_patterns_us_universal_life": {1: {1: 1.0}},
        "coi_rates_us_universal_life": {"female_nonsmoker": {0: 0.0}},
        "guarantee_coi_rates_us_universal_life": {"female_nonsmoker": {0: 0.0}},
        "surrender_rates_us_universal_life": {1: {1: 0.0}},
        "surrender_charges_us_universal_life": {1: {1: surrender_charge}},
        "guarantee_lapses_us_universal_life": {1: {1: guarantee_lapse}},
    }


def annuity_policy(**changes):
    return {
        "Policy Start Date": "2030-01-01",
        "Age at Policy Start": 60,
        "Gender": "M",
        "Distribution Channel": 1,
        "Account Value": 100.0,
        "Credited Rate": 0.0,
        "Minimum Rate": 0.12,
        "Guarantee Period (Years)": 1,
        "Contract Period (Years)": 2,
        **changes,
    }


def annuity_tables():
    return {
        "product_parameters": {
            "future_mortality_improvement": 0.0,
            "crediting_spread": 0.15,
            "rate_threshold": 0.0,
            "surrender_rate_maximum": 1.0,
            "rate_response": (1 - 0.9**12) / 0.2,
            "charge_deterrent": 2.0,
        },
        "interest_rates": {"roi": [0.0]},
        "annuitant_mortality": {"male": {60: 0.0, 61: 0.0, 62: 1.0}},
        "surrender_rates_us_fixed_annuity": {1: {1: 0.0}},
        "surrender_charges_us_fixed_annuity": {1: {1: 0.5}},
        "guarantee_end_surrenders_us_fixed_annuity": {1: {1: 0.25}},
    }


def check_movement(rows):
    changes = (
        "Opening",
        "Assumptions",
        "Experience",
        "New_Business",
        "Interest",
        "Net_Premiums",
        "Benefits",
        "Release",
        "Deferrable",
        "Amortisation",
        "Deposits",
        "Charges",
        "Account_Exits",
        "Assessments",
        "Exit_Write_Off",
    )
    for row in rows:
        assert sum(int(np.rint(row[name] * 100)) for name in changes) == int(
            np.rint(row["Closing_Locked"] * 100)
        )
        assert row["Discount_Rate"] == 0
        assert row["Closing_Locked"] == row["Closing_Current"]
    return {row["Balance"]: row for row in rows}


def test_life_only_exhausted_and_protected_deaths_count():
    inputs = {
        "Product": "US_UNIVERSAL_LIFE",
        "Issue_Year": 2030,
        "Date": "2030-11-30",
        "Opening_Table": {"Date": "2030-11-30", "DAC": 90, "AccE": 20, "AccA": 100},
        "Policies": [
            life_policy(),
            life_policy(**{"Guarantee Monthly Charge": 0.005}),
            life_policy(**{"Account Value": 30.0}),
        ],
        "Tables": life_tables(surrender_charge=1.0),
    }
    closing = second_accounts(inputs)["Closing"]
    # Only the first death qualifies. The third account pays the fee in full.
    assert closing["Account_Balance"] == 30
    assert closing["Policies"] == 3
    assert closing["DAC"] == 90
    assert closing["PVE"] == 1000
    assert closing["PVA"] == 10
    assert_allclose(closing["Benefit_Ratio"], 1020 / 110)
    assert_allclose(closing["Additional_Liability"], 100 * 1020 / 110 - 20)
    inputs["Policies"][0]["Guaranteed Living Benefit"] = "Yes"
    with assert_raises_regex(ValueError, "extra living"):
        second_accounts(inputs)

    funded = {
        "Account Value": 30.0,
        "Planned Premium": 20.0,
        "Premium Payment Term": 1,
    }
    inputs["Policies"] = [
        life_policy(**funded),
        life_policy(**funded, **{"Death Benefit Option": "Increasing"}),
    ]
    inputs["Tables"]["coi_rates_us_universal_life"]["female_nonsmoker"][0] = 0.12
    # At M12 each pays 20. The Level option has 960 at risk and Increasing has 1000.
    funded_close = second_accounts(inputs)["Closing"]
    assert_allclose(funded_close["PVA"], 10 + 9.6 + 10 + 10)
    assert funded_close["PVE"] == funded_close["Additional_Liability"] == 0


def test_life_two_paths_and_separate_sales_movement():
    old = life_policy()
    new = life_policy(
        **{
            "Policy Start Date": "2030-11-01",
            "Guarantee Term (Years)": 0,
            "Account Value": 30.0,
        }
    )
    yes_margin = {
        "Product": "US_UNIVERSAL_LIFE",
        "Issue_Year": 2030,
        "Date": "2030-11-30",
        "Earned_Rate": 0.0,
        "Opening_Folder": {
            "Closing": {
                "Date": "2030-10-31",
                "Account_Balance": 0,
                "DAC": 90,
                "AccE": 20,
                "AccA": 100,
                "Additional_Liability": 500,
            },
            "Policies": [old],
        },
        "Policies": [old, new],
        "Actuals": [
            {
                "Date": "2030-11-30",
                "New": 0,
                "Units": 1000,
                "Deferrable": 10,
                "Credited_Rate": 1.02**12 - 1,
                "Charges": 5,
                "Surrender_Charges": 2,
                "Interest_Margin": -1,
                "Excess": 3,
                "Deposits": 12,
                "Interest": -1,
                "Account_Exits": 3,
            },
            {
                "Date": "2030-11-30",
                "New": 1,
                "First_Sale": "2030-11-30",
                "Units": 1000,
                "Deferrable": 20,
                "Credited_Rate": 1.02**12 - 1,
                "Charges": 4,
                "Surrender_Charges": 0,
                "Interest_Margin": -2,
                "Excess": 0,
                "Deposits": 30,
            },
        ],
        "Scenarios": {"roi": [[0.9, 0.0] + [0.0] * 10, [0.9, 0.01] + [0.0] * 10]},
        "Tables": life_tables(),
    }
    valued = second_accounts(yes_margin)
    closing = valued["Closing"]
    pve = (1000 + 1000 / 1.01) / 2
    pva = (10 + (10 - 0.2 / 1.01)) / 2
    assert closing["Paths"] == 2
    assert closing["DAC"] == 60
    assert_allclose([closing[k] for k in ("PVE", "PVA", "AccE", "AccA")], [pve, pva, 23.4, 110.18])
    expected = (23.4 + pve) / (110.18 + pva) * 110.18 - 23.4
    assert_allclose(closing["Additional_Liability"], expected)

    movement = check_movement(valued["Movement"])
    assert movement["Account_Balance"]["Experience"] == -3
    assert movement["Account_Balance"]["New_Business"] == 30
    assert movement["DAC"]["Amortisation"] == -100
    assert movement["DAC"]["Experience"] == 50
    assert movement["DAC"]["New_Business"] == 10
    ratio = (20 + pve) / 100
    revised = ratio * 100 - 20
    liability = movement["Additional_Liability"]
    assert liability["Assumptions"] == (round(revised * 100) - 50_000) / 100
    assert liability["Assessments"] == round(ratio * 6, 2)
    assert liability["Interest"] == round((revised + ratio * 5) * 0.02, 2)
    assert liability["Benefits"] == -3

    del yes_margin["Earned_Rate"]
    without_margin = second_accounts(yes_margin)["Closing"]
    assert_allclose(without_margin["AccA"], 113.18)
    assert without_margin["PVA"] == 10


def test_annuity_guarantee_end_and_annual_reset():
    returns = [0.20, 0.20, 0.10, 0.32] + [0.10] * 10
    inputs = {
        "Product": "US_FIXED_ANNUITY",
        "Issue_Year": 2030,
        "Date": "2030-10-31",
        "Opening_Table": {"Date": "2030-09-30", "DAC": 100},
        "Policies": [annuity_policy()],
        "Actuals": [{"Date": "2030-10-31", "Units": 1}],
        "Scenarios": {"roi": [[0.9] + [(1 + rate) ** (1 / 12) - 1 for rate in returns]]},
        "Tables": annuity_tables(),
    }
    closing = second_accounts(inputs)["Closing"]
    # M11: the charge fully deters rate response. M12: 10% then 25% surrender.
    # M13: reset to the floor. M14: keep that rate and lose another 10%.
    months = 2 + 2 * 0.675 + 10 * 0.6075
    assert_allclose(closing["DAC"], 100 * months / (1 + months))
    assert closing["Account_Balance"] == 100
    assert "Additional_Liability" not in closing

    # On the second path only the 25% guarantee-end surrender applies.
    inputs["Scenarios"]["roi"].append([0.9] + [0.0] * 14)
    averaged_months = (months + 2 + 12 * 0.75) / 2
    multiple_paths = second_accounts(inputs)["Closing"]
    assert multiple_paths["Paths"] == 2
    assert_allclose(multiple_paths["DAC"], 100 * averaged_months / (1 + averaged_months))

    del inputs["Scenarios"]
    inputs["Date"] = "2030-02-28"
    inputs["Opening_Table"]["Date"] = "2030-01-31"
    inputs["Actuals"][0]["Date"] = "2030-02-28"
    inputs["Tables"]["product_parameters"]["future_mortality_improvement"] = 0.25
    inputs["Tables"]["annuitant_mortality"]["male"] = {60: 0.5}
    inputs["Tables"]["guarantee_end_surrenders_us_fixed_annuity"][1][1] = 0
    # From step 13, annual mortality drops from 50% to 37.5%.
    months = sum(0.5 ** (i / 12) for i in range(12)) + 0.5 * sum(
        0.625 ** (i / 12) for i in range(10)
    )
    improved = second_accounts(inputs)["Closing"]
    assert_allclose(improved["DAC"], 100 * months / (1 + months))


def test_annuity_final_existing_exit_and_even_cent_movement():
    old = annuity_policy(**{"Contract Period (Years)": 1, "Account Value": 10.125})
    new = annuity_policy(
        **{
            "Policy Start Date": "2030-11-01",
            "Age at Policy Start": 62,
            "Contract Period (Years)": 1,
            "Account Value": 20.375,
        }
    )
    inputs = {
        "Product": "US_FIXED_ANNUITY",
        "Issue_Year": 2030,
        "Date": "2030-11-30",
        "Opening_Folder": {
            "Closing": {"Date": "2030-10-31", "DAC": 90, "Account_Balance": 10.125},
            "Policies": [old],
        },
        "Policies": [new],
        "Actuals": [
            {"Date": "2030-11-30", "New": 0, "Units": 1, "Account_Exits": 10.125},
            {
                "Date": "2030-11-30",
                "New": 1,
                "First_Sale": "2030-11-30",
                "Units": 1,
                "Deposits": 20.375,
                "Deferrable": 20,
            },
        ],
        "Tables": annuity_tables(),
    }
    valued = second_accounts(inputs)
    assert valued["Closing"]["Account_Balance"] == 20.375
    assert valued["Closing"]["DAC"] == 10
    movement = check_movement(valued["Movement"])
    assert movement["Account_Balance"]["Opening"] == 10.12
    assert movement["Account_Balance"]["Account_Exits"] == -10.12
    assert movement["Account_Balance"]["Closing_Current"] == 20.38
    assert movement["DAC"]["New_Business"] == 10
    assert movement["DAC"]["Amortisation"] == -45
    assert movement["DAC"]["Exit_Write_Off"] == -45
    assert movement["DAC"]["Experience"] == 0


def test_life_grace_and_guarantee_lapses():
    inputs = {
        "Product": "US_UNIVERSAL_LIFE",
        "Issue_Year": 2030,
        "Date": "2031-09-30",
        "Opening_Table": {"Date": "2031-08-31", "DAC": 90, "AccE": 0, "AccA": 100},
        "Policies": [
            life_policy(**{"Policy Term (Years)": 2, "Guarantee Term (Years)": 2}),
            life_policy(**{"Policy Term (Years)": 2}),
        ],
        "Actuals": [
            {
                "Date": "2031-09-30",
                "Units": 2000,
                "Deferrable": 10,
                "Credited_Rate": 0,
                "Charges": 0,
                "Surrender_Charges": 0,
                "Excess": 0,
            },
        ],
        "Tables": life_tables(mortality=1 - 0.8**12, guarantee_lapse=1 - 0.75**12),
    }
    closing = second_accounts(inputs)["Closing"]
    # Protected: 1, 0.6 and 0.36 lives. In grace: 1 then 0.8, with no excess.
    assert_allclose(closing["PVE"], 392)
    assert closing["PVA"] == 0
    assert_allclose(closing["Additional_Liability"], 392)
    assert_allclose(closing["DAC"], 100 * 3760 / 5760)

    inputs["Tables"]["product_parameters"]["lapses_after_payment_term"] = False
    without_lapses = second_accounts(inputs)["Closing"]
    assert_allclose(without_lapses["PVE"], 488)
    assert_allclose(without_lapses["DAC"], 100 * 4240 / 6240)

    inputs["Opening_Table"]["AccA"] = 0
    with assert_raises_regex(ValueError, "denominator is zero"):
        second_accounts(inputs)
    inputs["Policies"] = []
    closed = second_accounts(inputs)["Closing"]
    assert closed["Benefit_Ratio"] == closed["Additional_Liability"] == closed["DAC"] == 0
