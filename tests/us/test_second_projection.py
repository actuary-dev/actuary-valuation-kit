"""Hand calculations for the monthly United States projection."""

import unittest
from dataclasses import replace
from datetime import date

from tests.us.second_projection import Assumptions, Policy, project

TERM = Policy(
    product="term",
    policy_number="T1",
    policy_start_date=date(2020, 1, 1),
    issue_age=40,
    gender="F",
    smoking_status="NS",
    sum_assured=1000.0,
    annual_premium=120.0,
    instalments_per_year=1,
    policy_term=1,
    premium_years=1,
    level_period=1,
    distribution_channel="direct",
    completed_months=0,
)
LIFE = replace(TERM, product="whole_life", issue_age=120, level_period=None)
BASE = Assumptions(
    mortality=lambda age: 0.0,
    lapse=lambda year: 0.0,
    extra_lapse=lambda row: 0.0,
    extra_lapse_rows=1,
    mortality_factor=lambda row: 1.0,
    mortality_factor_rows=1,
    commission=lambda year: 0.0,
    commission_rows=1,
    instalment_factor=1.0,
    renewal_rate_per_1000=lambda age: 0.0,
    roi=lambda year: 0.0,
    vroi=lambda year: 0.0,
    cash_value=lambda month: 0.0,
)


class ProjectionTest(unittest.TestCase):
    def test_one_year_term_expires_without_a_payment(self) -> None:
        assumptions = replace(BASE, lapse=lambda year: 0.5, extra_lapse=lambda row: 1.0)
        result = project(TERM, assumptions, "be")
        self.assertEqual(result.premiums, [120.0] + [0.0] * 11)
        self.assertEqual(result.lapses, [0.0] * 12)
        self.assertEqual(result.maturities, [0.0] * 11 + [1.0])
        self.assertEqual(result.maturity_benefits, [0.0] * 12)
        self.assertEqual(result.lives_end, [1.0] * 11 + [0.0])
        self.assertEqual(result.net_outgo, [-120.0] + [0.0] * 11)
        self.assertEqual(result.opening_reserve, 0.0)

    def test_whole_life_at_zero_interest(self) -> None:
        assumptions = replace(
            BASE,
            commission=lambda year: 0.1,
            initial_fixed=12.0,
            initial_premium_share=0.25,
            initial_sum_assured_share=0.01,
            claim_expense_share=0.1,
            renewal_fixed=120.0,
            expense_margin=0.5,
        )
        result = project(LIFE, assumptions, "reserving")
        self.assertEqual(result.commissions, [12.0] + [0.0] * 11)
        self.assertEqual(result.initial_expense, [52.0] + [0.0] * 11)
        self.assertEqual(result.renewal_expenses, [0.0] * 12)
        self.assertEqual(result.maturity_benefits, [0.0] * 11 + [1000.0])
        self.assertEqual(result.claim_expenses, [0.0] * 11 + [100.0])
        self.assertEqual(result.net_outgo, [-56.0] + [0.0] * 10 + [1100.0])
        self.assertEqual(result.opening_reserve, 1044.0)

    def test_monthly_instalments_and_deaths_before_surrenders(self) -> None:
        policy = replace(LIFE, instalments_per_year=12, completed_months=10)
        # Half die each month, then half of the survivors surrender if allowed.
        assumptions = replace(
            BASE,
            mortality=lambda age: 1 - 0.5**12,
            lapse=lambda year: 1 - 0.5**12,
            instalment_factor=0.1,
            cash_value=lambda month: 20.0 * month,
            claim_expense_share=0.1,
        )
        result = project(policy, assumptions, "be")
        self.assertEqual(result.lives_start, [1.0, 0.25])
        self.assertEqual(result.premiums, [12.0, 3.0])
        self.assertEqual(result.deaths, [0.5, 0.125])
        self.assertEqual(result.lapses, [0.25, 0.0])
        self.assertEqual(result.maturities, [0.0, 0.125])
        self.assertEqual(result.death_benefits, [500.0, 125.0])
        self.assertEqual(result.surrender_benefits, [55.0, 0.0])
        self.assertEqual(result.maturity_benefits, [0.0, 125.0])
        self.assertEqual(result.claim_expenses, [50.0, 25.0])
        self.assertEqual(result.opening_reserve, 865.0)

    def test_lives_reconcile_every_month(self) -> None:
        policy = replace(TERM, policy_term=11, premium_years=11, level_period=10)
        assumptions = replace(
            BASE,
            mortality=lambda age: 0.02,
            lapse=lambda year: 0.1,
            extra_lapse=lambda row: 0.4,
            cash_value=lambda month: 100.0,
        )
        result = project(policy, assumptions, "be")
        lives = 1.0
        for t in range(132):
            self.assertEqual(result.lives_start[t], lives)
            exits = result.deaths[t] + result.lapses[t] + result.maturities[t]
            self.assertAlmostEqual(result.lives_end[t] + exits, lives)
            lives = result.lives_end[t]
        self.assertEqual(lives, 0.0)
        self.assertEqual(sum(result.surrender_benefits), 0.0)

    def test_extra_lapse_precedes_the_first_renewal(self) -> None:
        policy = replace(
            TERM,
            policy_term=13,
            premium_years=13,
            level_period=10,
            completed_months=119,
            policy_fee=4.0,
            sum_assured=2000.0,
        )
        assumptions = replace(
            BASE,
            lapse=lambda year: 0.1 if year == 10 else 0.0,
            lapse_margin=1.0,
            extra_lapse=lambda row: {1: 0.25, 2: 0.5}[row],
            extra_lapse_rows=2,
            commission=lambda year: {1: 0.8, 2: 0.25}[year],
            commission_rows=2,
            renewal_rate_per_1000=lambda age: age - 20.0,
            renewal_fixed=72.0,  # More than any renewal premium, so the years count.
        )
        result = project(policy, assumptions, "reserving")
        # 80% survive ordinary lapse and 75% of those survive the extra lapse.
        self.assertAlmostEqual(result.lapses[0], 0.4)
        self.assertEqual(result.premiums[0], 0.0)
        self.assertAlmostEqual(result.premiums[1], 0.6 * 64)
        self.assertAlmostEqual(result.commissions[1], 0.6 * 16)
        self.assertAlmostEqual(result.premiums[13], 0.3 * 66)
        self.assertAlmostEqual(result.premiums[25], 0.15 * 68)
        self.assertAlmostEqual(project(policy, assumptions, "be").lapses[0], 0.325)

    def test_profit_after_the_level_period_makes_all_survivors_lapse(self) -> None:
        policy = replace(
            TERM, policy_term=11, premium_years=11, level_period=10, completed_months=119
        )
        assumptions = replace(
            BASE,
            renewal_rate_per_1000=lambda age: 120.0,
            renewal_fixed=120.0,
            vroi=lambda year: 1.1**12 - 1,
        )
        # The renewal premium of 120 comes before eleven of the twelve expenses of 10.
        result = project(policy, assumptions, "reserving")
        self.assertEqual(result.lapses, [1.0] + [0.0] * 12)
        self.assertEqual(result.lives_start, [1.0] + [0.0] * 12)
        self.assertEqual(result.premiums, [0.0] * 13)
        self.assertEqual(result.renewal_expenses, [10.0] + [0.0] * 12)
        self.assertAlmostEqual(result.opening_reserve, 10.0)
        # At zero interest the two amounts tie and the renewal counts.
        flat = project(policy, replace(assumptions, vroi=BASE.vroi), "reserving")
        self.assertEqual(flat.premiums[1], 120.0)
        self.assertEqual(project(policy, assumptions, "be").premiums[1], 120.0)

    def test_profit_on_a_policy_already_past_the_level_period(self) -> None:
        policy = replace(
            TERM,
            policy_term=11,
            premium_years=11,
            level_period=10,
            completed_months=130,
            instalments_per_year=12,
        )
        assumptions = replace(
            BASE,
            renewal_rate_per_1000=lambda age: 240.0,
            instalment_factor=1 / 12,
            commission=lambda year: 0.25,
            renewal_fixed=120.0,
        )
        # Each remaining instalment of 20 costs 5 commission and 10 expenses.
        result = project(policy, assumptions, "reserving")
        for name, values in vars(result).items():
            if not name.startswith("opening"):
                self.assertEqual(values, [0.0, 0.0], name)
        self.assertEqual(result.opening_reserve, 0.0)
        self.assertEqual(project(policy, assumptions, "be").net_outgo, [-5.0, -5.0])

    def test_mortality_factor_starts_in_the_first_renewal_year(self) -> None:
        policy = replace(
            TERM,
            policy_term=13,
            premium_years=13,
            level_period=10,
            completed_months=119,
            rating=2.0,
        )
        assumptions = replace(
            BASE,
            mortality=lambda age: 0.0 if age == 49 else 0.125,
            mortality_factor=lambda row: {1: 2.0, 2: 3.0}[row],
            mortality_factor_rows=2,
            mortality_margin=1.0,
        )
        be = project(policy, assumptions, "be")
        self.assertEqual(be.deaths[0], 0.0)
        self.assertAlmostEqual(be.lives_end[12], 0.5)
        self.assertAlmostEqual(be.lives_end[24], 0.125)
        self.assertAlmostEqual(be.maturities[-1], 0.03125)
        reserve = project(replace(policy, completed_months=132), assumptions, "reserving")
        self.assertEqual(reserve.deaths[0], 1.0)

    def test_interest_and_inflation_count_from_valuation(self) -> None:
        policy = replace(LIFE, issue_age=118, policy_term=3, completed_months=23)
        assumptions = replace(
            BASE,
            renewal_fixed=120.0,
            inflation=0.2,
            expense_margin=0.5,
            vroi=lambda year: {1: 0.0, 2: 1.1**12 - 1}[year],
        )
        result = project(policy, assumptions, "reserving")
        self.assertEqual(result.premiums, [0.0] * 13)
        self.assertEqual(result.renewal_expenses[0], 15.0)
        self.assertAlmostEqual(result.renewal_expenses[12], 18.0)
        self.assertAlmostEqual(result.net_outgo[12], 1019.8)
        self.assertAlmostEqual(result.opening_reserve, sum(result.net_outgo[:12]) + 1019.8 / 1.1)
        be = project(policy, assumptions, "be")
        self.assertEqual(be.net_outgo[12], 1012.0)

    def test_yearly_expense_in_months_without_a_premium(self) -> None:
        policy = replace(LIFE, issue_age=119, policy_term=2, premium_years=2, completed_months=12)
        assumptions = replace(BASE, renewal_premium_share=0.5, roi=lambda year: 1.1**12 - 1)
        result = project(policy, assumptions, "be")
        self.assertEqual(result.renewal_expenses, [5.0] * 12)
        self.assertAlmostEqual(result.net_outgo[0], -126.5)
        self.assertAlmostEqual(result.net_outgo[1], 5.5)
        self.assertAlmostEqual(result.net_outgo[-1], 1005.5)

    def test_two_months_of_discount_on_the_maturity_payment(self) -> None:
        policy = replace(LIFE, completed_months=10, sum_assured=121.0)
        assumptions = replace(BASE, roi=lambda year: 1.1**12 - 1)
        result = project(policy, assumptions, "be")
        self.assertAlmostEqual(result.opening_reserve, 100.0)

    def test_semiannual_lapses_continue_after_premiums_stop(self) -> None:
        policy = replace(
            LIFE, issue_age=119, policy_term=2, instalments_per_year=2, completed_months=12
        )
        assumptions = replace(
            BASE,
            lapse=lambda year: 0.75,
            cash_value=lambda month: {18: 40.0}[month],
            renewal_fixed=12.0,
            renewal_premium_share=0.5,
        )
        result = project(policy, assumptions, "be")
        self.assertEqual(result.lapses, [0.0] * 5 + [0.5] + [0.0] * 6)
        self.assertEqual(result.surrender_benefits[5], 20.0)
        self.assertEqual(result.renewal_expenses, [1.0] * 6 + [0.5] * 6)
        self.assertEqual(result.opening_reserve, 529.0)


if __name__ == "__main__":
    unittest.main()
