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

from avk.outputs.labels import MONEY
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

CURRENCY = MONEY
ANNUAL = f"{MONEY} a year"
MONTHLY = f"{MONEY} a month"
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
MCEV_VALUES = ("MCEV_PVFP_BE", "MCEV_PV_PREMIUM_BE", "MCEV_BEL_BE", "MCEV_FCC_BE")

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
    ["ANNUALISED_PREMIUM"],
    OPENING,
    ANNUAL,
    "premiums@be / modal_factor at step 1: annual premium of the opening expected lives",
)
_declare(
    (*ACCOUNT_PRODUCTS, "DEFERRED_ANNUITY"),
    SERIATIM,
    ["LEDGER_OPENING_ACCOUNT"],
    CONTRACT,
    CURRENCY,
    "prev(account_end, opening_account): the account of one contract, not weighted by lives",
)
_declare(
    ACCOUNT_PRODUCTS,
    SERIATIM,
    _bases("CASHFLOWS_OPENING_RESERVE_PP", "RESERVING", "BE"),
    PER_POLICY,
    CURRENCY,
    "max(nxt(pv_net_cashflows, 0) / reserve_lives, 0): a reserve per reserving life",
    "never negative",
)
_declare(
    ["DEFERRED_ANNUITY"],
    SERIATIM,
    _bases("CASHFLOWS_RESERVE", "RESERVING", "BE"),
    CLOSING,
    CURRENCY,
    "deferral_reserve + reserve: the deferral and payout reserves at the end of the month",
)
_declare(
    ["DEFERRED_ANNUITY"],
    SERIATIM,
    ["VESTING_MONTH"],
    ATTRIBUTE,
    "policy month",
    "policy.Deferral_Months: the policy month at whose end the account vests",
)
_declare(
    ["DEFERRED_ANNUITY"],
    SERIATIM,
    ["ANNUITY_FACTOR"],
    ATTRIBUTE,
    "factor (price of an income of 1 a month)",
    "a table lookup by vesting age and guarantee period",
)
_declare(
    ["IMMEDIATE_ANNUITY"],
    SERIATIM,
    _bases("CASHFLOWS_RESERVE", "RESERVING", "BE"),
    PRESENT_VALUE,
    CURRENCY,
    "nxt(pv_net_cashflows, 0): the value at the end of the month of what is still to be paid",
)
_declare(
    ["IMMEDIATE_ANNUITY"],
    SERIATIM,
    ["MONTHLY_INCOME"],
    CONTRACT,
    MONTHLY,
    "policy.Monthly_Income: the level income of one contract",
)

PARTICIPATING = ("PARTICIPATING",)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["POLICY_MONTH"],
    ATTRIBUTE,
    "policy month",
    "policy.Duration_in_Months + t: whole months since issue",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["SSV_FIRST_SPECIAL_STEP"],
    ATTRIBUTE,
    "projection step",
    "the next step at which the special surrender value binds, or zero",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["RESERVE_FLOOR_CODE", "SV_BINDING", "IFRS17_PROFITABILITY_CODE"],
    ATTRIBUTE,
    CODE,
    "if_(...) returning a small integer that names the binding component or group",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["TIME_IN_PROJECTION", "TIME_PREMIUM_DUE", "TIME_BONUS_VESTS", "TIME_MATURITY"],
    ATTRIBUTE,
    INDICATOR,
    "1 * (condition): a timing indicator",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["PAYOUT_RATIO"],
    ATTRIBUTE,
    "ratio",
    "payout_at_maturity / as_claim_at_maturity: a ratio of two per-policy amounts",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["RESERVE", "RAW_GPV", "REQUIRED_MARGIN", "CAPITAL_HELD"],
    PER_POLICY,
    CURRENCY,
    "the formula is stated per policy (`_pp`), not weighted by lives in force",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["BEL", "MC_LIABILITY"],
    PER_POLICY,
    CURRENCY,
    "liability_if / in_force_end: a liability per surviving policy",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["SUM_AT_RISK"],
    PER_POLICY,
    CURRENCY,
    "max(0, sar_raw_pp): a sum at risk per policy",
    "never negative",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["SURRENDER_VALUE"],
    PER_POLICY,
    CURRENCY,
    "max(gsv_pp, ssv_pp): the cash surrender payment per active contract",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["ASSET_SHARE"],
    PER_POLICY,
    CURRENCY,
    "as_close: the closing asset share held per policy in force",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["COST_OF_GUARANTEE", "COST_OF_SMOOTHING"],
    PER_POLICY,
    CURRENCY,
    "guarantee or payout less the maturity asset share: amounts per maturing policy",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["SUM_ASSURED", "ANNUALISED_PREMIUM"],
    CONTRACT,
    CURRENCY,
    "policy.Sum_Assured or policy.Annualised_Premium: contract data",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["VESTED_BONUS"],
    CONTRACT,
    CURRENCY,
    "rb_open + rb_vesting: the reversionary bonus attaching to one contract",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["TRADITIONAL_VIF", "PVFP", "FRICTIONAL_COST", "CRNHR"],
    PRESENT_VALUE,
    CURRENCY,
    "nxt(..._from, 0) rescaled to the month end: the value of later amounts",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["VIF_BEFORE_TVOG", "MCEV_BEFORE_TVOG", "VNB_BEFORE_TVOG"],
    PRESENT_VALUE,
    CURRENCY,
    "sums and differences of present values and held capital at the month end",
    "may be negative",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["IFRS17_FCF", "IFRS17_RISK_ADJUSTMENT"],
    PRESENT_VALUE,
    CURRENCY,
    "a recursive present value of later IFRS 17 cashflows or capital charges",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["IFRS17_RECOGNITION_MARGIN"],
    PRESENT_VALUE,
    CURRENCY,
    "-(i17_fcf + risk_adjustment): the margin of the present values",
    "may be negative",
)
_declare(
    PARTICIPATING,
    SERIATIM,
    ["IFRS17_CSM", "IFRS17_LOSS_COMPONENT"],
    CLOSING,
    CURRENCY,
    "a balance carried to the next month after this month's release",
)

UNIT_LINKED = ("UNIT_LINKED",)
_declare(
    UNIT_LINKED,
    SERIATIM,
    [
        "CASHFLOWS_UNIT_RESERVE_RESERVING",
        "CASHFLOWS_GF_RESERVE_HELD_RESERVING",
        "CASHFLOWS_TOTAL_RESERVE_RESERVING",
    ],
    CLOSING,
    CURRENCY,
    "unit funds and general fund reserves at the end of the month",
)
_declare(
    UNIT_LINKED,
    SERIATIM,
    ["CASHFLOWS_SUM_AT_RISK_BE"],
    CLOSING,
    CURRENCY,
    "the expected sum at risk of the lives in force at the end of the month",
)
_declare(
    UNIT_LINKED,
    SERIATIM,
    ["MCEV_BEL_MC", "MCEV_PVFP_MC"],
    PRESENT_VALUE,
    CURRENCY,
    "the unit reserve plus the non-unit BEL, or nxt(pv_net_profit, 0)",
)
_declare(
    UNIT_LINKED,
    SERIATIM,
    ["MCEV_VIF_MC"],
    PRESENT_VALUE,
    CURRENCY,
    "pvfp - fcc - crnhr",
    "may be negative",
)
_declare(
    UNIT_LINKED,
    SERIATIM,
    ["ANNUALISED_PREMIUM"],
    CONTRACT,
    ANNUAL,
    "policy.Annualised_Premium: contract data (the single premium when single premium)",
)

# Aggregate and policy-month files: columns the inference leaves to its default. ------------

_declare(
    ["ACCIDENTAL_DEATH_RIDER"],
    AGGREGATE,
    _bases("DECREMENTS_ADB", "RESERVING", "BE"),
    FLOW,
    LIVES,
    "lives_begin * morbidity_monthly: accidental deaths in the month",
)
_declare(
    ["CRITICAL_ILLNESS_RIDER"],
    AGGREGATE,
    _bases("DECREMENTS_CRITICAL_ILLNESS", "RESERVING", "BE"),
    FLOW,
    LIVES,
    "(lives_begin - deaths) * incidence_rate: incidence in the month",
)
_declare(
    ["DISABILITY_RIDER"],
    AGGREGATE,
    _bases("DECREMENTS_DISABILITY", "RESERVING", "BE"),
    FLOW,
    LIVES,
    "(lives_begin - deaths) * incidence_rate: incidence in the month",
)
_declare(
    [code for code in TERM_FAMILY if code != "CREDIT_LIFE"],
    AGGREGATE,
    _bases("CASHFLOWS_NET_CF_WITH_REINSURANCE", "RESERVING", "BE"),
    FLOW,
    CURRENCY,
    "net_cashflows + reins_premiums - reins_recoveries in the month",
    "may be negative",
)
_declare(
    ["CREDIT_LIFE"],
    AGGREGATE,
    ["CASHFLOWS_NET_CF_WITH_REINSURANCE_RESERVING"],
    FLOW,
    CURRENCY,
    "net_cashflows + reins_premiums - reins_recoveries in the month",
    "may be negative",
)
_declare(
    ["CREDIT_LIFE"],
    AGGREGATE,
    ["CASHFLOWS_SV_RESERVING"],
    PER_POLICY,
    CURRENCY,
    "half the premium times the remaining-term and cover proportions, not weighted by lives",
)
_declare(
    (*TERM_FAMILY, *ACCOUNT_PRODUCTS),
    AGGREGATE,
    ["MCEV_COC_BE"],
    FLOW,
    CURRENCY,
    "increase in capital less interest, plus tax and transfer on the interest, in the month",
    "may be negative",
)
_declare(
    ["DEFERRED_ANNUITY", "IMMEDIATE_ANNUITY"],
    AGGREGATE,
    _bases("DECREMENTS_PAID_LIVES", "RESERVING", "BE"),
    FLOW,
    LIVES,
    "contracts paid the month's payment: summed over steps it counts payments",
)
_declare(
    ("DEFERRED_ANNUITY", *ACCOUNT_PRODUCTS),
    AGGREGATE,
    _bases("LEDGER_ACCOUNT_BEGIN_IN_FORCE", "RESERVING", "BE"),
    OPENING,
    CURRENCY,
    "account_begin * lives_begin: the opening account of the lives in force",
)
_declare(
    ("DEFERRED_ANNUITY", *ACCOUNT_PRODUCTS),
    AGGREGATE,
    [
        *_bases("LEDGER_ACCOUNT_CREDIT_IN_FORCE", "RESERVING", "BE"),
        *_bases("LEDGER_ACCOUNT_DEPOSIT_IN_FORCE", "RESERVING", "BE"),
    ],
    FLOW,
    CURRENCY,
    "a monthly account movement times the opening lives",
)
_declare(
    ["UNIVERSAL_LIFE"],
    AGGREGATE,
    _bases("LEDGER_FLOOR_CREDIT_IN_FORCE", "RESERVING", "BE"),
    FLOW,
    CURRENCY,
    "floor_credit * lives_begin: interest the floor adds in the month",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    [
        *_bases("CASHFLOWS_END_NET", "RESERVING", "BE", "MC"),
        *_bases("CASHFLOWS_START_NET", "RESERVING", "BE", "MC"),
    ],
    FLOW,
    CURRENCY,
    "outgo net of premiums at the start or end of the month",
    "may be negative",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["CASHFLOWS_DISTRIBUTABLE_DISCOUNTED_BE"],
    FLOW,
    CURRENCY,
    "distributable profit discounted to valuation: summed over steps it is a present value",
    "may be negative",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["MCEV_CRNHR_DISC_MC", "MCEV_DIRECT_DISC_MC", "MCEV_FRICTIONAL_DISC_MC"],
    FLOW,
    CURRENCY,
    "a monthly flow times mc_v: summed over steps it is a present value at valuation",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["CASHFLOWS_RES_FLOOR_ADJUSTMENT_RESERVING"],
    CLOSING,
    CURRENCY,
    "res_held_if - res_raw_if: the extra reserve the floors set for the lives in force",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["CASHFLOWS_SAR_IF_RESERVING", "CASHFLOWS_RSM_IF_BE"],
    CLOSING,
    CURRENCY,
    "a per-policy amount times the lives in force",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["MCEV_ANW_MC", "MCEV_MCEV_CAPITAL_MC", "MCEV_NH_DRIVER_MC", "MCEV_NH_REQUIREMENT_MC"],
    CLOSING,
    CURRENCY,
    "held capital or a capital driver of the market-consistent lives in force",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["CASHFLOWS_VIF_TRADITIONAL_BE"],
    PRESENT_VALUE,
    CURRENCY,
    "nxt(vif_trad_from, 0) rescaled to the month end",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["MCEV_MCEV_BEFORE_TVOG_MC", "MCEV_VIF_BEFORE_TVOG_MC", "MCEV_VNB_BEFORE_TVOG_MC"],
    PRESENT_VALUE,
    CURRENCY,
    "sums and differences of present values and held capital at the month end",
    "may be negative",
)
_declare(
    PARTICIPATING,
    AGGREGATE,
    ["TIME_IN_PROJECTION", "TIME_PREMIUM_DUE", "TIME_BONUS_VESTS", "TIME_MATURITY"],
    ATTRIBUTE,
    INDICATOR,
    "1 * (condition): the aggregate file holds the number of policies with it set",
)
_declare(
    UNIT_LINKED,
    AGGREGATE,
    [
        *_bases("DECREMENTS_CESSATIONS_ACTIVE", "RESERVING", "BE", "MC"),
        *_bases("DECREMENTS_EXITS_ACTIVE_PAID", "RESERVING", "BE", "MC"),
        *_bases("DECREMENTS_EXPIRIES_PAID_UP", "RESERVING", "BE", "MC"),
        *_bases("DECREMENTS_MATURITIES_SETTLEMENT", "RESERVING", "BE", "MC"),
    ],
    FLOW,
    LIVES,
    "lives leaving a state in the month",
)
_declare(
    UNIT_LINKED,
    AGGREGATE,
    [
        *_bases("CASHFLOWS_BENEFITS_NON_UNIT_PFB_LUMP_SUM", "RESERVING", "BE", "MC"),
        *_bases("CASHFLOWS_BENEFITS_UNIT_DPF_RELEASE", "RESERVING", "BE"),
        *_bases("CASHFLOWS_BENEFITS_UNIT_PAID_UP_EXPIRY", "RESERVING", "BE"),
        *_bases("CASHFLOWS_CHARGES_FMC_DPF", "RESERVING", "BE"),
    ],
    FLOW,
    CURRENCY,
    "a benefit or charge in the month",
)
_declare(
    UNIT_LINKED,
    AGGREGATE,
    _bases("CASHFLOWS_CHARGES_FMC_PAID_UP", "RESERVING", "BE"),
    FLOW,
    CURRENCY,
    "the sum of the five paid-up fund management charges (its description says funds)",
)
_declare(
    UNIT_LINKED,
    AGGREGATE,
    _bases("CASHFLOWS_PFB_REMAINING_PREMIUM_ANNUITY_PP", "RESERVING", "BE", "MC"),
    PER_POLICY,
    CURRENCY,
    "an annuity-due value of the remaining premiums for one eligible life",
)
_declare(
    UNIT_LINKED,
    AGGREGATE,
    ["MCEV_BEL_MC"],
    PRESENT_VALUE,
    CURRENCY,
    "unit_reserve + gf_bel: the best-estimate liability at the month end",
)
