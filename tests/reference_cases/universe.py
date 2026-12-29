"""Everything a user can select for a product, read from the code the engine itself uses.

Nothing here is typed by hand, so a new accepted value, policy column, parameter, shock,
basis or run mode appears by itself, and `test_coverage.py` then asks for its case.
"""

import dataclasses
import tempfile
from functools import cache
from pathlib import Path

import polars as pl

from avk.demo.generate import generate
from avk.model.lang import Binding
from avk.onboarding.contracts import policy_contract, supported_products
from avk.products.capabilities import RUN_MODES
from avk.products.registry import ProductRegistry
from avk.runs.cases import Case, Shock

PRODUCTS = (
    "NONPAR_SAVINGS",
    "DEFERRED_ANNUITY",
    "IMMEDIATE_ANNUITY",
    "UNIVERSAL_LIFE",
    "CREDIT_LIFE",
    "ACCIDENTAL_DEATH_RIDER",
    "CRITICAL_ILLNESS_RIDER",
    "DISABILITY_RIDER",
)
# Products a user can import that have no entry in the list yet, and where their tests are.
ELSEWHERE = {
    "TERM": "tests/regression and docs/term-validation-scope.md",
    "US_TERM": "tests/us and docs/united-states.md",
    "US_WHOLE_LIFE": "tests/us and docs/united-states.md",
    "US_UNIVERSAL_LIFE": "tests/us and docs/united-states.md#universal-life-in-this-run",
    "US_FIXED_ANNUITY": "tests/us and docs/united-states.md#annuities",
    "US_INCOME_ANNUITY": "tests/us and docs/united-states.md#annuities",
}
Item = tuple[str, str, str]  # product, dimension, value


def every_product() -> tuple[str, ...]:
    return supported_products()


def _parameters(code: str) -> set[str]:
    """Parameters the model reads and those its complete basis holds (prudence margins are
    read before the projection, so they are only in the basis)."""
    model = ProductRegistry.default().for_code(code).definition()
    bindings = (getattr(model, name, None) for name in dir(model))
    read = {b.name for b in bindings if isinstance(b, Binding) and b.kind == "params"}
    with tempfile.TemporaryDirectory() as folder:
        generate(Path(folder), code, 2, 209)
        table = pl.read_csv(Path(folder) / "basis" / "product_parameters.csv")
    return read | set(table.filter(pl.col("product") == code)["parameter"])


@cache
def universe(code: str) -> frozenset[Item]:
    factory = ProductRegistry.default().for_code(code)
    capabilities = factory.capabilities
    items: set[Item] = set()
    for field in policy_contract(code).fields:
        items.add((code, "policy column", field.name))
        items |= {(code, field.name, str(value)) for value in field.values or {}}
    items |= {(code, "parameter", name) for name in _parameters(code)}
    for mode in RUN_MODES:
        for basis in capabilities.modes.get(mode, ()) if capabilities else ("reserving", "be"):
            items.add((code, "run mode", f"{mode}, {basis}"))
            if mode == "Cases":
                items |= {(code, "shock", f"{s}, {basis}") for s in factory.supported_shocks}
    settings = {f.name for kind in (Case, Shock) for f in dataclasses.fields(kind)}
    items |= {(code, "case setting", name) for name in settings - {"name", "shocks"}}
    return frozenset(items)
