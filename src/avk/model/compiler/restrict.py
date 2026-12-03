"""Restriction: the part of a scheduled product that a run reads.

A run that reads a few columns (StressCapital reads its capital sources) need not compute the
rest. `restrict` keeps the requested columns and everything they read, at any month offset,
and drops every other formula. Passes keep their order and direction and members keep their
order, so each kept column is evaluated by the same formula from the same values as in the
whole product: restricted and whole kernels agree bit for bit on every kept column. Bindings
and the manifest are kept whole, so a restricted kernel takes exactly the whole kernel's
inputs.
"""

from collections.abc import Iterable
from dataclasses import replace

from avk.model.ir import Col, Pass, ProductIR, walk

Key = tuple[str, str | None]


def restrict(ir: ProductIR, roots: Iterable[Key]) -> ProductIR:
    """`ir` computing only `roots` (formula or state keys) and their dependencies."""
    formulas = {q.key: q for q in ir.quantities if q.kind != "binding"}
    wanted = list(roots)
    unknown = sorted(str(key) for key in wanted if key not in formulas)
    if unknown:
        raise ValueError(f"{ir.code}: cannot restrict to columns it does not compute: {unknown}")
    kept: set[Key] = set()
    while wanted:
        key = wanted.pop()
        if key in kept or key not in formulas:  # bindings are kept whole
            continue
        kept.add(key)
        quantity = formulas[key]
        wanted.extend((dep.name, dep.basis) for dep in quantity.deps)
        wanted.extend((n.name, n.basis) for n in walk(quantity.expr) if isinstance(n, Col))
    passes: list[Pass] = []
    for stage in ir.passes:
        members = tuple(key for key in stage.members if key in kept)
        if members:
            passes.append(replace(stage, index=len(passes), members=members))
    quantities = tuple(q for q in ir.quantities if q.kind == "binding" or q.key in kept)
    return replace(ir, quantities=quantities, passes=tuple(passes))
