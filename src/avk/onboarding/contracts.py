"""Policy columns and the choices needed to give an extract actuarial meaning."""

import re
from dataclasses import dataclass, field, replace
from functools import cache
from typing import Literal

from avk.products.credit_life import validation as credit
from avk.products.immediate_annuity import bindings as annuity
from avk.products.immediate_annuity.validation import REQUIRED as IMMEDIATE
from avk.products.registry import ProductRegistry
from avk.products.rider.validation import OPTIONS
from avk.products.savings.bindings import DEFERRED, DEFERRED_STATUS, ENDOWMENT
from avk.products.savings.validation import DEFERRED_REQUIRED, ENDOWMENT_REQUIRED
from avk.products.term import validation as term
from avk.products.universal_life.bindings import CODE as UNIVERSAL
from avk.products.universal_life.bindings import OPTION_CODES
from avk.products.universal_life.validation import REQUIRED as LIFE_REQUIRED
from avk.runtime.errors import ConfigError

type Kind = Literal[
    "identifier",
    "date",
    "amount",
    "quantity",
    "rate",
    "years",
    "months",
    "count",
    "code",
    "label",
    "text",
]
type Value = str | int | float


@dataclass(frozen=True)
class UnitChoice:
    """A source unit the actuary can select and an example of its meaning."""

    value: str
    label: str
    evidence: str = ""


@dataclass(frozen=True)
class PolicyField:
    """Describe one field the product uses and the decisions needed to import it.

    An identifier that `repeats` may name one policy on several rows. With `ask`, a person must
    say that an optional column is absent. A `nullable` cell may stay empty. `lookup` names the
    basis table that must hold each value."""

    name: str
    kind: Kind
    required: bool
    meaning: str
    aliases: tuple[str, ...] = ()
    units: tuple[UnitChoice, ...] = ()
    values: dict[Value, str] = field(default_factory=dict)
    synonyms: dict[str, Value] = field(default_factory=dict)
    whole: bool = False
    note: str = ""
    repeats: bool = False
    ask: bool = False
    nullable: bool = False
    lookup: str = ""


@dataclass(frozen=True)
class PolicyContract:
    """List the columns of one input table in valuation order. A companion table holds rows
    that belong to policies of another table."""

    product: str
    policy_table: str
    fields: tuple[PolicyField, ...]
    premium_fields: tuple[str, ...]
    companions: tuple[str, ...]
    companion: bool = False


def normalise(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


SCALES = tuple(
    UnitChoice(key, label, example)
    for key, label, example in (
        ("1", "Dollars ($)", "One unit means $1."),
        ("thousand", "Thousands", "One unit means $1,000."),
        ("lakh", "Lakhs", "One unit means $100,000."),
        ("million", "Millions", "One unit means $1,000,000."),
        ("crore", "Crores", "One unit means $10,000,000."),
    )
)
YEARS = UnitChoice("years", "Years", "10 years is 120 months.")
MONTHS = UnitChoice("months", "Months", "120 months is 10 years.")
AGE = (
    UnitChoice("completed", "Age last birthday", "Use completed years at the policy start."),
    UnitChoice("next_birthday", "Age next birthday", "Subtract one year."),
    UnitChoice(
        "nearest_birthday",
        "Age nearest birthday",
        "Keep the age unchanged and flag it for the reviewer.",
    ),
)
RATES = (
    UnitChoice("fraction", "Fraction", "0.06 means 6%."),
    UnitChoice("percent", "Percent", "6 means 6%."),
)
ANNUAL = (
    UnitChoice(
        "annual",
        "Full year",
        "A factor of 0.0875 makes 1,200 a year payable as 105 per monthly instalment.",
    ),
    UnitChoice(
        "instalment",
        "One instalment",
        "Divide by the modal factor on the basis. "
        "A monthly payment of 105 divided by 0.0875 gives 1,200 a year.",
    ),
)
SINGLE = (UnitChoice("single", "Single premium", "Paid once at inception."),)


def _field(
    name: str,
    kind: Kind,
    meaning: str,
    aliases: str = "",
    units: tuple[UnitChoice, ...] = (),
    values: dict[Value, str] | None = None,
    synonyms: dict[str, Value] | None = None,
    note: str = "",
) -> PolicyField:
    return PolicyField(
        name,
        kind,
        True,
        meaning,
        tuple(map(normalise, aliases.split())),
        units,
        values or {},
        synonyms or {},
        kind in ("years", "months", "code", "count"),
        note,
    )


def _premium(name: str, subject: str, aliases: str) -> PolicyField:
    return _field(
        name,
        "amount",
        f"The annual premium for {subject} before the modal factor "
        "is multiplied by the factor for the frequency to give one instalment.",
        aliases,
        ANNUAL,
        note="Divide an instalment by the basis modal factor to recover the annual premium.",
    )


_ID = _field(
    "Policy Number",
    "identifier",
    "The unique policy reference, including leading zeroes.",
    "polno policyno polnum polnumber policyid polid contractno contractnumber",
)
_DATE = _field(
    "Policy Start Date",
    "date",
    "The date cover or the annuity contract began.",
    "doc commencementdate dateofcommencement startdate issuedate inceptiondate",
)
_GENDER = _field(
    "Gender",
    "label",
    "The sex used for the rate tables.",
    "sex gendercode",
    values={s: ("Male" if s in ("M", "Male") else "Female") for s in term.GENDERS},
    synonyms={"M": "Male", "F": "Female"},
)
_SMOKE = _field(
    "Smoking Status",
    "label",
    "The smoking class used to select mortality rates.",
    "smk smoker smoking smokerstatus",
    values={s: ("Smoker" if s in ("S", "Smoker") else "Non-smoker") for s in term.SMOKING},
    synonyms={"Y": "Smoker", "N": "Non-Smoker", "Yes": "Smoker", "No": "Non-Smoker"},
)
_STATUS = _field(
    "Policy Status",
    "code",
    "Each retained policy is projected as in force and premium paying where premiums are due.",
    "stat status polstatus policystat",
    values={1: "In force"},
    synonyms={"IF": 1, "In force": 1, "Active": 1},
    note="Exclude lapsed, paid-up and claim records outside the product scope.",
)
_FIELDS = {
    f.name: f
    for f in (
        _ID,
        replace(_ID, name="Policy ID", aliases=(*_ID.aliases, "policynumber")),
        _DATE,
        replace(_DATE, name="Policy start date"),
        _GENDER,
        _SMOKE,
        replace(_SMOKE, name="Smoker", aliases=(*_SMOKE.aliases, "smokingstatus")),
        _field(
            "Policy Term (Years)",
            "years",
            "The original cover term in whole policy years.",
            "term policyterm termmths termmonths termyears pt policytermmonths",
            (YEARS, MONTHS),
        ),
        _field(
            "Premium Payment Term",
            "years",
            "The period for paying premiums in whole policy years.",
            "ppt payterm paymentterm premiumpayingterm premiumPaymentTermYears pptmths",
            (YEARS, MONTHS),
        ),
        _field(
            "Age at Policy Start",
            "years",
            "The age in completed years at the policy start.",
            "age entryage ageatentry agelbd ageanb issueage",
            AGE,
        ),
        _field(
            "Sum Assured",
            "amount",
            "The benefit amount insured under the cover.",
            "sa sumins suminsured cover faceamount",
        ),
        _premium("Premium Amount", "the policy", "prem premium premamt annualpremium modalpremium"),
        _premium("Rider Premium", "the rider", "riderprem prem premium"),
        _premium(
            "Base Premium",
            "the base policy used for rider benefits",
            "baseprem basicpremium prem premium",
        ),
        _premium("Planned Premium", "the planned payment schedule", "plannedprem prem premium"),
        _field(
            "Premium Frequency",
            "code",
            "The number of premium instalments a year.",
            "premmode mode frequency premfreq premiummode",
            values={n: f"{n} per year" for n in term.FREQUENCIES},
            synonyms={
                "M": 12,
                "Monthly": 12,
                "Q": 4,
                "Quarterly": 4,
                "H": 2,
                "Half yearly": 2,
                "A": 1,
                "Y": 1,
                "Annual": 1,
                "Yearly": 1,
            },
        ),
        _field(
            "Distribution Channel",
            "code",
            "The channel key in the basis lapse or surrender and commission tables.",
            "chnl channel distchannel channelcode",
        ),
        _field(
            "Premium",
            "amount",
            "The single premium paid when the loan cover starts.",
            "prem singlepremium premiumamount",
            SINGLE,
        ),
        _field("Loan Amount", "amount", "The original loan principal.", "principal loan"),
        _field("EMI amount", "amount", "The monthly loan repayment.", "emi repayment"),
        _field(
            "Interest Rate",
            "rate",
            "The annual loan rate divided by twelve for monthly interest.",
            "rate loanrate roi",
            RATES,
        ),
        _field(
            "Mode",
            "code",
            "Credit life accepts only a single premium.",
            "premmode",
            values={1: "Single premium"},
            synonyms={"Single": 1},
        ),
        _field(
            "Moratorium Period (months)",
            "months",
            "The loan repayment holiday in whole months.",
            "moratorium holiday",
            (MONTHS, YEARS),
        ),
        _field(
            "Interest Accrue",
            "code",
            "This determines whether the loan accrues interest.",
            "accrueinterest",
            values={0: "No interest", 1: "Accrue interest"},
        ),
        _field(
            "Reducing SA",
            "code",
            "This determines whether cover tracks the loan balance.",
            "reducingcover",
            values={0: "Level", 1: "Reducing"},
        ),
        _field(
            "Mortality Table Loading Flag",
            "code",
            "This selects flat or loaded mortality.",
            "mortalityflag",
            values={0: "Flat rate", 1: "Loaded table"},
        ),
        _field(
            "Maturity Sum Assured",
            "amount",
            "The guaranteed amount payable at maturity.",
            "maturitySA maturitybenefit",
        ),
        _field(
            "Death Sum Assured",
            "amount",
            "The death benefit before the premium floor.",
            "deathsa deathbenefit",
        ),
        _field(
            "Premiums Paid to Date",
            "amount",
            "The total amount of premiums already paid.",
            "premiumspaid totalpremiums",
        ),
        _field(
            "Deferral Period (Years)",
            "years",
            "Whole years from inception to vesting.",
            "deferral deferralperiod",
            (YEARS, MONTHS),
        ),
        _field(
            "Guaranteed Crediting Rate",
            "rate",
            "The guaranteed annual rate during deferral.",
            "creditingrate guaranteedrate",
            RATES,
        ),
        _field(
            "Account Value", "amount", "The policy account balance at valuation.", "av fundvalue"
        ),
        _field(
            "Monthly Income", "amount", "The income per monthly annuity payment.", "monthlyannuity"
        ),
        _field(
            "Guarantee Period (Months)",
            "months",
            "The guaranteed payment period in whole months.",
            "guaranteeperiod guaranteemonths",
            (MONTHS, YEARS),
        ),
        _field(
            "Payment Timing",
            "label",
            "Payments fall at the start or end of each month.",
            "timing",
            values={
                k: "Start of month" if v else "End of month"
                for k, v in annuity.TIMING_CODES.items()
            },
        ),
        _field(
            "Annuitant Status",
            "label",
            "This determines whether life payments continue.",
            "lifestatus",
            values={
                k: "Living" if v else "Guarantee only" for k, v in annuity.STATUS_CODES.items()
            },
        ),
        _field(
            "Face Amount", "amount", "The face amount used for the death benefit.", "sa sumassured"
        ),
        _field(
            "Death Benefit Option",
            "label",
            "This determines how the account enters the benefit.",
            "dbo benefitoption",
            values={
                k: "Face plus account" if v else "Level cover" for k, v in OPTION_CODES.items()
            },
        ),
        _field(
            "Premium Pattern",
            "code",
            "The basis key for the proportion of planned premium paid.",
            "pattern",
        ),
        _field(
            "Minimum Credited Rate",
            "rate",
            "The annual floor on the credited rate.",
            "minrate floor",
            RATES,
        ),
        _field(
            "Grace Months Elapsed",
            "months",
            "The time already spent in grace in whole months.",
            "gracemonths",
            (MONTHS, YEARS),
        ),
        replace(_STATUS, required=False),
        replace(
            _field(
                "Currency",
                "label",
                "The book holds one three-letter currency code.",
                "ccy curr currencycode",
            ),
            required=False,
        ),
    )
}
_RIDER = tuple(c for c in term.REQUIRED if c != "Premium Amount") + (
    "Rider Premium",
    "Base Premium",
    "Rider Option",
)
_REQUIRED = {
    "TERM": term.REQUIRED,
    **dict.fromkeys(OPTIONS.values(), _RIDER),
    "CREDIT_LIFE": credit.REQUIRED,
    ENDOWMENT: ENDOWMENT_REQUIRED,
    DEFERRED: DEFERRED_REQUIRED,
    annuity.CODE: IMMEDIATE,
    UNIVERSAL: LIFE_REQUIRED,
}
_RIDER_LABELS = {1: "Accidental Death", 2: "Critical Illness", 3: "Disability Rider"}


def supported_products() -> tuple[str, ...]:
    return tuple(_REQUIRED)


@cache
def _registry() -> ProductRegistry:
    return ProductRegistry.default()


def policy_contract(code: str) -> PolicyContract:
    """Use the validator's order and the factory's table for each supported book."""
    if code in ("UNIT_LINKED", "PARTICIPATING"):
        guide = code.lower().replace("_", "-")
        raise ConfigError(
            f"The wizard does not import {code} because the book also needs "
            f"companion tables and policy history. See docs/products/{guide}.md. "
            "The command line imports its tables together as one book. "
            "See docs/inputs/importing-policies.md."
        )
    if code not in _REQUIRED:
        raise ConfigError(f"Unknown import product {code}. Choose a supported product.")
    factory = _registry().for_code(code)
    fields = _FIELDS.copy()
    products: dict[Value, str] = {code: code}
    if code in OPTIONS.values():
        option = next(n for n, c in OPTIONS.items() if c == code)
        products[_RIDER_LABELS[option]] = code
        fields["Rider Option"] = _field(
            "Rider Option",
            "code",
            "The option selects the rider.",
            "ridercode",
            values={option: _RIDER_LABELS[option]},
        )
    if code == DEFERRED:
        fields["Policy Status"] = _field(
            "Policy Status",
            "label",
            "The annuity is deferred, in payment or paying only its remaining guarantee.",
            "stat status polstatus",
            values={k: k for k in DEFERRED_STATUS},
        )
    elif code == annuity.CODE:
        fields["Policy Status"] = replace(
            _STATUS,
            required=False,
            meaning="Each retained contract must be an annuity in payment, including any "
            "remaining guaranteed payments.",
            note="",
        )
    fields["Product Code"] = replace(
        _field(
            "Product Code",
            "label",
            "The product must agree with the chosen factory.",
            "product prodcode",
            values=products,
        ),
        required=False,
    )
    names = tuple(dict.fromkeys((*_REQUIRED[code], "Policy Status", "Currency", "Product Code")))
    ordered = tuple(fields[k] for k in names)
    premiums = tuple(f.name for f in ordered if f.units in (ANNUAL, SINGLE))
    return PolicyContract(code, factory.policy_table, ordered, premiums, factory.companion_tables)
