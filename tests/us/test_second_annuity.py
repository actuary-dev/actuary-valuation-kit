"""Hand calculations for the independent annuity model."""

import unittest
from dataclasses import replace

from tests.us.second_annuity import (
    Assumptions,
    FixedAnnuity,
    IncomeAnnuity,
    allocate,
    exclusion_ratio,
    formula_reserve_fixed,
    formula_reserve_income,
    project_fixed,
    project_income,
    scenario_rates,
    scenario_reserve,
    single_scenario_ratio,
    stochastic_reserve,
    valuation_letter,
)

FIXED = FixedAnnuity(2026, 1, 60, 0, 100.0, 0.0, 0.0, 1, 1)
INCOME = IncomeAnnuity(2026, 2, 70, 0, 10.0, 0, False, True)


class FixedTests(unittest.TestCase):
    def test_one_year_zero_interest(self) -> None:
        a = Assumptions(
            roi=[0.0] * 12,
            maintenance_expense=12.0,
            account_expense=0.12,
            expense_margin=0.25,
            guarantee_end_surrenders_us_fixed_annuity=lambda years: 1.0,
        )
        out = project_fixed(FIXED, a)
        self.assertEqual(out.start, [2.5] * 12)
        self.assertEqual(out.contracts_start, [1.0] * 12)
        self.assertEqual(out.contracts_end, [1.0] * 11 + [0.0])
        self.assertEqual(out.surrenders, [0.0] * 12)
        self.assertEqual(out.ends[-1], 1.0)
        self.assertEqual(out.end, [0.0] * 11 + [100.0])
        self.assertEqual(out.maturity_benefits, out.end)
        self.assertEqual(formula_reserve_fixed(FIXED, a), 100.0)

    def test_deaths_first_then_ordinary_and_extra_surrenders(self) -> None:
        p = replace(FIXED, completed_months=11, contract_years=2)
        a = Assumptions(
            roi=[0.0],
            own_mortality=lambda age: 1 - 0.5**12,
            surrender_rate=lambda k: 1 - 0.5**12,
            surrender_charge=lambda k: 0.4,
            guarantee_end_surrenders_us_fixed_annuity=lambda years: 0.5,
        )
        out = project_fixed(p, a, 1)
        self.assertAlmostEqual(out.death_benefits[0], 50.0)
        self.assertAlmostEqual(out.surrender_benefits[0], 37.5)
        self.assertAlmostEqual(out.contracts_end[0], 0.125)

    def test_rate_response_and_charge(self) -> None:
        # New money earns 30%. After threshold and deterrence, add 10% to a base of 20%.
        a = Assumptions(
            roi=[1.3 ** (1 / 12) - 1],
            surrender_rate=lambda k: 0.2,
            factor=0.5,
            largest_decrease=0.04,
            surrender_margin=0.25,
            rate_response=1.0,
            rate_threshold=0.1,
            surrender_charge=lambda k: 0.25,
            charge_deterrent=2.0,
        )
        out = project_fixed(FIXED, a, 1)
        self.assertAlmostEqual(out.surrender_benefits[0], 75 * (1 - 0.7 ** (1 / 12)))

    def test_after_guarantee(self) -> None:
        annual = 1.01**12 - 1
        p = replace(FIXED, completed_months=22, contract_years=3, credited_rate=annual)
        a = Assumptions(roi=[0.0, 0.0, 0.02], crediting_spread=0.03)
        out = project_fixed(p, a, 3)
        self.assertEqual(out.credited_rate[:2], [annual, annual])
        self.assertAlmostEqual(out.credited_rate[2], 1.02**12 - 1 - 0.03)
        self.assertAlmostEqual(out.account[1], 102.01)
        self.assertAlmostEqual(formula_reserve_fixed(p, a), 102.01)
        self.assertAlmostEqual(formula_reserve_fixed(p, a, 1, 200, annual, 0.5), 101.0)
        self.assertAlmostEqual(formula_reserve_fixed(p, a, 2, 200, annual), 200.0)

    def test_choose_middle_year_end(self) -> None:
        # Now 70, year one 70/1.1, year two 100/1.21, year three 100/1.331.
        p = replace(FIXED, guarantee_years=2, contract_years=3)
        a = Assumptions(
            surrender_charge=lambda k: 0.3,
            us_fixed_annuity_valuation_rates=lambda year, years: 0.1,
        )
        self.assertAlmostEqual(formula_reserve_fixed(p, a), 100 / 1.21)
        no_charge = replace(a, surrender_charge=lambda k: 0.0)
        self.assertEqual(formula_reserve_fixed(FIXED, no_charge), 100.0)

    def test_death_before_charged_year_end(self) -> None:
        # About half die for 100, survivors can take 80. A year longer costs half the value.
        p = replace(FIXED, completed_months=11, guarantee_years=2, contract_years=2)
        a = Assumptions(
            surrender_charge=lambda k: 0.2,
            valuation_mortality=lambda age: 0.999756 if age == 60 else 0.0,
            us_fixed_annuity_valuation_rates=lambda year, years: 1.0,
        )
        stay = 0.000244 ** (1 / 12)
        expected = (100 * (1 - stay) + 80 * stay) / 2 ** (1 / 12)
        self.assertAlmostEqual(formula_reserve_fixed(p, a), expected)


class IncomeTests(unittest.TestCase):
    def test_terminal_month_and_payment_timing(self) -> None:
        a = Assumptions(annuity_terminal_age=71, expense_per_payment=2.0, expense_margin=0.5)
        due = replace(INCOME, in_advance=True)
        arrears = project_income(INCOME, a)
        advance = project_income(due, a)
        self.assertEqual(arrears.end, [13.0] * 12)
        self.assertEqual(advance.start, [13.0] * 12)
        self.assertEqual(arrears.start, advance.end)
        self.assertEqual(advance.ends[-1], 1.0)
        self.assertEqual(formula_reserve_income(INCOME, a), 120.0)
        self.assertEqual(formula_reserve_income(due, a), 120.0)

    def test_death_inside_guarantee(self) -> None:
        a = Assumptions(
            own_mortality=lambda age: 1.0,
            valuation_mortality=lambda age: 1.0,
            annuity_terminal_age=71,
            expense_per_payment=2.0,
            inflation=1.1**12 - 1,
        )
        for advance in (False, True):
            p = replace(INCOME, guarantee_months=2, in_advance=advance)
            out = project_income(p, a, 3)
            self.assertEqual(out.deaths, [1.0, 0.0, 0.0])
            self.assertEqual(out.guarantee_only_end, [1.0, 0.0, 0.0])
            self.assertEqual(out.income_payments, [10.0, 10.0, 0.0])
            payments = out.start if advance else out.end
            self.assertEqual(payments, [12.0, 12.2, 0.0])
            self.assertEqual(formula_reserve_income(p, a), 20.0)
            self.assertEqual(formula_reserve_income(p, a, 1, 0.0, 1.0), 10.0)
            last = replace(p, completed_months=1)
            self.assertEqual(project_income(last, a, 1).income_payments, [10.0])

    def test_already_dead_and_discounting(self) -> None:
        p = replace(INCOME, guarantee_months=2, alive=False)
        rates = {(2026, 2, "C"): 2.0**12 - 1}
        a = Assumptions(us_income_annuity_valuation_rates=lambda y, q, code: rates[y, q, code])
        self.assertEqual(project_income(p, a).guarantee_only_start, [1.0, 1.0])
        self.assertAlmostEqual(formula_reserve_income(p, a), 7.5)
        self.assertAlmostEqual(formula_reserve_income(replace(p, in_advance=True), a), 15.0)

    def test_guarantee_outlasts_terminal_age(self) -> None:
        p = replace(INCOME, completed_months=11, guarantee_months=13)
        a = Assumptions(annuity_terminal_age=71)
        out = project_income(p, a)
        self.assertEqual(out.living_end, [0.0, 0.0])
        self.assertEqual(out.guarantee_only_end, [1.0, 0.0])
        self.assertEqual(out.end, [10.0, 10.0])
        self.assertEqual(formula_reserve_income(p, a), 20.0)

    def test_round_after_improvement_before_monthly_conversion(self) -> None:
        # Two payments left. In 2027, 0.2469134 * 0.5 rounds to 0.123457.
        p = replace(INCOME, completed_months=22)
        a = Assumptions(
            annuity_terminal_age=72,
            valuation_mortality_year=2026,
            valuation_mortality=lambda age: {71: 0.2469134}[age],
            improvement_scale=lambda age: 0.5,
        )
        stay = (1 - 0.123457) ** (1 / 12)
        expected = 10 * (stay + stay**2)
        self.assertAlmostEqual(formula_reserve_income(p, a), expected, places=11)

    def test_survival_through_guaranteed_month(self) -> None:
        p = replace(INCOME, completed_months=9, guarantee_months=10)
        a = Assumptions(annuity_terminal_age=71, valuation_mortality=lambda age: 0.999756)
        stay = 0.000244 ** (1 / 12)
        # Month 10 is certain, months 11 and 12 need survival: to their end, or to their start.
        self.assertAlmostEqual(formula_reserve_income(p, a), 10 * (1 + stay**2 + stay**3))
        due = replace(p, in_advance=True)
        self.assertAlmostEqual(formula_reserve_income(due, a), 10 * (1 + stay + stay**2))

    def test_own_mortality_capped_before_improvement(self) -> None:
        a = Assumptions(
            own_mortality=lambda age: 0.8 if age == 71 else 0.0,
            mortality_margin=0.5,
            future_mortality_improvement=0.5,
        )
        out = project_income(INCOME, a, 13)
        self.assertEqual(out.living_end[11], 1.0)
        self.assertAlmostEqual(out.living_end[12], 0.5 ** (1 / 12))

    def test_letter_borders(self) -> None:
        cases = [
            (65, "DCCBBA"),
            (66, "DCCBBB"),
            (125, "DCCBBB"),
            (126, "DCCCCC"),
            (185, "DCCCCC"),
            (186, "DDDDDD"),
        ]
        for months, expected in cases:
            ages = [69, 70, 79, 80, 89, 90]
            self.assertEqual("".join(valuation_letter(months, age) for age in ages), expected)


class ScenarioTests(unittest.TestCase):
    def test_new_money_and_portfolio(self) -> None:
        a, growth = scenario_rates(Assumptions(spread=0.03), [0.0, 0.2], 2)
        self.assertAlmostEqual((1 + a.roi[1]) ** 12, 1.24)
        self.assertEqual(growth[0], 1.0)
        self.assertAlmostEqual(growth[1] ** 12, 1 + 0.24 / 12)

    def test_year_ends_and_floor(self) -> None:
        start = [10.0] + [0.0] * 12
        end = [20.0, -10.0] + [0.0] * 10 + [-20.0]
        growth = [2.0] + [1.0] * 12
        self.assertEqual(scenario_reserve(start, end, growth, 0.0), 15.0)
        self.assertEqual(scenario_reserve(start, end, growth, 16.0), 16.0)
        self.assertEqual(scenario_reserve([1.0], [4.0], [2.0], 0.0), 3.0)

    def test_two_ratios(self) -> None:
        own = dict.fromkeys(range(1, 17), 100.0)
        own[12] = 99.0
        low = own | {9: 106.0}
        high = own | {1: 105.0}
        self.assertEqual(exclusion_ratio(low, own, high, 100.0), 0.06)
        self.assertEqual(single_scenario_ratio(own, 20.0), 0.05)

    def test_worst_average_and_sharing_scenario(self) -> None:
        # The tail includes all of 10 and half of 7.
        self.assertEqual(stochastic_reserve({1: 10, 2: 7, 3: 5, 4: 1, 5: 0}), (9.0, 2))
        self.assertEqual(stochastic_reserve({2: 1.73, 1: 1.73}), (1.73, 1))

    def test_share_excess(self) -> None:
        self.assertEqual(allocate(60, [12, 24, 12], [10, 20, None]), [16, 32, 12])
        self.assertEqual(allocate(45, [8, 20], [10, None]), [15, 30])

    def test_shortfall_reduces_only_income(self) -> None:
        self.assertEqual(allocate(25, [15, 10, 20], [10, None, None]), [10, 5, 10])


if __name__ == "__main__":
    unittest.main()
