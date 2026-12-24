"""A shocked interest curve as a derived artefact (plan sections 6.1 and 9.3, gap G4).

The engine's interest case (`src/avk/runs/cases.py: _shocked_interest`) shifts every value of
the `interest_rates` table: `(value + additive) x multiplicative`, in float64, with no floor,
rejecting only non-finite values and annual-effective values at or below -100%. This transform
repeats that arithmetic on the curve file itself (`avk_curves_v1`: `year,field,value`), one
IEEE operation pair per cell, and writes each result as its shortest round-trip decimal, so the
engine reads back exactly the doubles its own case would have computed. UNIT_LINKED, which
cannot run Cases (gap G2), gets its interest ladder this way; a contract test on TERM shows the
derived-curve Valuation reproduces the native interest case bit for bit.

Only the `value` column changes; every other cell keeps its written text, so the derived file
differs from its source in the shocked values alone.
"""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path

from avk_agents.catalog.artefacts import ArtefactStore
from avk_agents.schemas.engine import ArtefactRef
from avk_agents.schemas.provenance import sha256_hex

from . import TRANSFORM_PACKAGE, transform_version

NAME = f"{TRANSFORM_PACKAGE}.derive_shocked_curve"
VALUE = "value"


class CurveShockError(ValueError):
    pass


def shock_value(value: float, additive: float, multiplicative: float) -> float:
    """The engine's arithmetic for one cell: `(value + additive) * multiplicative`."""
    return (value + additive) * multiplicative


def shocked_curve(source: bytes, additive: float, multiplicative: float) -> tuple[bytes, int]:
    """The curve file with every value shocked; returns (content, rows).

    Values become `repr(float)`, the shortest decimal that parses back to the same double.
    """
    if not (math.isfinite(additive) and math.isfinite(multiplicative)):
        raise CurveShockError("a curve shock needs finite additive and multiplicative terms")
    text = source.decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text, newline=""))
    rows = list(reader)
    if not rows or VALUE not in rows[0]:
        raise CurveShockError("not an avk_curves_v1 table: no 'value' column")
    header = rows[0]
    column = header.index(VALUE)
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    count = 0
    for line, row in enumerate(rows[1:], start=2):
        if not row:
            continue
        try:
            value = float(row[column])
        except ValueError:
            raise CurveShockError(f"line {line}: value is not a number") from None
        shocked = shock_value(value, additive, multiplicative)
        if not math.isfinite(shocked) or shocked <= -1:
            # cases.py refuses the same values ("shock produces invalid assumption values").
            raise CurveShockError(f"line {line}: the shock produces an invalid rate")
        writer.writerow([repr(shocked) if i == column else cell for i, cell in enumerate(row)])
        count += 1
    return out.getvalue().encode("utf-8"), count


def derive_shocked_curve(
    artefacts: ArtefactStore,
    source: Path,
    *,
    product: str,
    additive: float = 0.0,
    multiplicative: float = 1.0,
    logical_name: str = "interest_rates",
    source_label: str | None = None,
) -> ArtefactRef:
    """Register the shocked curve as a derived artefact and return it (idempotent)."""
    data = source.read_bytes()
    content, rows = shocked_curve(data, additive, multiplicative)
    return artefacts.put(
        content,
        kind="curve",
        logical_name=logical_name,
        product=product,
        file_name=f"{logical_name}.csv",
        rows=rows,
        transform=NAME,
        transform_version=transform_version(),
        inputs={source_label or logical_name: sha256_hex(data)},
        parameters={"additive": additive, "multiplicative": multiplicative},
    )
