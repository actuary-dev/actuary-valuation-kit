"""What moves when an added basis becomes the reserve held: known before anything is built."""

import re

from avk.extend.bases import HELD
from avk.extend.create import base_factory
from avk.modeldiff.model import Key, describe


def results_that_move(base: str) -> tuple[str, ...]:
    """Every valuation result of `base` that reads the reserve held, directly or through other
    formulas. A result that is not in this list cannot move."""
    factory = base_factory(base)
    model = describe(factory)
    readers: dict[Key, list[Key]] = {}
    for key, formula in model.formulas.items():
        for source in formula.columns:
            readers.setdefault(source, []).append(key)
    replaced = set(re.findall(r"@override\n    def (\w+)", HELD))
    moved = {key for key in model.formulas if key[0] in replaced}
    waiting = [*moved]
    while waiting:
        new = set(readers.get(waiting.pop(), ())) - moved
        moved |= new
        waiting += new
    schema = factory.output_schema("Valuation")
    ratios = factory.aggregate_ratios(schema)
    found = []
    for name, column, basis in schema.entries:
        read = {(column, one) for one in ((basis,) if basis else model.bases)}
        if name in ratios:
            numerator, _, on, _ = ratios[name]
            read.add((numerator, on))
        if read & moved:
            found.append(name)
    return tuple(found)
