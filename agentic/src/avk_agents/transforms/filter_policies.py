"""Cohorts of a policy tape as derived artefacts (plan section 6.1, `submit_cohort_rerun`).

A `PolicyFilter` is compiled to a Polars expression by code: each predicate names a column of
the product's policy table and an operator from a closed list, and its values become literals.
Nothing is ever evaluated as text (no `eval`, no SQL). The tape is read with every column as
written text, so identifiers such as `000123` keep their spelling (PR #5 fix 3), and the
filtered rows are written back unchanged. Companion tables (for example `policy_funds_ul`) keep
the rows whose `Policy Number` is in the cohort.

Typing rule: a predicate whose values are all numbers compares the column as float64 (a cell
that is not a number never matches); otherwise it compares the written text, which orders ISO
dates correctly.
"""

from __future__ import annotations

import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from avk_agents.catalog.artefacts import ArtefactStore
from avk_agents.schemas.engine import ArtefactRef, PolicyFilter, Predicate
from avk_agents.schemas.provenance import canonical_json, sha256_hex

from . import TRANSFORM_PACKAGE, transform_version

NAME = f"{TRANSFORM_PACKAGE}.filter_policies"
POLICY_NUMBER = "Policy Number"


class PolicyFilterError(ValueError):
    pass


def read_tape(data: bytes) -> pl.DataFrame:
    """A policy tape with every column as written text (empty cells as null)."""
    return pl.read_csv(io.BytesIO(data), infer_schema=False)


def _numeric(values: Sequence[str | int | float]) -> bool:
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)


def predicate_expression(predicate: Predicate, columns: Sequence[str]) -> pl.Expr:
    """One predicate as a Polars expression over a text-typed tape."""
    if predicate.field not in columns:
        raise PolicyFilterError(f"the policy table has no field {predicate.field!r}")
    values = predicate.values
    if _numeric(values):
        column = pl.col(predicate.field).cast(pl.Float64, strict=False)
        literals: list[pl.Expr] = [pl.lit(float(v), dtype=pl.Float64) for v in values]
        numbers = [float(v) for v in values]
    else:
        column = pl.col(predicate.field)
        literals = [pl.lit(str(v), dtype=pl.String) for v in values]
        numbers = []
    match predicate.op:
        case "eq":
            expression = column == literals[0]
        case "ne":
            expression = column != literals[0]
        case "ge":
            expression = column >= literals[0]
        case "le":
            expression = column <= literals[0]
        case "between":
            expression = (column >= literals[0]) & (column <= literals[1])
        case "in":
            expression = (
                column.is_in(numbers) if numbers else column.is_in([str(v) for v in values])
            )
    # A null cell (blank or not a number) never satisfies a predicate.
    return expression.fill_null(False)


def compile_filter(policy_filter: PolicyFilter, columns: Sequence[str]) -> pl.Expr:
    expression = pl.lit(True)
    for predicate in policy_filter.predicates:
        expression = expression & predicate_expression(predicate, columns)
    return expression


def _write(frame: pl.DataFrame) -> bytes:
    buffer = io.BytesIO()
    frame.write_csv(buffer, line_terminator="\n")
    return buffer.getvalue()


@dataclass(frozen=True)
class FilteredTapes:
    tape: bytes
    companions: dict[str, bytes]
    policies: int
    companion_rows: dict[str, int]


def filter_tapes(
    tape: bytes, companions: Mapping[str, bytes], policy_filter: PolicyFilter
) -> FilteredTapes:
    frame = read_tape(tape)
    if POLICY_NUMBER not in frame.columns:
        raise PolicyFilterError(f"the policy table has no {POLICY_NUMBER!r} column")
    kept = frame.filter(compile_filter(policy_filter, frame.columns))
    if kept.height == 0:
        raise PolicyFilterError("the filter selects no policies")
    if kept.height > policy_filter.max_policies:
        raise PolicyFilterError(
            f"the filter selects {kept.height} policies, above max_policies "
            f"{policy_filter.max_policies}"
        )
    numbers = kept[POLICY_NUMBER].to_list()
    out: dict[str, bytes] = {}
    rows: dict[str, int] = {}
    for name, data in sorted(companions.items()):
        table = read_tape(data)
        if POLICY_NUMBER not in table.columns:
            raise PolicyFilterError(f"companion table {name} has no {POLICY_NUMBER!r} column")
        selected = table.filter(pl.col(POLICY_NUMBER).is_in(numbers))
        out[name] = _write(selected)
        rows[name] = selected.height
    return FilteredTapes(_write(kept), out, kept.height, rows)


def filter_policies(
    artefacts: ArtefactStore,
    *,
    product: str,
    policy_table: str,
    tape: Path,
    companions: Mapping[str, Path],
    policy_filter: PolicyFilter,
) -> dict[str, ArtefactRef]:
    """Register the filtered tape and companions; returns logical name -> artefact."""
    tape_bytes = tape.read_bytes()
    companion_bytes = {name: path.read_bytes() for name, path in companions.items()}
    result = filter_tapes(tape_bytes, companion_bytes, policy_filter)
    inputs = {policy_table: sha256_hex(tape_bytes)} | {
        name: sha256_hex(data) for name, data in companion_bytes.items()
    }
    parameters = {"filter": policy_filter.model_dump(mode="json")}
    # Every table of one cohort records the whole cohort's inputs and the filter digest.
    cohort = sha256_hex(canonical_json({"inputs": inputs, **parameters}))
    refs = {
        policy_table: artefacts.put(
            result.tape,
            kind="policy_tape",
            logical_name=policy_table,
            product=product,
            file_name=f"{policy_table}.csv",
            rows=result.policies,
            transform=NAME,
            transform_version=transform_version(),
            inputs=inputs,
            parameters={**parameters, "cohort": cohort},
        )
    }
    for name, content in result.companions.items():
        refs[name] = artefacts.put(
            content,
            kind="policy_tape",
            logical_name=name,
            product=product,
            file_name=f"{name}.csv",
            rows=result.companion_rows[name],
            transform=NAME,
            transform_version=transform_version(),
            inputs=inputs,
            parameters={**parameters, "cohort": cohort},
        )
    return refs
