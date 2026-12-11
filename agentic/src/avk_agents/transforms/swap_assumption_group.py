"""Tables taken from another assumption group, and parameter rows changed (plan 6.1, G-5).

`swap_assumption_group` is the transform behind every chained analysis of change: run Sk of a
UNIT_LINKED chain uses the closing template with the groups not yet switched taken from the
opening template, and each such table becomes an artefact whose provenance names the template
it came from and the group (`semantic/aoc_groups.yaml`). The bytes are copied unchanged, so the
artefact's digest equals the source table's digest.

`override_parameters` is the same transform at row level, for `RunSpec.parameter_overrides`:
the rows `(product, parameter)` of `product_parameters` get a new value, written as its
shortest round-trip decimal; every other byte is kept. An unknown parameter is refused, as the
engine's own override check refuses it.
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Mapping
from pathlib import Path

from avk_agents.catalog.artefacts import ArtefactStore
from avk_agents.schemas.engine import ArtefactRef
from avk_agents.schemas.provenance import sha256_hex

from . import TRANSFORM_PACKAGE, transform_version

NAME = f"{TRANSFORM_PACKAGE}.swap_assumption_group"
PARAMETERS_NAME = f"{TRANSFORM_PACKAGE}.swap_assumption_group.override_parameters"


class SwapError(ValueError):
    pass


def _rows(data: bytes) -> int:
    return max(len([line for line in data.decode("utf-8-sig").splitlines() if line.strip()]) - 1, 0)


def swap_table(
    artefacts: ArtefactStore,
    source: Path,
    *,
    product: str,
    logical_name: str,
    group: str,
    from_template: str,
    kind: str = "assumption_table",
) -> ArtefactRef:
    """One table of `group`, taken unchanged from template `from_template`."""
    data = source.read_bytes()
    return artefacts.put(
        data,
        kind="policy_tape" if kind == "policy_tape" else "assumption_table",
        logical_name=logical_name,
        product=product,
        file_name=f"{logical_name}{source.suffix or '.csv'}",
        rows=_rows(data),
        transform=NAME,
        transform_version=transform_version(),
        inputs={f"{from_template}:{logical_name}": sha256_hex(data)},
        parameters={"group": group, "from_template": from_template, "logical_name": logical_name},
    )


def swap_assumption_group(
    artefacts: ArtefactStore,
    tables: Mapping[str, Path],
    *,
    product: str,
    group: str,
    from_template: str,
    policy_tables: frozenset[str] = frozenset(),
) -> dict[str, ArtefactRef]:
    """Every table of a group from one template; returns logical name -> artefact."""
    return {
        name: swap_table(
            artefacts,
            path,
            product=product,
            logical_name=name,
            group=group,
            from_template=from_template,
            kind="policy_tape" if name in policy_tables else "assumption_table",
        )
        for name, path in sorted(tables.items())
    }


def overridden_parameters(data: bytes, column: str, overrides: Mapping[str, float]) -> bytes:
    """`product_parameters` with the rows (column, name) set to the override values."""
    for name, value in overrides.items():
        if not math.isfinite(value):
            raise SwapError(f"parameter {name!r}: the override is not a finite number")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    if not rows or rows[0][:3] != ["product", "parameter", "value"]:
        raise SwapError("not an avk_parameters_v1 table (product,parameter,value)")
    seen: set[str] = set()
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(rows[0])
    for row in rows[1:]:
        if row and row[0] == column and row[1] in overrides:
            row = [row[0], row[1], repr(float(overrides[row[1]])), *row[3:]]
            seen.add(row[1])
        if row:
            writer.writerow(row)
    missing = sorted(set(overrides) - seen)
    if missing:
        raise SwapError(f"product_parameters has no {column} row for {missing}")
    return out.getvalue().encode("utf-8")


def override_parameters(
    artefacts: ArtefactStore,
    source: Path,
    *,
    product: str,
    parameter_column: str,
    overrides: Mapping[str, float],
) -> ArtefactRef:
    data = source.read_bytes()
    content = overridden_parameters(data, parameter_column, overrides)
    return artefacts.put(
        content,
        kind="parameters",
        logical_name="product_parameters",
        product=product,
        file_name="product_parameters.csv",
        rows=_rows(content),
        transform=PARAMETERS_NAME,
        transform_version=transform_version(),
        inputs={"product_parameters": sha256_hex(data)},
        parameters={
            "parameter_column": parameter_column,
            "overrides": {k: float(v) for k, v in sorted(overrides.items())},
        },
    )
