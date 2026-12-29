"""Policy columns and the choices needed to give an extract actuarial meaning."""

import csv
import re
from dataclasses import dataclass, field, replace
from functools import cache
from importlib.resources import files
from typing import Literal, cast

from avk.extend.own_columns import PolicyColumn, WithOwnColumns
from avk.products.credit_life import validation as credit
from avk.products.immediate_annuity.bindings import CODE as ANNUITY
from avk.products.immediate_annuity.validation import REQUIRED as IMMEDIATE
from avk.products.registry import ProductFactory, ProductRegistry, made_from
from avk.products.rider.validation import OPTIONS
from avk.products.savings.bindings import DEFERRED, ENDOWMENT
from avk.products.savings.validation import DEFERRED_REQUIRED, ENDOWMENT_REQUIRED
from avk.products.term import validation as term
from avk.products.universal_life.bindings import CODE as UNIVERSAL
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
    basis table that must hold each value. A column that the product declares itself is `own`:
    its declaration, not the kind, says which values are allowed."""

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
    own: bool = False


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
    made_from: str = ""  # the built-in product whose columns these are, when it is another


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


YEARLY = (UnitChoice("annual", "Full year", "All instalments of one policy year added up."),)
UNITS = {
    "": (),
    "years": (YEARS, MONTHS),
    "months": (MONTHS, YEARS),
    "age": AGE,
    "rate": RATES,
    "annual": ANNUAL,
    "single": SINGLE,
    "yearly": YEARLY,
}


def _choice(text: str) -> Value:
    return int(text) if text.isdigit() else text


def _pairs(text: str) -> list[tuple[str, str]]:
    return [(key, value) for key, _, value in (pair.partition("=") for pair in text.split("|"))]


def _described(row: dict[str, str]) -> PolicyField:
    flags = row["flags"].split()
    return PolicyField(
        row["name"],
        cast(Kind, row["kind"]),
        "optional" not in flags,
        row["meaning"],
        tuple(row["aliases"].split()),
        UNITS[row["units"]],
        {_choice(k): v for k, v in _pairs(row["values"]) if k},
        {k: _choice(v) for k, v in _pairs(row["synonyms"]) if k},
        row["kind"] in ("years", "months", "code", "count"),
        row["note"],
        repeats="repeats" in flags,
        ask="ask" in flags,
        nullable="nullable" in flags,
        lookup=row["lookup"],
    )


@cache
def _dictionary() -> tuple[tuple[str, PolicyField], ...]:
    text = files("avk.onboarding").joinpath("fields.csv").read_text(encoding="utf-8")
    return tuple((row["table"], _described(row)) for row in csv.DictReader(text.splitlines()))


def described(*tables: str) -> dict[str, PolicyField]:
    """The fields of `fields.csv` by name; a later table's description replaces an earlier one.

    `single` describes the products with one policy table and `book` the columns that the
    unit-linked and participating books share."""
    return {f.name: f for table in tables for t, f in _dictionary() if t == table}


def product_field(product: str, *labels: str) -> PolicyField:
    """The product column: it holds the product's code, or one of its `labels`."""
    return PolicyField(
        "Product Code",
        "label",
        True,
        "The product, which must be the one you chose.",
        ("product", "prodcode"),
        values=dict.fromkeys((product, *labels), product),
    )


_OWN: dict[str, tuple[Kind, str]] = {  # type of a declared column -> kind and units
    "amount": ("amount", ""),
    "number": ("quantity", ""),
    "whole number": ("count", ""),
    "fraction": ("rate", "rate"),
    "years": ("years", "years"),
    "months": ("months", "months"),
    "choice": ("code", ""),
}


def _own_field(column: PolicyColumn) -> PolicyField:
    kind, units = _OWN[column.type]
    optional = column.default is not None
    note = "" if column.values else f"It holds {column.allowed}."
    if column.default is not None:
        note = f"{note} Where it is missing, {column.default:g} is used.".strip()
    return PolicyField(
        column.name,
        kind,
        not optional,
        column.description,
        (normalise(column.name),),
        UNITS[units],
        {key: told for key, told in column.values.items()},
        {told: key for key, told in column.values.items()},
        kind in ("years", "months", "code", "count"),
        note,
        ask=optional,
        nullable=optional,
        own=True,
    )


def own_fields(factory: ProductFactory) -> tuple[PolicyField, ...]:
    """The columns that a product declares beside those of its starting product."""
    if not isinstance(factory, WithOwnColumns):
        return ()
    return tuple(_own_field(column) for column in factory.own_columns)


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
    ANNUITY: IMMEDIATE,
    UNIVERSAL: LIFE_REQUIRED,
    "US_UNIVERSAL_LIFE": (
        *LIFE_REQUIRED,
        "Smoking Status",
        "Mortality Rating",
        "Guarantee Term (Years)",
        "Guarantee Account",
        "Guarantee Monthly Charge",
    ),
}
_RIDER_LABELS = {1: "Accidental Death", 2: "Critical Illness", 3: "Disability Rider"}


def supported_products() -> tuple[str, ...]:
    return tuple(_REQUIRED)


def _registry() -> ProductRegistry:
    """Read each time: a product can be put in use while the app is open."""
    return ProductRegistry.default()


def policy_contract(code: str) -> PolicyContract:
    """Use the validator's order and the factory's table for each supported book. A product made
    from another one has the policy columns of that one."""
    base = made_from(code)
    if base in ("UNIT_LINKED", "PARTICIPATING"):
        guide = base.lower().replace("_", "-")
        raise ConfigError(
            f"{code} has a book of several tables, so its one policy table is not enough. "
            f"Import the tables together. See docs/products/{guide}.md and "
            "docs/inputs/importing-policies.md."
        )
    if base not in _REQUIRED:
        raise ConfigError(f"Unknown import product {code}. Choose a supported product.")
    factory = _registry().for_code(code)
    fields = described("single", base)
    labels = []
    for option, rider in OPTIONS.items():
        if rider == base:
            labels.append(_RIDER_LABELS[option])
            fields["Rider Option"] = PolicyField(
                "Rider Option",
                "code",
                True,
                "The option selects the rider.",
                ("ridercode",),
                values={option: _RIDER_LABELS[option]},
                whole=True,
            )
    fields["Product Code"] = replace(product_field(code, *labels), required=False)
    names = tuple(dict.fromkeys((*_REQUIRED[base], "Policy Status", "Currency", "Product Code")))
    ordered = tuple(fields[k] for k in names) + own_fields(factory)
    premiums = tuple(f.name for f in ordered if f.units in (ANNUAL, SINGLE))
    return PolicyContract(
        code, factory.policy_table, ordered, premiums, factory.companion_tables, made_from=base
    )
