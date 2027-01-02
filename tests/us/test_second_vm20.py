"""Hand calculations for the group reserves in docs/united-states.md."""

import math
import unittest
from dataclasses import replace

from tests.us.second_calculation import Policy
from tests.us.second_vm20 import (
    Cashflows,
    NetPremiumPolicy,
    benefit_value,
    earned_rates,
    exclusion_ratio,
    inside_range,
    minimum_reserve,
    net_premium_test,
    path_value,
    scenario_reserve,
    solved_assets,
    worst_average,
)

LIFE = Policy(
    product="whole_life",
    issue_age=118,
    sum_assured=120.0,
    annual_premium=60.0,
    instalments_per_year=2,
    completed_months=12,
    rating=2.0,
)


class ReserveTest(unittest.TestCase):
    def test_level_rates(self) -> None:
        # A 20% coupon earns 21% a year, plus a 1% spread.
        rates = earned_rates([0.2] * 36, 0.22, 2, 0.01, 36)
        self.assertEqual(len(rates), 36)
        for rate in rates:
            self.assertAlmostEqual(rate, 0.22)

    def test_one_part_replaced_each_month_over_a_year(self) -> None:
        # Time 0 is unused. The part bought at time 1 runs through month 13.
        coupons = [0.4, 0.2] + [0.0] * 12
        rates = earned_rates(coupons, 0.12, 1, 0.0, 14)
        self.assertAlmostEqual(rates[0], 0.12)
        self.assertAlmostEqual(rates[1], (11 * 0.12 + 0.21) / 12)
        self.assertAlmostEqual(rates[12], 0.21 / 12)
        self.assertEqual(rates[13], 0.0)

    def test_one_month_group(self) -> None:
        flows = Cashflows(start=[-120.0], end=[110.0], benefits=[99.0])
        rates = [1.1**12 - 1]
        self.assertAlmostEqual(path_value(flows, rates), -20.0)
        self.assertAlmostEqual(benefit_value(flows, rates), 90.0)
        self.assertAlmostEqual(path_value(flows, [0.0]), -10.0)

    def test_exclusion_compares_the_other_scenarios_with_nine(self) -> None:
        self.assertEqual(exclusion_ratio({9: 20.0, 12: 15.0, 1: 26.0}, 100.0), 0.06)
        self.assertEqual(exclusion_ratio({9: 20.0, 1: 15.0}, 100.0), -0.05)
        self.assertIsNone(exclusion_ratio({9: 20.0, 1: 15.0}, 0.0))

    def test_shortage_earns_interest_to_the_year_end(self) -> None:
        flows = Cashflows(start=[10.0], end=[33.0], benefits=[30.0])
        # (20 - 10) * 1.1 - 33 = -22. One further month grows the shortage to 44.
        rates = [1.1**12 - 1, 2.0**12 - 1] + [0.0] * 10
        reserve = scenario_reserve(flows, rates, [0.2] + [0.0] * 12, 20.0)
        self.assertAlmostEqual(reserve, 20 + 44 / (1 + 1.05 * 0.21))

    def test_worst_year_can_be_the_first_or_time_zero(self) -> None:
        flows = Cashflows([30.0] + [0.0] * 11 + [-40.0], [0.0] * 13, [0.0] * 13)
        self.assertEqual(scenario_reserve(flows, [0.0] * 24, [0.0] * 13, 50.0), 30.0)
        income = Cashflows([-10.0], [0.0], [0.0])
        self.assertEqual(scenario_reserve(income, [0.0] * 12, [0.0], 50.0), 0.0)

    def test_fraction_of_the_last_scenario(self) -> None:
        self.assertAlmostEqual(worst_average([2.0, 9.0, 6.0]), 9.0)
        # Five scenarios give one and a half observations.
        self.assertAlmostEqual(worst_average([1.0, 9.0, 2.0, 6.0, 3.0]), 8.0)

    def test_assets_equal_the_worst_reserve(self) -> None:
        flows = Cashflows([10.0], [30.0], [30.0])

        def average(assets: float) -> float:
            reserves = []
            for growth in (2.0, 3.0):
                rates = [growth**12 - 1] + [0.0] * 11
                reserves.append(scenario_reserve(flows, rates, [0.0], assets))
            return worst_average(reserves)

        # Year-end assets are 2A - 50 and 3A - 60. Both are nonnegative first at 25.
        self.assertTrue(math.isclose(solved_assets(average, 90.0), 25.0, rel_tol=1e-10))

    def test_range_includes_both_ends(self) -> None:
        self.assertFalse(inside_range(97.99, 100.0, 110.0))
        self.assertTrue(inside_range(98.0, 100.0, 110.0))
        self.assertTrue(inside_range(110.0, 100.0, 110.0))
        self.assertFalse(inside_range(110.01, 100.0, 110.0))
        self.assertTrue(inside_range(102.0, 100.0, 80.0))
        self.assertFalse(inside_range(-102.01, -100.0, -50.0))
        self.assertTrue(inside_range(-102.0, -100.0, -50.0))
        self.assertTrue(inside_range(0.0, -100.0, -50.0))
        self.assertFalse(inside_range(0.01, -100.0, -50.0))

    def test_minimum_with_a_negative_deterministic_reserve(self) -> None:
        self.assertEqual(minimum_reserve(100.0, 8.0, -5.0, None, False), 100.0)
        self.assertEqual(minimum_reserve(100.0, 8.0, -5.0, 105.0, False), 113.0)
        self.assertEqual(minimum_reserve(100.0, 8.0, 110.0, 105.0, False), 118.0)
        self.assertEqual(minimum_reserve(100.0, 8.0, 110.0, None, True), 100.0)
        self.assertEqual(minimum_reserve(100.0, 8.0, 110.0, 105.0, True), 118.0)


class NetPremiumTestCase(unittest.TestCase):
    def test_equal_claims_keep_prescribed_mortality_and_equal_premiums_pass(self) -> None:
        # No deaths. B = 120, a = 3, E = 120 / 2, so P = 60 for two more years.
        item = NetPremiumPolicy(LIFE, 0.0, lambda age: 0.0, lambda age: 0.0)
        result = net_premium_test([item])
        self.assertEqual(result.prescribed_claims, 0.0)
        self.assertEqual(result.own_claims, 0.0)
        self.assertEqual(result.mortality, "prescribed")
        self.assertEqual(result.net_premiums, 120.0)
        self.assertEqual(result.gross_premiums, 120.0)
        self.assertTrue(result.passes)

    def test_higher_own_claims_change_premiums_for_the_whole_group(self) -> None:
        policy = replace(LIFE, completed_months=13, annual_premium=65.0)
        # Year two has started. Its deaths count, its premium does not.
        first = NetPremiumPolicy(
            policy, 0.0, lambda age: 0.0, lambda age: 0.25 if age == 119 else 0.0
        )
        second = NetPremiumPolicy(
            policy, 0.0, lambda age: 0.125 if age == 119 else 0.0, lambda age: 0.0
        )
        result = net_premium_test([first, second])
        self.assertEqual(result.prescribed_claims, 30.0)
        self.assertEqual(result.own_claims, 60.0)
        self.assertEqual(result.mortality, "own")
        # First has a = 2.5 and E = 120 / 1.5 = 80, so P = 80. Second has P = 60.
        self.assertEqual(result.net_premiums, 140.0)
        self.assertEqual(result.gross_premiums, 130.0)
        self.assertFalse(result.passes)

    def test_paid_up_policy_still_contributes_discounted_deaths(self) -> None:
        policy = replace(LIFE, premium_years=1)
        item = NetPremiumPolicy(
            policy, 1.0, lambda age: 0.0, lambda age: 0.75 if age == 120 else 0.25
        )
        result = net_premium_test([item])
        # Half die in year two. The rest die in year three (rated mortality capped at one).
        death = 120 * 0.5 / math.log(2)
        self.assertAlmostEqual(result.own_claims, (0.5 + 0.5 / 2) * death)
        self.assertEqual(result.net_premiums, 0.0)
        self.assertEqual(result.gross_premiums, 0.0)


if __name__ == "__main__":
    unittest.main()
