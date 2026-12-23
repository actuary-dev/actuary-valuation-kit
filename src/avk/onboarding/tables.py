"""Field contracts for the books that need more than one table."""

from dataclasses import replace
from typing import Any

from avk.onboarding.contracts import (
    _DATE,
    _FIELDS,
    _GENDER,
    _ID,
    _SMOKE,
    AGE,
    MONTHS,
    RATES,
    YEARS,
    Kind,
    PolicyContract,
    PolicyField,
    UnitChoice,
    Value,
    _field,
    _registry,
    policy_contract,
)
from avk.products.participating import bindings as par
from avk.products.unit_linked import bindings as linked
from avk.products.unit_linked.validation import POLICY_COLUMNS
from avk.runtime.errors import ConfigError

_YEARLY = (UnitChoice("annual", "Full year", "All instalments of one policy year added up."),)
_LINK = replace(
    _ID,
    meaning="The policy this row belongs to, written as in the policy table.",
    repeats=True,
)


def _text(name: str, meaning: str, aliases: str = "", lookup: str = "") -> PolicyField:
    return replace(_field(name, "text", meaning, aliases), lookup=lookup)


def _many(kind: Kind, meanings: dict[str, str], **options: Any) -> tuple[PolicyField, ...]:
    return tuple(_field(name, kind, meaning, **options) for name, meaning in meanings.items())


def _optional(field: PolicyField, without: str) -> PolicyField:
    """A column the product can do without. The person must say that it is absent."""
    return replace(field, required=False, ask=True, note=without)


_VALUATION = _field(
    "Valuation Date",
    "date",
    "The date the amounts and the status were taken. It must be the run's valuation date.",
    "valdate asat asatdate extractdate",
)
_GROUPS = (
    _text("Portfolio", "The IFRS 17 portfolio."),
    _field("Issue Cohort", "count", "The year of issue used to group contracts for IFRS 17."),
    _field(
        "Profitability Group",
        "code",
        "The IFRS 17 profitability class at recognition.",
        values={
            0: "Onerous at recognition",
            1: "No significant possibility of becoming onerous",
            2: "Other",
        },
    ),
    _field(
        "Transition Approach",
        "code",
        "The IFRS 17 transition approach.",
        values={0: "Full retrospective", 1: "Modified retrospective", 2: "Fair value"},
    ),
)


def _product(code: str) -> PolicyField:
    return _field(
        "Product Code",
        "label",
        "The product must agree with the chosen factory.",
        "product prodcode",
        values={code: code},
    )


def _policy(
    code: str, variants: str, status: dict[Value, str], models: tuple[str, ...]
) -> list[PolicyField]:
    """The columns both policy tables hold, in the order of the validators' lists."""
    return [
        _ID,
        _product(code),
        _text(
            "Product Variant",
            "The plan, written exactly as in the variant table of the basis.",
            "variant plan plancode plantype",
            variants,
        ),
        _VALUATION,
        _DATE,
        _field(
            "Policy Term (Years)",
            "years",
            "The cover term from the policy start.",
            "term polterm policyterm benefitterm",
            (YEARS, MONTHS),
        ),
        _field(
            "Premium Payment Term (Years)",
            "years",
            "The years in which premiums are due.",
            "ppt payterm premiumterm premiumpaymentterm",
            (YEARS, MONTHS),
        ),
        _FIELDS["Premium Frequency"],
        _field(
            "Annualised Premium",
            "amount",
            "The premium of one policy year.",
            "ap annualpremium annualizedpremium",
            _YEARLY,
            note="The importer does not convert instalments of this product. If the extract holds "
            "instalments, turn them into yearly premiums first.",
        ),
        _field("Sum Assured", "amount", "The basic sum assured.", "sa basicsumassured"),
        replace(_FIELDS["Distribution Channel"], lookup="the lapse and commission tables"),
        replace(_FIELDS["Currency"], required=True),
        _field("Date of Birth", "date", "The birth date of the life insured.", "dob birthdate"),
        _field(
            "Age at Policy Start",
            "years",
            "Completed years from the date of birth to the policy start.",
            "entryage ageatentry issueage",
            AGE,
        ),
        _GENDER,
        _SMOKE,
        _field("Underwriting Class", "count", "The underwriting class. AVK does not read it yet."),
        _field("EMR", "rate", "The multiple of standard mortality. 1 is standard."),
        _field("Flat Extra", "rate", "Extra mortality a year for each 1,000 of the sum at risk."),
        _field(
            "Flat Extra Term (Years)",
            "years",
            "The years for which the flat extra applies.",
            units=(YEARS, MONTHS),
        ),
        _field(
            "Policy Status",
            "code",
            "The status at the valuation date.",
            "stat status polstatus",
            values=status,
        ),
        _field("Status Date", "date", "The date on which the current status began."),
        _field(
            "Paid Up Sum Assured", "amount", "The reduced sum assured of a paid-up policy, or 0."
        ),
        _field("Premiums Paid To Date", "amount", "All premiums paid since the start."),
        _field("Instalments Paid", "count", "The number of premium instalments paid."),
        *_GROUPS,
        _field(
            "Measurement Model",
            "label",
            "The IFRS 17 measurement model.",
            values={model: model for model in models},
        ),
        _text("Legal Entity", "The company that carries the contract.", "entity company"),
    ]


_UNIT_LINKED_HISTORY = {
    "Premium Allocation Charges To Date": "Allocation charges taken since the start.",
    "Policy Administration Charges To Date": "Administration charges taken since the start.",
    "Mortality Charges To Date": "Mortality charges taken since the start.",
    "Guarantee Charges To Date": "Guarantee charges taken since the start.",
    "Loyalty Additions To Date": "Loyalty additions credited since the start.",
    "Partial Withdrawals To Date": "Partial withdrawals paid since the start.",
    "Withdrawals Current Policy Year": "Partial withdrawals since the last anniversary.",
    "Withdrawals Previous Policy Year": "Partial withdrawals in the policy year before.",
    "Fund Value Sum Current Policy Year": "The month-end fund values since the last anniversary, "
    "added up.",
    "Discontinuance Charge Paid": "The discontinuance charge already taken.",
}
_NO_TOP_UP = "Without this column every policy is valued with none. A variant that allows "
_NO_TOP_UP += "top-ups needs it."


def _unit_linked_policies() -> tuple[PolicyField, ...]:
    fields = {
        f.name: f
        for f in (
            *_policy(
                linked.CODE,
                linked.VARIANTS_TABLE,
                {
                    linked.STATUS_ACTIVE: "Paying premiums, or fully paid",
                    linked.STATUS_DPF: "Discontinued, held in the discontinued policy fund",
                    linked.STATUS_RPU: "Reduced paid-up",
                },
                ("VFA", "GMM"),
            ),
            _field(
                "Date Of Last Premium Paid",
                "date",
                "The date of the last premium. AVK does not read it yet.",
            ),
            *_many("amount", _UNIT_LINKED_HISTORY),
        )
    }
    fields["Premium Frequency"] = replace(
        fields["Premium Frequency"],
        meaning="The number of premium instalments a year, or 0 for a single premium.",
        values={
            0: "Single premium",
            1: "Once a year",
            2: "Twice a year",
            4: "Four times a year",
            12: "Every month",
        },
        synonyms={**fields["Premium Frequency"].synonyms, "single": 0, "sp": 0},
    )
    fields["Annualised Premium"] = replace(
        fields["Annualised Premium"],
        meaning="The premium of one policy year, or the whole single premium.",
    )
    fields["Gender"] = replace(fields["Gender"], values={"M": "Male", "F": "Female", "T": "Third"})
    top_ups: dict[str, tuple[Kind, str]] = {
        "Single Top-Up Premium": ("amount", "A single top-up still to be paid, or 0."),
        "Single Top-Up Policy Month": ("count", "The policy month of that top-up, or 0."),
        "Regular Top-Up Premium": ("amount", "The top-up paid with each remaining premium, or 0."),
        "Top-Up Premiums Paid To Date": ("amount", "Top-ups included in the premiums paid."),
        "Last Top-Up Policy Month": ("count", "The policy month of the last top-up, or 0."),
    }
    return (
        *(fields[name] for name in POLICY_COLUMNS),
        *(
            _optional(_field(name, kind, meaning), _NO_TOP_UP)
            for name, (kind, meaning) in top_ups.items()
        ),
        replace(
            _optional(
                _field(linked.STRATEGY_COLUMN, "count", "The number of the fund strategy, or 0."),
                "Without this column no policy follows a fund strategy.",
            ),
            lookup=linked.STRATEGIES_TABLE,
        ),
    )


def _holdings() -> tuple[PolicyField, ...]:
    return (
        _LINK,
        _product(linked.CODE),
        _text(
            "Fund Code",
            "The fund, written exactly as in the fund table of the basis.",
            "fund fundid schemecode",
            linked.FUNDS_TABLE,
        ),
        _VALUATION,
        _field("Units", "quantity", "The units held at the valuation date.", "unitbalance nou"),
        _field(
            "Premium Allocation",
            "rate",
            "The share of future premiums that buys this fund. The shares of a policy that pays "
            "premiums add up to 1.",
            "allocation allocationpct",
            RATES,
        ),
        _field("Fund Entry Date", "date", "The date on which the policy first held the fund."),
        _field(
            "Premiums Allocated To Fund",
            "amount",
            "Premiums that bought this fund since the start, after charges.",
        ),
        *_many(
            "quantity",
            {
                "Units Allocated To Date": "Units bought since the start. AVK does not read it "
                "yet.",
                "Units Cancelled To Date": "Units cancelled since the start. AVK does not read it "
                "yet.",
                "Switches In To Date": "Switches into the fund since the start. AVK does not read "
                "it yet.",
                "Switches Out To Date": "Switches out of the fund since the start. AVK does not "
                "read it yet.",
            },
        ),
        _field(
            "Guaranteed Unit Price",
            "rate",
            "The highest unit price guaranteed so far, in currency units, or 0 without that "
            "guarantee.",
        ),
        _optional(
            _field(linked.TOPUP_UNITS, "quantity", "The part of the units that top-ups bought."),
            _NO_TOP_UP,
        ),
    )


def _participating_policies() -> tuple[PolicyField, ...]:
    fields = {
        f.name: f
        for f in (
            *_policy(
                par.CODE,
                par.VARIANTS_TABLE,
                {
                    0: "In force, paying premiums or fully paid",
                    par.STATUS_PAID_UP: "Reduced paid-up",
                    par.STATUS_REVIVED: "Revived",
                },
                par.MEASUREMENT_MODELS,
            ),
            replace(
                _optional(
                    _field(
                        "Revival Date",
                        "date",
                        "The date of revival. It is empty for a policy that was never revived.",
                    ),
                    "Without this column no policy is treated as revived.",
                ),
                nullable=True,
            ),
            _field(
                "Vested Reversionary Bonus",
                "amount",
                "The reversionary bonus vested up to the valuation date.",
                "vestedbonus accruedbonus rb",
            ),
            _field(
                "Opening Asset Share",
                "amount",
                "The asset share at the valuation date.",
                "assetshare",
            ),
            _field(
                "Asset Share Scaling",
                "rate",
                "The factor already applied to the asset share. 1 if it was not scaled.",
            ),
        )
    }
    fields["Premium Frequency"] = replace(
        fields["Premium Frequency"],
        meaning="The number of premium instalments a year.",
        values={
            1: "Once a year",
            2: "Twice a year",
            4: "Four times a year",
            12: "Every month",
        },
    )
    fields["Annualised Premium"] = replace(
        fields["Annualised Premium"],
        meaning="The premium of one policy year before the factor for its frequency.",
    )
    fields["Gender"] = replace(fields["Gender"], values={"M": "Male", "F": "Female"})
    return tuple(fields[name] for name in par.POLICY_COLUMNS)


def _capital() -> tuple[PolicyField, ...]:
    return (
        replace(
            _ID,
            name="Policy_Number",
            meaning="The policy this row belongs to, written as in the policy table.",
            aliases=(*_ID.aliases, "policynumber"),
        ),
        *_many(
            "amount",
            {
                "Nonfinancial_Capital": "Capital for non-financial risk, used for the risk "
                "adjustment.",
                "Nonhedgeable_Capital": "Capital for non-hedgeable risk, used for its cost in "
                "embedded value.",
            },
        ),
    )


_BOOKS = {
    linked.CODE: {
        linked.POLICY_TABLE: _unit_linked_policies,
        linked.HOLDINGS_TABLE: _holdings,
    },
    par.CODE: {
        par.POLICY_TABLE: _participating_policies,
        par.POLICY_CAPITAL_TABLE: _capital,
    },
}


def book_products() -> tuple[str, ...]:
    """The products whose book is imported as several tables."""
    return tuple(_BOOKS)


def book_tables(product: str) -> dict[str, bool]:
    """The tables of a product's book, policy table first, and whether each is required."""
    if product not in _BOOKS:
        raise ConfigError(
            f"{product} is not imported as a book of several tables. "
            f"Choose from {', '.join(_BOOKS)}, or import its one policy table."
        )
    factory = _registry().for_code(product)
    required = {factory.policy_table, *factory.companion_tables}
    return {name: name in required for name in _BOOKS[product]}


def table_contract(product: str, table: str) -> PolicyContract:
    """The columns of one table of a book, in the order in which they are written."""
    tables = book_tables(product)
    if table not in tables:
        raise ConfigError(f"{product} has no table {table}. Choose from {', '.join(tables)}.")
    fields = _BOOKS[product][table]()
    factory = _registry().for_code(product)
    premiums = tuple(f.name for f in fields if f.units == _YEARLY)
    return PolicyContract(
        product, table, fields, premiums, factory.companion_tables, table != factory.policy_table
    )


def contract_for(product: str, table: str | None) -> PolicyContract:
    """The contract of one table of a book, or of a product's single policy table."""
    return policy_contract(product) if table is None else table_contract(product, table)
