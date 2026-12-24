"""Field contracts for the books that need more than one table."""

from avk.onboarding.contracts import (
    YEARLY,
    PolicyContract,
    _registry,
    described,
    policy_contract,
    product_field,
)
from avk.products.participating import bindings as par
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
    described_in, columns = _BOOKS[product][table]
    known = {**described(*described_in), "Product Code": product_field(product)}
    fields = tuple(known[name] for name in columns)
    factory = _registry().for_code(product)
    premiums = tuple(f.name for f in fields if f.units == YEARLY)
    return PolicyContract(
        product, table, fields, premiums, factory.companion_tables, table != factory.policy_table
    )


def contract_for(product: str, table: str | None) -> PolicyContract:
    """The contract of one table of a book, or of a product's single policy table."""
    return policy_contract(product) if table is None else table_contract(product, table)
