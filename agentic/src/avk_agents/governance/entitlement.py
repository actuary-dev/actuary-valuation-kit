"""Who may read released answers: the entitlement scope of ledger reads (plan section 12).

On Postgres the answers table carries row-level security by entitlement (see
`ledger_postgres`). Every answer row holds the products of the evidence its text may draw on:
the items it cites, every item recorded for its thread, and the items those derive from. A
reader sees an answer when it may see every one of those products. The service names the
reader for each request with `reading_as`; ledger reads outside any request (the graph
resuming threads on start, chain verification, exports) read as the service itself, which sees
every product.

This module is pure: it holds the request's scope and the product rules, and imports no
storage. The file-backed ledger ignores the scope, as it did before Postgres existed.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

EVERY_PRODUCT = "*"

# None: every product (the service itself); a tuple: exactly these products.
_READER: ContextVar[tuple[str, ...] | None] = ContextVar("avk_ledger_reader", default=None)


@contextmanager
def reading_as(products: tuple[str, ...] | None) -> Iterator[None]:
    """Read the ledger, for the duration of the block, as a principal entitled to `products`."""
    token = _READER.set(products)
    try:
        yield
    finally:
        _READER.reset(token)


def reader_products() -> tuple[str, ...] | None:
    return _READER.get()


def setting_value(products: tuple[str, ...] | None) -> str:
    """The `avk.products` session setting: `*` or a Postgres text array literal."""
    if products is None:
        return EVERY_PRODUCT
    quoted = (
        '"' + product.replace("\\", "\\\\").replace('"', '\\"') + '"'
        for product in sorted(set(products))
    )
    return "{" + ",".join(quoted) + "}"


def evidence_products(
    cited: Iterable[str], lookup: Mapping[str, Mapping[str, Any]]
) -> tuple[str, ...]:
    """The products of the cited evidence items and of every item they were derived from.

    `lookup` maps evidence ids to `EvidenceItem` bodies (JSON dictionaries). An item names its
    product in `filters["product"]` (actuarial-data measures); a derived item (`run_analytic`)
    names its inputs in `provenance.parents`. Ids missing from `lookup` add nothing.
    Example: an answer citing a derived item `d` whose parents are `a` (TERM) and `b`
    (UNIT_LINKED) draws on ("TERM", "UNIT_LINKED").
    """
    seen: set[str] = set()
    pending = list(cited)
    products: set[str] = set()
    while pending:
        evidence_id = pending.pop()
        if evidence_id in seen:
            continue
        seen.add(evidence_id)
        body = lookup.get(evidence_id)
        if body is None:
            continue
        product = (body.get("filters") or {}).get("product")
        if isinstance(product, str) and product:
            products.add(product)
        pending.extend((body.get("provenance") or {}).get("parents") or ())
    return tuple(sorted(products))


def answer_citations(answer: Mapping[str, Any]) -> tuple[str, ...]:
    """Every evidence id an `AnswerRecord` body cites: its evidence ids and appendix rows."""
    ids = list(answer.get("evidence_ids") or ())
    ids += [row["evidence_id"] for row in answer.get("appendix") or () if "evidence_id" in row]
    return tuple(dict.fromkeys(ids))
