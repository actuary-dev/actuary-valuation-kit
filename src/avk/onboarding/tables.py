"""Field contracts for the books that need more than one table."""

from avk.onboarding.contracts import (
    YEARLY,
    PolicyContract,
    _registry,
    described,
    own_fields,
    policy_contract,
    product_field,
)
from avk.products.participating import bindings as par
from avk.products.registry import made_from
from avk.products.unit_linked import bindings as linked
from avk.products.unit_linked.validation import HOLDING_COLUMNS, POLICY_COLUMNS
from avk.runtime.errors import ConfigError

# The tables of each book, policy table first: where `fields.csv` describes the columns, and
# the columns in valuation order.
_BOOKS: dict[str, dict[str, tuple[tuple[str, ...], tuple[str, ...]]]] = {
    linked.CODE: {
        linked.POLICY_TABLE: (
            ("single", "book", linked.CODE),
            (
                *POLICY_COLUMNS,
                *(name for _, name, _ in linked.TOPUP_POLICY_FIELDS),
                linked.STRATEGY_COLUMN,
            ),
        ),
        linked.HOLDINGS_TABLE: (("holdings",), (*HOLDING_COLUMNS, linked.TOPUP_UNITS)),
    },
    par.CODE: {
        par.POLICY_TABLE: (("single", "book", par.CODE), par.POLICY_COLUMNS),
        par.POLICY_CAPITAL_TABLE: (
            ("capital",),
            ("Policy_Number", *par.POLICY_CAPITAL_FIELDS),
        ),
    },
}

# What a person calls each companion table, and what one row of it holds.
_NAMES = {
    linked.HOLDINGS_TABLE: (
        "Fund holdings",
        "One row for each policy and fund, with the units the policy holds in it.",
    ),
    par.POLICY_CAPITAL_TABLE: (
        "Capital by policy",
        "One row for each policy, with its non-financial and non-hedgeable capital.",
    ),
}


def table_name(table: str) -> tuple[str, str]:
    """The name of a companion table in plain words, and what one of its rows holds."""
    return _NAMES.get(table, (table.replace("_", " ").capitalize(), ""))


def has_tables(product: str) -> bool:
    """Whether the book of a product, or of the product it is made from, has several tables."""
    return made_from(product) in _BOOKS


def book_products() -> tuple[str, ...]:
    """The products whose book is imported as several tables."""
    return tuple(_BOOKS)


def book_tables(product: str) -> dict[str, bool]:
    """The tables of a product's book, policy table first, and whether each is required."""
    if not has_tables(product):
        raise ConfigError(
            f"{product} is not imported as a book of several tables. "
            f"Choose from {', '.join(_BOOKS)}, or import its one policy table."
        )
    factory = _registry().for_code(product)
    required = {factory.policy_table, *factory.companion_tables}
    return {name: name in required for name in _BOOKS[made_from(product)]}


def table_contract(product: str, table: str) -> PolicyContract:
    """The columns of one table of a book, in the order in which they are written."""
    tables = book_tables(product)
    if table not in tables:
        raise ConfigError(f"{product} has no table {table}. Choose from {', '.join(tables)}.")
    described_in, columns = _BOOKS[made_from(product)][table]
    known = {**described(*described_in), "Product Code": product_field(product)}
    factory = _registry().for_code(product)
    own = own_fields(factory) if table == factory.policy_table else ()
    fields = tuple(known[name] for name in columns) + own
    premiums = tuple(f.name for f in fields if f.units == YEARLY)
    return PolicyContract(
        product,
        table,
        fields,
        premiums,
        factory.companion_tables,
        table != factory.policy_table,
        made_from(product),
    )


def contract_for(product: str, table: str | None) -> PolicyContract:
    """The contract of one table of a book, or of a product's single policy table."""
    return policy_contract(product) if table is None else table_contract(product, table)
