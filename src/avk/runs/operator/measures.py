"""Declared measure classifications: the register that overrides an inferred kind.

The output dictionary reads the kind of most output columns from their formulas. This
register declares the kind and units of the columns where that reading is weakest or wrong:

- every seriatim column that the product does not declare as a ratio, because Studio and
  the operator total policy values only for summable seriatim columns; and
- every aggregate column that the inference would otherwise leave to its default rule.

A declaration says how a value may be combined. It never changes the value. Each entry
records the formula reading that justifies it. `PROPOSED` entries were read from the
formulas by an engineer and await review by the model's actuarial owner; an entry becomes
`REVIEWED` only with that owner's approval, recorded in the change that sets it.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from avk.runs.operator.kinds import (
    ATTRIBUTE,
    CLOSING,
    CONTRACT,
    FLOW,
    OPENING,
    PER_POLICY,
    PRESENT_VALUE,
)

PROPOSED = "proposed"
REVIEWED = "reviewed"

AGGREGATE = "aggregate"
SERIATIM = "seriatim"

CURRENCY = "currency"
ANNUAL = "currency a year"
MONTHLY = "currency a month"
PER_CONTRACT = "currency per policy"
LIVES = "lives"
INDICATOR = "indicator (0 or 1)"
CODE = "code"


@dataclass(frozen=True)
class Declared:
    """The declared kind and units of one output column, with the reading behind them."""

    kind: str
    units: str
    note: str
    sign: str | None = None  # None keeps the sign read from the formula
    status: str = PROPOSED


REGISTER: dict[tuple[str, str, str], Declared] = {}


def _declare(
    products: Iterable[str],
    table: str,
    outputs: Iterable[str],
    kind: str,
    units: str,
    note: str,
    sign: str | None = None,
) -> None:
    for product in products:
        for output in outputs:
            key = (product, table, output)
            if key in REGISTER:
                raise ValueError(f"{key} is declared twice")
            REGISTER[key] = Declared(kind, units, note, sign)


def _bases(stem: str, *bases: str) -> list[str]:
    return [f"{stem}_{basis}" for basis in bases]


TERM_FAMILY = (
    "TERM",
    "CREDIT_LIFE",
    "ACCIDENTAL_DEATH_RIDER",
    "CRITICAL_ILLNESS_RIDER",
    "DISABILITY_RIDER",
)
ACCOUNT_PRODUCTS = ("NONPAR_SAVINGS", "UNIVERSAL_LIFE")
MCEV_VALUES = ("MCEV_pvfp_BE", "MCEV_pv_premium_BE", "MCEV_bel_BE", "MCEV_fcc_BE")

# Seriatim: one row per policy at the declared step. -----------------------------------------

_declare(
    (*TERM_FAMILY, *ACCOUNT_PRODUCTS),
    SERIATIM,
    MCEV_VALUES,
    PRESENT_VALUE,
    CURRENCY,
    "nxt(pv_..., 0): the policy's value at step 0 of its later cashflows",
)
_declare(
    (*TERM_FAMILY, *ACCOUNT_PRODUCTS),
    SERIATIM,
    ["Annualised_premium"],
    OPENING,
    ANNUAL,
    "premiums@be / modal_factor at step 1: annual premium of the opening expected lives",
)
_declare(
    (*ACCOUNT_PRODUCTS, "DEFERRED_ANNUITY"),
    SERIATIM,
    ["ledger_opening_account"],
    CONTRACT,
    CURRENCY,
    "prev(account_end, opening_account): the account of one contract, not weighted by lives",
)
_declare(
    ACCOUNT_PRODUCTS,
    SERIATIM,
    _bases("cashflows_opening_reserve_pp", "reserving", "BE"),
    PER_POLICY,
    PER_CONTRACT,
    "max(nxt(pv_net_cashflows, 0) / reserve_lives, 0): a reserve per reserving life",
    "never negative",
)
_declare(
    ["DEFERRED_ANNUITY"],
    SERIATIM,
    _bases("cashflows_reserve", "reserving", "BE"),
    CLOSING,
    CURRENCY,
    "deferral_reserve + reserve: the deferral and payout reserves at the end of the month",
)
_declare(
    ["DEFERRED_ANNUITY"],
    SERIATIM,
    ["Vesting_Month"],
    ATTRIBUTE,
    "policy month",
    "policy.Deferral_Months: the policy month at whose end the account vests",
)
_declare(
    ["DEFERRED_ANNUITY"],
    SERIATIM,
    ["Annuity_Factor"],
    ATTRIBUTE,
    "factor (price of an income of 1 a month)",
    "a table lookup by vesting age and guarantee period",
)
_declare(
    ["IMMEDIATE_ANNUITY"],
    SERIATIM,
    _bases("cashflows_reserve", "reserving", "BE"),
    PRESENT_VALUE,
    CURRENCY,
    "nxt(pv_net_cashflows, 0): the value at the end of the month of what is still to be paid",
)
_declare(
    ["IMMEDIATE_ANNUITY"],
    SERIATIM,
    ["Monthly_Income"],
    CONTRACT,
    MONTHLY,
    "policy.Monthly_Income: the level income of one contract",
)

PARTICIPATING = ("PARTICIPATING",)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["policy_month"],
    ATTRIBUTE,
    "policy month",
    "policy.Duration_in_Months + t: whole months since issue",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["ssv_first_special_step"],
    ATTRIBUTE,
    "projection step",
    "the next step at which the special surrender value binds, or zero",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["reserve_floor_code", "sv_binding", "ifrs17_profitability_code"],
    ATTRIBUTE,
    CODE,
    "if_(...) returning a small integer that names the binding component or group",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["time_in_projection", "time_premium_due", "time_bonus_vests", "time_maturity"],
    ATTRIBUTE,
    INDICATOR,
    "1 * (condition): a timing indicator",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["payout_ratio"],
    ATTRIBUTE,
    "ratio",
    "payout_at_maturity / as_claim_at_maturity: a ratio of two per-policy amounts",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["reserve", "raw_gpv", "required_margin", "capital_held"],
    PER_POLICY,
    PER_CONTRACT,
    "the formula is stated per policy (`_pp`), not weighted by lives in force",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["bel", "mc_liability"],
    PER_POLICY,
    PER_CONTRACT,
    "liability_if / in_force_end: a liability per surviving policy",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["sum_at_risk"],
    PER_POLICY,
    PER_CONTRACT,
    "max(0, sar_raw_pp): a sum at risk per policy",
    "never negative",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["surrender_value"],
    PER_POLICY,
    PER_CONTRACT,
    "max(gsv_pp, ssv_pp): the cash surrender payment per active contract",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["asset_share"],
    PER_POLICY,
    PER_CONTRACT,
    "as_close: the closing asset share held per policy in force",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["cost_of_guarantee", "cost_of_smoothing"],
    PER_POLICY,
    PER_CONTRACT,
    "guarantee or payout less the maturity asset share: amounts per maturing policy",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["sum_assured", "annualised_premium"],
    CONTRACT,
    CURRENCY,
    "policy.Sum_Assured or policy.Annualised_Premium: contract data",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["vested_bonus"],
    CONTRACT,
    CURRENCY,
    "rb_open + rb_vesting: the reversionary bonus attaching to one contract",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["traditional_vif", "pvfp", "frictional_cost", "crnhr"],
    PRESENT_VALUE,
    CURRENCY,
    "nxt(..._from, 0) rescaled to the month end: the value of later amounts",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["vif_before_tvog", "mcev_before_tvog", "vnb_before_tvog"],
    PRESENT_VALUE,
    CURRENCY,
    "sums and differences of present values and held capital at the month end",
    "may be negative",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["ifrs17_fcf", "ifrs17_risk_adjustment"],
    PRESENT_VALUE,
    CURRENCY,
    "a recursive present value of later IFRS 17 cashflows or capital charges",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["ifrs17_recognition_margin"],
    PRESENT_VALUE,
    CURRENCY,
    "-(i17_fcf + risk_adjustment): the margin of the present values",
    "may be negative",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["ifrs17_csm", "ifrs17_loss_component"],
    CLOSING,
    CURRENCY,
    "a balance carried to the next month after this month's release",
)

UNIT_LINKED = ("UNIT_LINKED",)
_declare(
    UNIT_LINKED,
    SERIATIM,
    [
        "cashflows_unit_reserve_reserving",
        "cashflows_gf_reserve_held_reserving",
        "cashflows_total_reserve_reserving",
    ],
    CLOSING,
    CURRENCY,
    "unit funds and general fund reserves at the end of the month",
)
_declare(
    UNIT_LINKED,
    SERIATIM,
    ["cashflows_sum_at_risk_BE"],
    CLOSING,
    CURRENCY,
    "the expected sum at risk of the lives in force at the end of the month",
)
_declare(
    UNIT_LINKED,
    SERIATIM,
    ["MCEV_bel_MC", "MCEV_pvfp_MC"],
    PRESENT_VALUE,
    CURRENCY,
    "the unit reserve plus the non-unit BEL, or nxt(pv_net_profit, 0)",
)
_declare(
    UNIT_LINKED,
    SERIATIM,
    ["MCEV_vif_MC"],
    PRESENT_VALUE,
    CURRENCY,
    "pvfp - fcc - crnhr",
    "may be negative",
)
_declare(
    UNIT_LINKED,
    SERIATIM,
    ["Annualised_premium"],
    CONTRACT,
    ANNUAL,
    "policy.Annualised_Premium: contract data (the single premium when single premium)",
)

# Aggregate and policy-month files: columns the inference leaves to its default. ------------

_declare(
    ["ACCIDENTAL_DEATH_RIDER"],
    AGGREGATE,
    _bases("decrements_adb", "reserving", "BE"),
    FLOW,
    LIVES,
    "lives_begin * morbidity_monthly: accidental deaths in the month",
)
_declare(
    ["CRITICAL_ILLNESS_RIDER"],
    AGGREGATE,
    _bases("decrements_critical_illness", "reserving", "BE"),
    FLOW,
    LIVES,
    "(lives_begin - deaths) * incidence_rate: incidence in the month",
)
_declare(
    ["DISABILITY_RIDER"],
    AGGREGATE,
    _bases("decrements_disability", "reserving", "BE"),
    FLOW,
    LIVES,
    "(lives_begin - deaths) * incidence_rate: incidence in the month",
)
_declare(
    [code for code in TERM_FAMILY if code != "CREDIT_LIFE"],
    AGGREGATE,
    _bases("cashflows_net_cf_with_reinsurance", "reserving", "BE"),
    FLOW,
    CURRENCY,
    "net_cashflows + reins_premiums - reins_recoveries in the month",
    "may be negative",
)
_declare(
    ["CREDIT_LIFE"],
    AGGREGATE,
    ["cashflows_net_cf_with_reinsurance_reserving"],
    FLOW,
    CURRENCY,
    "net_cashflows + reins_premiums - reins_recoveries in the month",
    "may be negative",
)
_declare(
    ["CREDIT_LIFE"],
    AGGREGATE,
    ["cashflows_sv_reserving"],
    PER_POLICY,
    PER_CONTRACT,
    "half the premium times the remaining-term and cover proportions, not weighted by lives",
)
_declare(
    (*TERM_FAMILY, *ACCOUNT_PRODUCTS),
    AGGREGATE,
    ["MCEV_coc_BE"],
    FLOW,
    CURRENCY,
    "increase in capital less interest, plus tax and transfer on the interest, in the month",
    "may be negative",
)
_declare(
    ["DEFERRED_ANNUITY", "IMMEDIATE_ANNUITY"],
    AGGREGATE,
    _bases("decrements_paid_lives", "reserving", "BE"),
    FLOW,
    LIVES,
    "contracts paid the month's payment: summed over steps it counts payments",
)
_declare(
    ("DEFERRED_ANNUITY", *ACCOUNT_PRODUCTS),
    AGGREGATE,
    _bases("ledger_account_begin_in_force", "reserving", "BE"),
    OPENING,
    CURRENCY,
    "account_begin * lives_begin: the opening account of the lives in force",
)
_declare(
    ("DEFERRED_ANNUITY", *ACCOUNT_PRODUCTS),
    AGGREGATE,
    [
        *_bases("ledger_account_credit_in_force", "reserving", "BE"),
        *_bases("ledger_account_deposit_in_force", "reserving", "BE"),
    ],
    FLOW,
    CURRENCY,
    "a monthly account movement times the opening lives",
)
_declare(
    ["UNIVERSAL_LIFE"],
    AGGREGATE,
    _bases("ledger_floor_credit_in_force", "reserving", "BE"),
    FLOW,
    CURRENCY,
    "floor_credit * lives_begin: interest the floor adds in the month",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    [
        *_bases("cashflows_end_net", "reserving", "BE", "MC"),
        *_bases("cashflows_start_net", "reserving", "BE", "MC"),
    ],
    FLOW,
    CURRENCY,
    "outgo net of premiums at the start or end of the month",
    "may be negative",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["cashflows_distributable_discounted_BE"],
    FLOW,
    CURRENCY,
    "distributable profit discounted to valuation: summed over steps it is a present value",
    "may be negative",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["MCEV_crnhr_disc_MC", "MCEV_direct_disc_MC", "MCEV_frictional_disc_MC"],
    FLOW,
    CURRENCY,
    "a monthly flow times mc_v: summed over steps it is a present value at valuation",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["cashflows_res_floor_adjustment_reserving"],
    CLOSING,
    CURRENCY,
    "res_held_if - res_raw_if: the extra reserve the floors set for the lives in force",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["cashflows_sar_if_reserving", "cashflows_rsm_if_BE"],
    CLOSING,
    CURRENCY,
    "a per-policy amount times the lives in force",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["MCEV_anw_MC", "MCEV_mcev_capital_MC", "MCEV_nh_driver_MC", "MCEV_nh_requirement_MC"],
    CLOSING,
    CURRENCY,
    "held capital or a capital driver of the market-consistent lives in force",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["cashflows_vif_traditional_BE"],
    PRESENT_VALUE,
    CURRENCY,
    "nxt(vif_trad_from, 0) rescaled to the month end",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["MCEV_mcev_before_tvog_MC", "MCEV_vif_before_tvog_MC", "MCEV_vnb_before_tvog_MC"],
    PRESENT_VALUE,
    CURRENCY,
    "sums and differences of present values and held capital at the month end",
    "may be negative",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["time_in_projection", "time_premium_due", "time_bonus_vests", "time_maturity"],
    ATTRIBUTE,
    INDICATOR,
    "1 * (condition): the aggregate file holds the number of policies with it set",
)
_declare(
    UNIT_LINKED,
    AGGREGATE,
    [
        *_bases("decrements_cessations_active", "reserving", "BE", "MC"),
        *_bases("decrements_exits_active_paid", "reserving", "BE", "MC"),
        *_bases("decrements_expiries_paid_up", "reserving", "BE", "MC"),
        *_bases("decrements_maturities_settlement", "reserving", "BE", "MC"),
    ],
    FLOW,
    LIVES,
    "lives leaving a state in the month",
)
_declare(
    UNIT_LINKED,
    AGGREGATE,
    [
        *_bases("cashflows_benefits_non_unit_pfb_lump_sum", "reserving", "BE", "MC"),
        *_bases("cashflows_benefits_unit_dpf_release", "reserving", "BE"),
        *_bases("cashflows_benefits_unit_paid_up_expiry", "reserving", "BE"),
        *_bases("cashflows_charges_fmc_dpf", "reserving", "BE"),
    ],
    FLOW,
    CURRENCY,
    "a benefit or charge in the month",
)
_declare(
    UNIT_LINKED,
    AGGREGATE,
    _bases("cashflows_charges_fmc_paid_up", "reserving", "BE"),
    FLOW,
    CURRENCY,
    "the sum of the five paid-up fund management charges (its description says funds)",
)
_declare(
    UNIT_LINKED,
    AGGREGATE,
    _bases("cashflows_pfb_remaining_premium_annuity_pp", "reserving", "BE", "MC"),
    PER_POLICY,
    PER_CONTRACT,
    "an annuity-due value of the remaining premiums for one eligible life",
)
_declare(
    UNIT_LINKED,
    AGGREGATE,
    ["MCEV_bel_MC"],
    PRESENT_VALUE,
    CURRENCY,
    "unit_reserve + gf_bel: the best-estimate liability at the month end",
)
