"""What each validation test proves, and the page that shows it.

`python tests/validation/evidence.py` from the project root writes the tables of
`docs/validation-report.md`. The saved tables are read from their folder, the runs and bases a
product offers from the capability manifest, so neither can be claimed here.
"""

import sys
from pathlib import Path
from typing import Any

from avk.api import capability_manifest

ROOT = Path(__file__).parents[2]
DOCUMENT = ROOT / "docs" / "validation-report.md"
START, END = "<!-- matrix: start -->", "<!-- matrix: end -->"

CHECKS = {
    "calculator": "Second calculation",
    "example": "Known answer",
    "identity": "Identity",
    "limit": "Limit case",
    "order": "Order and split",
    "saved": "Saved table",
}
SAVED = {
    "valuation": "Valuation",
    "cases": "Cases",
    "capital": "StressCapital",
    "measurement": "IFRS17",
    "rollforward": "IFRS17 roll-forward",
}
GENERAL = (
    "TERM",
    "CREDIT_LIFE",
    "ACCIDENTAL_DEATH_RIDER",
    "CRITICAL_ILLNESS_RIDER",
    "DISABILITY_RIDER",
)
RIDERS = GENERAL[2:]
FEE = ("PARTICIPATING", "UNIT_LINKED")
ACCOUNTS = ("NONPAR_SAVINGS", "DEFERRED_ANNUITY", "UNIVERSAL_LIFE")
US = ("US_TERM", "US_WHOLE_LIFE")
US_UL = ("US_UNIVERSAL_LIFE",)
US_ANNUITIES = ("US_FIXED_ANNUITY", "US_INCOME_ANNUITY")
EVERY = (*GENERAL, *FEE, *ACCOUNTS, "IMMEDIATE_ANNUITY")
V, C, S, G, R, T, U, Q = (*SAVED.values(), "TechnicalProvisions", "USReserves", "SolvencyII")
HERE = "tests/validation/test_"
PROPERTY = f"{HERE}properties.py::test_"
MEASURE = f"{HERE}general_measurement.py::test_"
OTHER = f"{HERE}other_runs.py::test_"
UL, PAR = "tests/unit_linked/test_", "tests/participating/test_"

# Test, kind of check, runs, products, and the bases when it is not all the run offers.
Entry = tuple[str, str, tuple[str, ...], tuple[str, ...], tuple[str, ...]]
ALL: tuple[str, ...] = ()
BE = ("be",)
EVIDENCE: list[Entry] = [
    ("tests/us_gaap/test_accounts.py::test_last_month",
     "example", ("USGAAP",), US_UL, BE),
    ("tests/us_gaap/test_accounts.py::test_load_and_surrender",
     "example", ("USGAAP",), US_UL, BE),
    ("tests/us_gaap/test_accounts.py::test_mean_before_ratio",
     "identity", ("USGAAP",), US_UL, BE),
    ("tests/us_gaap/test_accounts.py::test_account_movement",
     "example", ("USGAAP",), (*US_UL, "US_FIXED_ANNUITY"), BE),
    ("tests/us_gaap/test_accounts.py::test_account_batches",
     "order", ("USGAAP",), (*US_UL, "US_FIXED_ANNUITY"), BE),
    ("tests/us_gaap/test_second_us_gaap_accounts.py::test_demo",
     "calculator", ("USGAAP",), (*US_UL, "US_FIXED_ANNUITY"), BE),
    ("tests/us_gaap/test_second_us_gaap_accounts.py::test_examples",
     "calculator", ("USGAAP",), (*US_UL, "US_FIXED_ANNUITY"), BE),
    ("tests/us_gaap/test_second_us_gaap.py::test_demo",
     "calculator", ("USGAAP",), (*US, "US_INCOME_ANNUITY"), BE),
    ("tests/us_gaap/test_gaap.py::test_exit_and_replacement_movements",
     "example", ("USGAAP",), ("US_INCOME_ANNUITY",), BE),
    ("tests/us_gaap/test_gaap.py::test_level_mortality",
     "example", ("USGAAP",), ("US_TERM",), BE),
    ("tests/us_gaap/test_gaap.py::test_single_premium",
     "example", ("USGAAP",), ("US_INCOME_ANNUITY",), BE),
    ("tests/us_gaap/test_gaap.py::test_whole_life_limited_service",
     "example", ("USGAAP",), ("US_WHOLE_LIFE",), BE),
    ("tests/us_gaap/test_gaap.py::test_income_movement_and_no_expenses",
     "identity", ("USGAAP",), ("US_INCOME_ANNUITY",), BE),
    ("tests/us_gaap/test_gaap.py::test_cap_floor_and_transition",
     "limit", ("USGAAP",), ("US_TERM",), BE),
    ("tests/us_gaap/test_gaap.py::test_split_and_movement",
     "identity", ("USGAAP",), ("US_TERM",), BE),
    ("tests/us_gaap/test_gaap.py::test_threads_and_batches",
     "order", ("USGAAP",), (*US, "US_INCOME_ANNUITY"), BE),
    (f"{HERE}term_valuation.py::test_monthly_figures_of_each_policy_on_both_bases",
     "calculator", (V,), ("TERM",), ALL),
    (f"{HERE}term_valuation.py::test_monthly_figures_of_a_case",
     "calculator", (C,), ("TERM",), ALL),
    ("tests/credit_life/test_reference_cases.py::test_every_state_and_shock_on_both_bases",
     "calculator", (V, C), ("CREDIT_LIFE",), ALL),
    ("tests/riders/test_reference_cases.py::test_every_state_and_shock_on_both_bases",
     "calculator", (V, C), RIDERS, ALL),
    ("tests/savings/test_reference_cases.py::test_every_shock_on_both_bases",
     "calculator", (V, C), ("NONPAR_SAVINGS", "DEFERRED_ANNUITY"), ALL),
    ("tests/universal_life/test_reference_cases.py::test_every_state_and_shock_on_both_bases",
     "calculator", (V, C), ("UNIVERSAL_LIFE",), ALL),
    ("tests/immediate_annuity/test_reference_cases.py::test_every_state_and_shock_on_both_bases",
     "calculator", (V, C), ("IMMEDIATE_ANNUITY",), ALL),
    (f"{UL}oracle.py::test_oracle_reconciles_every_output_column",
     "calculator", (V,), ("UNIT_LINKED",), ALL),
    (f"{PAR}kernel_parity_p2b.py::test_valuation_matches_oracle",
     "calculator", (V,), ("PARTICIPATING",), ALL),
    (f"{PAR}named_cases.py::test_a_named_case_matches_the_independent_model",
     "calculator", (C,), ("PARTICIPATING",), ALL),
    ("tests/us/test_us_life.py::test_projection_matches_the_second_projection",
     "calculator", (V,), US, ALL),
    ("tests/us/test_us_life.py::test_reserve_matches_the_second_calculation",
     "calculator", (V,), US, ("reserving",)),
    ("tests/us/test_us_life.py::test_a_named_case_matches_the_second_projection",
     "calculator", (C,), US, ALL),
    ("tests/us/test_us_annuity.py::test_annuity_matches_the_second_calculation",
     "calculator", (V,), US_ANNUITIES, ALL),
    ("tests/us/test_us_annuity.py::test_a_named_case_matches_the_second_projection",
     "calculator", (C,), US_ANNUITIES, ALL),
    ("tests/us/test_us_reserves.py::test_reserves_match_the_second_calculation",
     "calculator", (U,), US, ALL),
    ("tests/us/test_us_ulsg.py::test_every_step_of_the_net_premium_reserve",
     "calculator", (V,), US_UL, ("reserving",)),
    ("tests/us/test_us_ulsg.py::test_every_projected_month",
     "calculator", (V,), US_UL, ALL),
    ("tests/us/test_us_ulsg.py::test_a_named_case_matches_the_second_projection",
     "calculator", (C,), US_UL, ALL),
    ("tests/us/test_us_ulsg.py::test_every_reserve_of_the_group",
     "calculator", (U,), US_UL, ALL),
    ("tests/us/test_us_ulsg.py::test_the_cases_reach_what_they_name",
     "limit", (V,), US_UL, ("reserving",)),
    ("tests/us/test_us_vm22.py::test_every_amount_matches_the_second_calculation",
     "calculator", ("USAnnuityReserves",), US_ANNUITIES, ALL),
    ("tests/us/test_published_examples.py::"
     "test_term_example_of_the_soa_smaller_insurance_company_section",
     "example", (V,), ("US_TERM",), ("reserving",)),
    ("tests/us/test_published_examples.py::"
     "test_modified_premium_example_of_an_insurance_textbook",
     "example", (V,), ("US_WHOLE_LIFE",), ("reserving",)),
    ("tests/solvency_ii/test_best_estimate.py::"
     "test_every_product_agrees_with_the_second_calculation", "calculator", (Q,), EVERY, ALL),
    ("tests/solvency_ii/test_requirement.py::"
     "test_every_figure_agrees_with_the_second_calculation", "calculator", (Q,), EVERY, ALL),
    ("tests/solvency_ii/test_second_time_value.py::test_whole_run",
     "calculator", (Q,), ("UNIVERSAL_LIFE", "UNIT_LINKED", "PARTICIPATING"), ALL),
    ("tests/solvency_ii/test_second_time_value.py::test_participating_months",
     "calculator", (Q,), ("PARTICIPATING",), ALL),
    ("tests/solvency_ii/test_second_time_value.py::test_bond",
     "example", (Q,), ("UNIT_LINKED",), ALL),
    (f"{HERE}stress_capital.py::test_capital_of_each_policy_and_of_the_book",
     "calculator", (S,), GENERAL, ALL),
    (f"{UL}oracle_capital.py::test_oracle_stress_capital",
     "calculator", (S,), ("UNIT_LINKED",), ALL),
    (f"{PAR}stress_capital.py::test_participating_stress_and_two_stage_run",
     "calculator", (S,), ("PARTICIPATING",), ALL),
    (f"{MEASURE}monthly_cash_flows_and_present_values", "calculator", (G,), GENERAL, ALL),
    (f"{MEASURE}first_recognition_and_groups", "calculator", (G,), GENERAL, ALL),
    (f"{UL}oracle_ifrs17.py::"
     "test_oracle_in_force_vfa_excludes_residual_credits_from_external_cashflows",
     "calculator", (G,), ("UNIT_LINKED",), ALL),
    (f"{UL}ifrs17_recognition.py::test_recognition_balances_match_scalar_issue_cashflows",
     "calculator", (G,), ("UNIT_LINKED",), ALL),
    (f"{PAR}kernel_parity_p4.py::test_ifrs17_live_parity",
     "calculator", (G,), ("PARTICIPATING",), ALL),
    (f"{MEASURE}roll_forward_with_new_business_leavers_and_new_assumptions",
     "calculator", (R,), GENERAL, ALL),
    (f"{HERE}variable_fee.py::test_groups_move_as_the_policies_say",
     "calculator", (R,), FEE, ALL),
    (f"{OTHER}technical_provisions_of_each_group", "calculator", (T,), GENERAL, ALL),
    (f"{HERE}opening_reserve.py::test_a_policy_in_force_brings_its_reserve",
     "example", (V,), ("TERM",), ALL),
    (f"{HERE}opening_reserve.py::test_a_policy_that_starts_later_pays_for_its_first_reserve",
     "example", (V,), ("TERM",), ALL),
    (f"{HERE}opening_reserve.py::test_an_ifrs_17_run_shows_the_same_profit_and_value",
     "identity", (G,), GENERAL, ALL),
    (f"{HERE}start_dates.py::test_nobody_dies_of_a_catastrophe_before_the_cover_starts",
     "example", (S,), ("TERM",), ALL),
    (f"{HERE}start_dates.py::test_a_rider_that_starts_on_the_31st_pays_in_its_first_month",
     "example", (V,), ("ACCIDENTAL_DEATH_RIDER",), BE),
    (f"{HERE}start_dates.py::test_at_a_month_end_the_day_of_the_start_does_not_count",
     "identity", (V, G), RIDERS, ALL),
    (f"{HERE}published_examples.py::test_standard_ultimate_life_table_annuities_and_endowments",
     "example", (V,), ("TERM",), BE),
    (f"{HERE}published_examples.py::test_ifrs17_example_1_first_recognition",
     "example", (G,), GENERAL, ALL),
    ("tests/savings/test_deferred.py::test_guarantee_only_contract_is_a_certain_annuity",
     "example", (V,), ("DEFERRED_ANNUITY",), ALL),
    ("tests/immediate_annuity/test_acceptance.py::test_twelve_guaranteed_arrears_payments",
     "example", (V,), ("IMMEDIATE_ANNUITY",), ALL),
    ("tests/universal_life/test_ledger.py::test_hand_reconciled_year",
     "example", (V,), ("UNIVERSAL_LIFE",), ALL),
    ("tests/regression/test_credit_life_outstanding_loan.py::"
     "test_no_interest_example_opens_at_75000", "example", (V,), ("CREDIT_LIFE",), ALL),
    (f"{PAR}capital_profit.py::test_held_capital_and_discounted_profit",
     "example", (V,), ("PARTICIPATING",), BE),
    (f"{PROPERTY}every_life_is_somewhere", "identity", (V,), EVERY, ALL),
    (f"{PROPERTY}the_next_month_opens_where_the_last_one_closed", "identity", (V,), EVERY, ALL),
    (f"{PROPERTY}the_account_ledger_closes", "identity", (V,), ACCOUNTS, ALL),
    (f"{PROPERTY}a_book_written_twice_doubles_the_totals", "identity", (V,),
     tuple(p for p in EVERY if p != "UNIT_LINKED"), ALL),
    (f"{PROPERTY}amounts_twice_as_large_double_the_benefits", "identity", (V,),
     tuple(p for p in EVERY if p not in ("UNIT_LINKED", "UNIVERSAL_LIFE")), ALL),
    (f"{OTHER}a_named_case_equals_a_run_on_the_changed_table", "identity", (C,),
     ("TERM",), ALL),
    (f"{OTHER}a_named_case_equals_a_run_on_the_changed_table", "identity", (C,),
     ("PARTICIPATING",), ("be", "mc")),
    (f"{UL}ifrs17_vfa.py::test_vfa_identity", "identity", (G,), ("UNIT_LINKED",), ALL),
    (f"{PAR}ifrs17_columns.py::test_ifrs17_identities", "identity", (G,), ("PARTICIPATING",), ALL),
    ("tests/runs/test_measurement_paths.py::"
     "test_rollforward_movements_reconcile_for_every_group_and_the_total",
     "identity", (R,), ("TERM",), ALL),
    (f"{UL}ifrs17_rollforward.py::test_six_month_rollforward_balances_and_service",
     "identity", (R,), ("UNIT_LINKED",), ALL),
    ("tests/runs/test_technical_provisions.py::"
     "test_pooled_capital_and_margin_are_the_stress_capital_run",
     "identity", (T,), ("TERM",), ALL),
    (f"{PROPERTY}a_longer_projection_adds_nothing", "limit", (V,), EVERY, ALL),
    (f"{PROPERTY}without_interest_a_present_value_is_a_plain_sum", "limit", (V,),
     tuple(p for p in EVERY if p not in FEE), BE),
    (f"{PROPERTY}a_higher_death_rate_moves_the_liability_the_right_way", "limit", (V,),
     ("TERM", "IMMEDIATE_ANNUITY", "DEFERRED_ANNUITY"), BE),
    (f"{PROPERTY}the_order_of_the_policies_changes_no_figure", "order", (V,), EVERY, ALL),
    (f"{PROPERTY}two_halves_add_up_to_the_book", "order", (V,), EVERY, ALL),
    (f"{OTHER}the_order_of_the_policies_changes_no_group_or_total", "order", (S, G),
     (*GENERAL, *FEE), ALL),
]  # fmt: skip


Cell = tuple[str, str, str]


def offered() -> list[Cell]:
    """Every product, run and basis that AVK offers."""
    manifest: Any = capability_manifest()
    manifest = manifest if isinstance(manifest, dict) else manifest.as_dict()
    return [
        (product["code"], mode, basis)
        for product in manifest["products"]
        for mode, detail in product["modes"].items()
        for basis in (detail["bases"] if detail["supported"] else ())
    ]


def matrix() -> dict[Cell, dict[str, int]]:
    """The number of tests of each kind behind every offered figure."""
    cells: dict[Cell, dict[str, int]] = {cell: {} for cell in offered()}
    for _, kind, runs, products, bases in EVIDENCE:
        for cell, counts in cells.items():
            if cell[0] in products and cell[1] in runs and (not bases or cell[2] in bases):
                counts[kind] = counts.get(kind, 0) + 1
    for folder in (ROOT / "tests/saved/demo").glob("*/*/*"):
        for cell, counts in cells.items():
            if cell[:2] == (folder.parent.name, SAVED.get(folder.name)):
                counts["saved"] = counts.get("saved", 0) + 1
    return cells


def tables() -> str:
    cells = matrix()
    proven = sum("calculator" in kinds for kinds in cells.values())
    lines = [
        f"AVK offers {len(cells)} combinations of product, run and basis. A second calculation",
        f"covers {proven} of them. A number is the count of tests or saved books, a dash is a gap.",
        "",
    ]
    for product in sorted({cell[0] for cell in cells}):
        lines += [
            f"### {product}",
            "",
            f"| Run | Basis | {' | '.join(CHECKS.values())} |",
            f"| --- | --- |{' --- |' * len(CHECKS)}",
        ]
        for (code, mode, basis), kinds in cells.items():
            if code == product:
                counts = " | ".join(str(kinds.get(kind, "-")) for kind in CHECKS)
                lines.append(f"| {mode} | {basis} | {counts} |")
        lines.append("")
    open_cells = [f"- {' '.join(cell)}" for cell, held in cells.items() if "calculator" not in held]
    if open_cells:
        lines += ["### No second calculation yet", "", *open_cells, ""]
    lines += ["### The tests", "", "| Check | Test |", "| --- | --- |"]
    named = dict.fromkeys((kind, test) for test, kind, *_ in EVIDENCE)
    lines += [f"| {CHECKS[kind]} | `{test.replace('::', '` `')}` |" for kind, test in named]
    return "\n".join(lines)


def document(text: str) -> str:
    before, rest = text.split(START)
    return f"{before}{START}\n\n{tables()}\n\n{END}{rest.split(END)[1]}"


if __name__ == "__main__":
    DOCUMENT.write_text(
        document(DOCUMENT.read_text(encoding="utf-8")), encoding="utf-8", newline="\n"
    )
    sys.stdout.write(f"{DOCUMENT.relative_to(ROOT)} is up to date\n")
