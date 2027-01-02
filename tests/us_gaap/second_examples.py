"""Invented groups with hand calculations. Run this file directly."""

from unittest import TestCase, main

from second_us_gaap import second


def actual(month, premiums, units, *, advance=0, benefits=0, deferrable=0, **limited):
    return {
        "Date": month,
        "Premiums": premiums,
        "Advance": advance,
        "Benefits": benefits,
        "Units": units,
        "Deferrable": deferrable,
        **limited,
    }


def life(product, *, term, payment_term, age, premium, level, amount=1200, frequency=1):
    return {
        "Product": product,
        "Issue_Year": 2025,
        "Group": "All",
        "Date": "2025-01-31",
        "Policies": [
            {
                "Policy Start Date": "2025-01-01",
                "Age at Policy Start": age,
                "Gender": 0,
                "Smoking Status": False,
                "Distribution Channel": 0,
                "Sum Assured": amount,
                "Premium Amount": premium,
                "Premium Frequency": frequency,
                "Premium Payment Term": payment_term,
                "Policy Term (Years)": term,
                "Level Period (Years)": level,
                "Policy Fee": 10,
            }
        ],
        "Projection_Term": term,
        "Locked_Rates": {"2025": 0},
        "Current_Curve": [0] * term,
        "premium_frequency_factors": {frequency: 1 / frequency},
        "us_mortality": {age: [0]},
        "expenses_us_term": 0,
        "expenses_us_whole_life": 0,
        "lapse_rates_us_term": {1: [0]},
        "surrender_rates_us_whole_life": {1: [0]},
        "level_end_lapses_us_term": {1: {level: 0}},
        "level_end_mortality_us_term": {1: {level: 1}},
        "renewal_premiums_us_term": {age: [20]},
        "us_valuation_mortality": {age: [0]},
        "us_valuation_rates": {2025: [0, 0, 0]},
        "cash_value_interest_floor": 0,
        "lapses_after_payment_term": False,
    }


class SecondExamples(TestCase):
    def check(self, result, **expected):
        for name, value in expected.items():
            with self.subTest(column=name):
                self.assertAlmostEqual(result[name], value, places=9)
        self.assertLessEqual(result["Net_Premium_Ratio"], 1)
        for name in ("LFPB_Locked", "LFPB_Current", "DPL", "DAC"):
            self.assertGreaterEqual(result[name], 0)
        self.assertAlmostEqual(result["AOCI"], result["LFPB_Current"] - result["LFPB_Locked"])

    def test_term(self):
        # Half lapse at the level end. The other half pay 30 and die in month 13.
        inputs = life("US_TERM", term=2, payment_term=2, age=40, premium=1000, level=1, amount=1000)
        inputs.update(
            Actuals=[actual("2025-01-31", 1000, 1000, deferrable=125)],
            Current_Curve=[0.21, 0.50],
            us_mortality={40: [0], 41: [0.5]},
            level_end_lapses_us_term={1: {1: 0.5}},
            level_end_mortality_us_term={1: {1: 2}},
        )
        p = 500 / 1015
        self.check(
            second(inputs),
            AccP=1000,
            AccB=0,
            Net_Premium_Ratio=p,
            PVB_Locked=500,
            PVP_Locked=15,
            PVB_Current=500 / 1.21,
            PVP_Current=15 / 1.21 ** (11 / 12),
            LFPB_Locked=500 - 15 * p,
            LFPB_Current=500 / 1.21 - p * 15 / 1.21 ** (11 / 12),
            DAC=115,
            DPL=0,
        )

    def test_whole_life(self):
        # A single year's cover at the limiting age. Maturity pays 1200 plus 10%.
        inputs = life("US_WHOLE_LIFE", term=1, payment_term=1, age=120, premium=1800, level=1)
        inputs.update(
            Actuals=[actual("2025-01-31", 1800, 1200)],
            expenses_us_whole_life=0.10,
            surrender_rates_us_whole_life={1: [1]},
        )
        self.check(
            second(inputs),
            AccP=1800,
            Net_Premium_Ratio=1320 / 1800,
            PVP_Locked=0,
            PVB_Locked=1320,
            LFPB_Locked=1320,
            AccLP=0,
            PVU=0,
            DPL=0,
            DAC=0,
        )
        # A paid-up carrying amount has no premium base to recover the old balance.
        inputs.update(Opening_Table={"Date": "2025-01-31", "L0": 900}, Actuals=[])
        self.check(second(inputs), AccB=-900, Net_Premium_Ratio=1, LFPB_Locked=1320, DPL=0)

    def test_limited_payment_whole_life(self):
        # Gross less net premium is 1200. One of 24 equal months has been served.
        inputs = life("US_WHOLE_LIFE", term=2, payment_term=1, age=119, premium=2400, level=1)
        inputs["Actuals"] = [
            actual(
                "2025-01-31", 2400, 1200, deferrable=240, Limited_Premiums=2400, Limited_Units=1200
            )
        ]
        self.check(
            second(inputs),
            Net_Premium_Ratio=0.5,
            AccLP=2400,
            AccU=1200,
            PVLP=0,
            PVU=23 * 1200,
            Release_Rate=1 / 24,
            DPL=1150,
            DAC=230,
        )
        # A full surrender at the first year end pays Z[1] = 1200 at zero interest.
        inputs["surrender_rates_us_whole_life"] = {1: [1]}
        self.check(second(inputs), PVB_Locked=1200, PVU=11 * 1200, DPL=1100, DAC=220)

        # A surrender in month 2 uses 2/12 of Z[1] and 10/12 of floored Z[0] = 0.
        inputs["Policies"][0]["Premium Frequency"] = 12
        inputs["premium_frequency_factors"] = {12: 1 / 12}
        inputs["Actuals"] = [
            actual("2025-01-31", 200, 1200, Limited_Premiums=200, Limited_Units=1200)
        ]
        self.check(second(inputs), PVB_Locked=200, PVP_Locked=200, Release_Rate=1 / 12, DPL=0)

    def test_income_annuity(self):
        # Two guaranteed streams of 40 in advance and 60 in arrears, for three months.
        policy = {
            "Policy Start Date": "2025-01-01",
            "Age at Policy Start": 70,
            "Gender": 0,
            "Guarantee Period (Months)": 3,
            "Annuitant Status": "Beneficiary",
        }
        inputs = {
            "Product": "US_INCOME_ANNUITY",
            "Issue_Year": 2025,
            "Group": "All",
            "Date": "2025-01-31",
            "Policies": [
                {**policy, "Payment Timing": "Advance", "Monthly Income": 40},
                {**policy, "Payment Timing": "Arrears", "Monthly Income": 60},
            ],
            "Actuals": [actual("2025-01-31", 600, 100, advance=40, benefits=60, deferrable=90)],
            "Projection_Term": 1,
            "Locked_Rates": {"2025": 0},
            "Current_Curve": [1.01**12 - 1],
            "annuity_terminal_age": 71,
            "annuitant_mortality": {70: [0]},
            "future_mortality_improvement": 0,
        }
        closing = second(inputs)
        self.check(
            closing,
            AccP=600,
            AccB=100,
            AccLP=600,
            AccU=100,
            PVP_Locked=0,
            PVP_Current=0,
            Net_Premium_Ratio=0.5,
            LFPB_Locked=200,
            LFPB_Current=40 + 100 / 1.01 + 60 / 1.01**2,
            PVU=200,
            Release_Rate=1,
            DPL=200,
            DAC=60,
        )
        # The second payment releases 100 of each liability and uses half the remaining DAC.
        inputs.update(
            Date="2025-02-28",
            Opening_Table=closing,
            Actuals=[actual("2025-02-28", 0, 100, advance=40, benefits=60)],
        )
        self.check(second(inputs), AccB=200, AccU=200, LFPB_Locked=100, DPL=100, DAC=30)
        inputs.update(
            Date="2025-03-31",
            Actuals=[
                actual("2025-03-31", 0, 100, advance=40, benefits=60),
                actual("2025-02-28", 0, 100, advance=40, benefits=60),
            ],
        )
        # Neither guarantee is still in force after the third payment.
        settled = second({**inputs, "Policies": []})
        self.check(settled, Policies=0, AccB=300, AccU=300, PVU=0, LFPB_Locked=0, DPL=0, DAC=0)

        # At February close, the same group also has a new sale with two payments left.
        # Existing benefits and release are 100 each. DAC rolls from 60 to 30 on
        # expected service. The new sale adds 200 to each liability and 60 to DAC.
        inputs.update(
            Date="2025-02-28",
            Opening_Table=None,
            Opening_Folder={
                "us_gaap_closing.csv": closing,
                "US_INCOME_ANNUITY_us_gaap_policies.csv": [
                    {
                        "Duration_in_Months": 1,
                        "Age_at_Entry": 70,
                        "Gender_Code": 0,
                        "Guarantee_Months": 3,
                        "Annuitant_Alive": 0,
                        "Payment_Advance": advance,
                        "Monthly_Income": amount,
                    }
                    for advance, amount in ((1, 40), (0, 60))
                ],
            },
            Policies=inputs["Policies"]
            + [{**row, "Policy Start Date": "2025-02-01"} for row in inputs["Policies"]],
            Actuals=[
                actual("2025-02-28", 0, 100, advance=40, benefits=60, New=0),
                actual("2025-02-28", 600, 100, advance=40, benefits=60, deferrable=90, New=1),
            ],
        )
        result = second(inputs)
        self.check(result, AccP=1200, AccB=300, AccU=300, LFPB_Locked=300, DPL=300, DAC=90)
        lfpb, dpl, dac = result["us_gaap_movement.csv"]
        self.assertEqual((lfpb["Benefits"], dpl["Release"], dac["Amortisation"]), (-100, -100, -30))
        self.assertEqual(tuple(row["New_Business"] for row in (lfpb, dpl, dac)), (200, 200, 60))
        self.assertEqual(tuple(row["Experience"] for row in (lfpb, dpl, dac)), (0, 0, 0))

    def test_term_exit_and_sale(self):
        inputs = life("US_TERM", term=6, payment_term=6, age=40, premium=100, level=6)
        old = inputs["Policies"][0]
        saved = dict(
            Age_at_Entry=40,
            Duration_in_Months=1,
            Risk_Class=0,
            Sum_Assured=1200,
            Premium_Amount=100,
            Premium_Frequency=1,
            Distribution_Channel=0,
            Policy_Term=6,
            Level_Period=6,
            Policy_Fee=10,
            Mortality_Rating=1,
        )
        inputs.update(
            Date="2025-02-28",
            Opening_Folder={
                "us_gaap_closing.csv": dict(
                    Date="2025-01-31", Policies=2, AccP=200, AccB=0, DAC=213, LFPB_Locked=0, DPL=0
                ),
                "US_TERM_us_gaap_policies.csv": [saved, saved],
            },
            Policies=[old, {**old, "Policy Start Date": "2025-02-01"}],
            Actuals=[
                actual("2025-02-28", 0, 2400, New=0),
                actual("2025-02-28", 100, 1200, New=1, deferrable=144),
            ],
        )
        # S = 213 x 70/71 = 210. Keep 1200/2400 of it, plus 144 x 71/72 on the sale.
        result = second(inputs)
        self.check(result, DAC=247)
        rows = result["us_gaap_movement.csv"]
        self.assertEqual([row["Exit_Write_Off"] for row in rows], [0, 0, -105])
        self.assertEqual(rows[-1]["Amortisation"], -3)
        self.assertEqual(rows[-1]["New_Business"], 142)
        self.assertEqual(rows[-1]["Experience"], 0)

    def test_income_survival_above_and_below_expected(self):
        # November and December pay in advance. Half survive each month in expectation.
        # E = 50, H = 100. S = 60 x 50/150 = 20. Pooled DAC = 60 x 100/200 = 30.
        inputs = {
            "Product": "US_INCOME_ANNUITY",
            "Issue_Year": 2025,
            "Group": "All",
            "Date": "2025-11-30",
            "Opening_Folder": {
                "us_gaap_closing.csv": dict(
                    Date="2025-10-31",
                    Policies=1,
                    AccP=1150,
                    AccB=1000,
                    DAC=60,
                    LFPB_Locked=150,
                    DPL=0,
                ),
                "US_INCOME_ANNUITY_us_gaap_policies.csv": [
                    dict(
                        Duration_in_Months=10,
                        Age_at_Entry=70,
                        Gender_Code=0,
                        Guarantee_Months=0,
                        Annuitant_Alive=1,
                        Payment_Advance=1,
                        Monthly_Income=100,
                        Terminal_Age=71,
                    )
                ],
            },
            "Policies": [
                {
                    "Policy Start Date": "2025-01-01",
                    "Age at Policy Start": 70,
                    "Gender": 0,
                    "Guarantee Period (Months)": 0,
                    "Annuitant Status": "Alive",
                    "Payment Timing": "Advance",
                    "Monthly Income": 100,
                }
            ],
            "Actuals": [actual("2025-11-30", 0, 100, advance=100)],
            "Projection_Term": 1,
            "Locked_Rates": {"2025": 0},
            "Current_Curve": [0],
            "annuity_terminal_age": 71,
            "annuitant_mortality": {70: [1 - 0.5**12]},
            "future_mortality_improvement": 0,
        }
        result = second(inputs)
        self.check(result, DAC=30)
        dac = result["us_gaap_movement.csv"][-1]
        self.assertEqual(dac["Exit_Write_Off"], 0)
        self.assertEqual(dac["Amortisation"], -40)
        self.assertEqual(dac["Experience"], 10)

        # Four annuitants at opening and one now. E = 200, H = 100. S = 60 x 200/600 = 20.
        # Keep half of it.
        opening = inputs["Opening_Folder"]
        opening["us_gaap_closing.csv"].update(Policies=4, AccP=4600, AccB=4000, LFPB_Locked=600)
        opening["US_INCOME_ANNUITY_us_gaap_policies.csv"] *= 4
        inputs["Actuals"] = [actual("2025-11-30", 0, 400, advance=400)]
        result = second(inputs)
        self.check(result, DAC=10)
        dac = result["us_gaap_movement.csv"][-1]
        self.assertEqual(dac["Amortisation"], -40)
        self.assertEqual(dac["Exit_Write_Off"], -10)
        self.assertEqual(dac["Experience"], 0)

    def test_loss_making(self):
        # The group earns only two premiums of 10 against one claim of 100.
        inputs = life(
            "US_TERM",
            term=1,
            payment_term=1,
            age=40,
            premium=120,
            level=1,
            amount=100,
            frequency=12,
        )
        inputs.update(
            Actuals=[actual("2025-01-31", 10, 100)],
            us_mortality={40: [1]},
            Current_Curve=[1.01**12 - 1],
        )
        self.check(
            second(inputs),
            PVB_Locked=100,
            PVP_Locked=10,
            AccP=10,
            Net_Premium_Ratio=1,
            LFPB_Locked=90,
            LFPB_Current=100 / 1.01 - 10,
            Release_Rate=0,
            DPL=0,
        )
        # With a claim of 10, the locked liability is 5. Discounting the end
        # benefit to 4 while leaving the start premium at 10 hits the current floor.
        inputs["Policies"][0]["Sum Assured"] = 10
        inputs["Current_Curve"] = [2.5**12 - 1]
        self.check(second(inputs), Net_Premium_Ratio=0.5, LFPB_Locked=5, LFPB_Current=0, AOCI=-5)

    def test_fourth_year(self):
        inputs = life("US_TERM", term=4, payment_term=4, age=40, premium=100, level=4, amount=1000)
        # The old valuation expected no more claims. The revised projection expects
        # all 1000 in January, but the January actual is a premium of 100 and no claim.
        opening = {
            "Date": "2027-12-31",
            "Policies": 1,
            "AccB": 300,
            "AccP": 1000,
            "DAC": 120,
            "DPL": 0,
            "LFPB_Locked": 0,
            "Locked_Rate": 1.01**12 - 1,
        }
        earlier_policy = {
            "Age_at_Entry": 40,
            "Duration_in_Months": 36,
            "Risk_Class": 0,
            "Sum_Assured": 1000,
            "Premium_Amount": 100,
            "Premium_Frequency": 1,
            "Distribution_Channel": 0,
            "Policy_Term": 4,
            "Level_Period": 4,
        }
        inputs.update(
            Date="2028-01-31",
            Opening_Folder={
                "us_gaap_closing.csv": opening,
                "US_TERM_us_gaap_policies.csv": [earlier_policy],
            },
            Actuals=[actual("2028-01-31", 100, 1000)],
            Locked_Rates={"2025": opening["Locked_Rate"]},
            Current_Curve=[0] * 4,
            us_mortality={40: [0], 41: [0], 42: [0], 43: [1]},
        )
        result = second(inputs)
        self.check(
            result,
            AccP=1111,
            AccB=303,
            Net_Premium_Ratio=1,
            LFPB_Locked=1000 / 1.01,
            LFPB_Current=1000,
            DAC=60,
        )
        lfpb, dpl, dac = result["us_gaap_movement.csv"]
        self.assertEqual(lfpb["Assumptions"], 890.10)
        self.assertEqual(lfpb["Net_Premiums"], 100)
        self.assertEqual(lfpb["Interest"], 9.90)
        self.assertEqual(lfpb["Experience"], -9.90)
        self.assertEqual(lfpb["Discount_Rate"], 9.90)
        self.assertEqual(dpl["Closing_Locked"], 0)
        # E = 0, so amortise all 120 as expected. Pooled DAC = 120 x 1000/2000.
        self.assertEqual(dac["Amortisation"], -120)
        self.assertEqual(dac["Exit_Write_Off"], 0)
        self.assertEqual(dac["Experience"], 60)
        for row in (lfpb, dpl, dac):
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
                "Exit_Write_Off",
            )
            locked_cents = sum(round(100 * row[name]) for name in changes)
            self.assertEqual(locked_cents, round(100 * row["Closing_Locked"]))
            self.assertEqual(
                locked_cents + round(100 * row["Discount_Rate"]),
                round(100 * row["Closing_Current"]),
            )

        # Reject a carrying amount above the remaining benefit value with premiums due.
        inputs.update(
            Date="2027-12-31",
            Opening_Folder=None,
            Current_Curve=[0] * 4,
            Opening_Table={"Date": "2027-12-31", "L0": 1200},
            Actuals=[],
        )
        with self.assertRaisesRegex(ValueError, "L0"):
            second(inputs)


if __name__ == "__main__":
    main()
