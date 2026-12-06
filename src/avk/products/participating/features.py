"""Field catalogue of the participating product and regulation tables: one source of truth
for each field's kind, allowed values, range and meaning, checked vectorised over rows.

The rule type and checker are the unit-linked ones (`FieldRule`, `check_rules`)."""

from avk.products.participating.bindings import LIMITED_TERM_SLOTS, MODES
from avk.products.unit_linked.features import (
    FieldRule,
    amount,
    check_rules,
    code,
    flag,
    integer,
    multiple,
    rate,
)

__all__ = [
    "BONUS_RATE_FIELDS",
    "BONUS_SCALE_FIELDS",
    "DECLARED_RATE_FIELDS",
    "FUND_MIX_FIELDS",
    "FieldRule",
    "GSV_SCALE_FIELDS",
    "REGULATION_FIELDS",
    "VARIANT_FIELDS",
    "check_rules",
]


def positive(name: str, meaning: str) -> FieldRule:
    """A multiple or amount that must exceed zero."""
    return FieldRule(name, "multiple", None, 0.0, None, False, True, meaning)


VARIANT_FIELDS = (
    integer("variant_id", 0, "Unique integer key of the variant; keys the year-keyed scales"),
    integer("regime_id", 0, "Regulatory regime (`regime_id` of `par_regulation`)"),
    code("benefit_form", (1,), "1 endowment: benefit on death in the term and on survival to it"),
    integer("min_entry_age", 0, "Minimum age at entry, last birthday"),
    integer("max_entry_age", 0, "Maximum age at entry, last birthday"),
    integer("max_maturity_age", 0, "Maximum age at maturity: entry age plus term at most this"),
    integer("min_term", 1, "Minimum policy term, years"),
    integer("max_term", 1, "Maximum policy term, years"),
    *(
        integer(
            f"limited_ppt_{k}",
            0,
            "A limited premium payment term offered, years; 0 when the slot is unused",
        )
        for k in range(1, LIMITED_TERM_SLOTS + 1)
    ),
    amount("min_sum_assured", "Minimum basic sum assured"),
    *(
        amount(f"min_premium_{mode}", f"Minimum annualised premium, {mode.replace('_', '-')} mode")
        for mode in MODES.values()
    ),
    *(
        positive(
            f"modal_factor_{mode}",
            f"Modal factor of the {mode.replace('_', '-')} mode, applied to the annualised "
            "premium before it is divided into instalments",
        )
        for mode in MODES.values()
    ),
    flag("interim_bonus_on", "1 an interim bonus is paid on death between declarations"),
    integer(
        "terminal_bonus_first_year",
        1,
        "First completed policy year at which terminal bonus is payable",
    ),
    integer(
        "bonus_sv_first_year", 1, "First completed policy year with a surrender value of bonus"
    ),
    rate("bonus_sv_start_rate", "Surrender value of vested bonus at its first completed year"),
    rate("bonus_sv_maturity_rate", "Surrender value of vested bonus at maturity"),
    code(
        "ssv_basis",
        (0, 1, 2),
        "Special surrender value: 0 asset share, 1 present value of paid-up benefits, "
        "2 the greater of the two",
    ),
)

BONUS_RATE_FIELDS = (
    rate(
        "rate_reserving",
        "Reversionary bonus rate projected on the reserving basis (valuation bonus rate)",
        maximum_open=True,
    ),
    rate(
        "rate_be",
        "Reversionary bonus rate projected on the best-estimate basis (declared rate)",
        maximum_open=True,
    ),
    rate(
        "rate_mc",
        "Reversionary bonus rate projected on the market-consistent basis",
        maximum_open=True,
    ),
    positive("payout_target", "Aimed-for payout at maturity as a multiple of the asset share then"),
    code("bonus_mode", (0, 1), "0 the declared rate (`rate_be`); 1 the derived supportable rate"),
    code(
        "estate_absorbs",
        (0, 1),
        "Who bears the cost of guarantee: 0 the shareholder, 1 the estate",
    ),
    code(
        "coverage_unit_basis",
        (0, 1),
        "IFRS 17 coverage units: 0 sum assured on death plus vested bonus, 1 total benefit "
        "including expected terminal bonus",
    ),
    code("dynamic_bonus", (0, 1), "1 enables path-dependent best-estimate declarations"),
    multiple("rule_sensitivity", "Bonus rate response to investment experience"),
    rate("rule_max_cut", "Maximum cut in the declared rate at an anniversary"),
    rate("rule_max_rise", "Maximum increase in the declared rate at an anniversary"),
    rate("rule_rate_floor", "Minimum rate the dynamic bonus rule can declare"),
    rate("rule_rate_cap", "Maximum rate the dynamic bonus rule can declare"),
    FieldRule(
        "rule_rate_step",
        "rate",
        None,
        0.0,
        1.0,
        False,
        True,
        "Positive increment for rounding changes in the declared rate",
    ),
    code("dynamic_lapses", (0, 1), "1 enables best-estimate lapses responding to bonus changes"),
)

DERIVED_BONUS_RATE = rate(
    "rate_be_derived",
    "Externally calculated best-estimate reversionary bonus rate for bonus mode 1",
    maximum_open=True,
)

REGULATION_FIELDS = (
    integer("regime_id", 0, "Unique integer key of the regime; keys `par_gsv_scales`"),
    positive("death_multiple_1", "Minimum death benefit multiple of AP, entry ages below band 2"),
    integer("death_multiple_age_2", 1, "Entry age from which band 2 applies"),
    positive("death_multiple_2", "Minimum death benefit multiple of AP, band 2"),
    integer("death_multiple_age_3", 1, "Entry age from which band 3 applies"),
    positive("death_multiple_3", "Minimum death benefit multiple of AP, band 3"),
    positive("death_premium_floor", "Minimum sum assured on death as a multiple of premiums paid"),
    integer("paid_up_years", 0, "Years of premiums after which a policy acquires a paid-up value"),
    integer(
        "revival_years", 0, "Years from the first unpaid premium within which revival is allowed"
    ),
    FieldRule(
        "policyholder_share",
        "rate",
        None,
        0.0,
        1.0,
        False,
        True,
        "Policyholders' share of distributed surplus",
    ),
    rate(
        "shareholder_fraction",
        "Shareholder transfer as a fraction of the policyholder distribution",
    ),
    rate("solvency_factor_reserve", "Required solvency margin, factor on the reserve"),
    rate("solvency_factor_sum_at_risk", "Required solvency margin, factor on the sum at risk"),
    FieldRule(
        "control_level",
        "multiple",
        None,
        1.0,
        None,
        False,
        meaning="Control level of solvency, a multiple of the required margin",
    ),
    amount("reserve_floor", "Floor under the policy reserve (zero: no negative reserves)"),
    integer("gsv_prescribed_years", 1, "Policy years whose GSV premium rate the scale prescribes"),
    rate("gsv_final_rate", "GSV premium rate in the final policy years"),
    integer("gsv_final_years", 1, "Number of final policy years at the final GSV rate"),
)

FUND_MIX_FIELDS = (
    rate("weight", "Weight of the asset class in the participating fund"),
    FieldRule(
        "expected_return",
        "rate",
        None,
        -1.0,
        None,
        False,
        True,
        "Expected annual return of the asset class, gross of investment expense",
    ),
    amount("volatility", "Annual volatility of the asset class (documentation; P3 reads it)"),
    flag("is_equity", "1 equity: the equity stress and the scenario conversion use its weight"),
)

BONUS_SCALE_FIELDS = (
    rate("terminal_in_force", "Terminal bonus rate on vested bonus, in-force policies"),
    rate("terminal_paid_up", "Terminal bonus rate on vested bonus, paid-up policies"),
)

GSV_SCALE_FIELDS = (rate("premium_rate", "GSV rate of total premiums paid, prescribed years"),)

DECLARED_RATE_FIELDS = (
    rate(
        "declared_rate",
        "Reversionary bonus rate declared for the calendar year",
        maximum_open=True,
    ),
)
