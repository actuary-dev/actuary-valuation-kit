"""Evidence in, evidence out: apply a registered analytic to evidence items (plan section 7).

`derive` resolves each evidence argument to its value, calls the registered function, and
returns a sealed evidence item whose provenance names the function, its version, a hash of
the arguments (evidence arguments by id), and the union of the inputs' runs and source files.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from functools import cache
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from pydantic import BaseModel

from avk_agents.analytics.registry import ANALYTICS
from avk_agents.schemas.provenance import (
    Basis,
    EvidenceItem,
    InputDigest,
    Provenance,
    Unit,
    canonical_json,
    result_sha256,
    seal,
    sha256_hex,
    unsealed_id,
)


@cache
def package_version() -> str:
    try:
        return version("avk-agents")
    except PackageNotFoundError:  # pragma: no cover - only outside an installed environment
        return "0+unknown"


def _value(item: EvidenceItem) -> float | tuple[float, ...]:
    if item.shape == "scalar":
        if item.value is None:
            raise ValueError(f"{item.evidence_id} has no value")
        return item.value
    if item.shape == "vector" and item.vector is not None:
        if any(v is None for v in item.vector):
            raise ValueError(f"{item.evidence_id} has missing vector elements")
        return tuple(v for v in item.vector if v is not None)
    raise ValueError(f"{item.evidence_id} is a table; pass a scalar or vector item")


def _resolve(argument: Any) -> Any:
    if isinstance(argument, EvidenceItem):
        return _value(argument)
    if isinstance(argument, (list, tuple)):
        return type(argument)(_resolve(a) for a in argument)
    if isinstance(argument, Mapping):
        return {key: _resolve(value) for key, value in argument.items()}
    return argument


def describe_argument(argument: Any) -> Any:
    """Arguments as canonical JSON: evidence by id, sequences as lists, named amounts as maps
    (the two sides of `crossbasis.bridge`)."""
    if isinstance(argument, EvidenceItem):
        return {"evidence_id": argument.evidence_id}
    if isinstance(argument, (list, tuple)):
        return [describe_argument(a) for a in argument]
    if isinstance(argument, Mapping):
        return {str(key): describe_argument(value) for key, value in argument.items()}
    return argument


def _evidence(argument: Any) -> list[EvidenceItem]:
    if isinstance(argument, EvidenceItem):
        return [argument]
    if isinstance(argument, (list, tuple)):
        return [item for a in argument for item in _evidence(a)]
    if isinstance(argument, Mapping):
        return [item for value in argument.values() for item in _evidence(value)]
    return []


def derive(
    name: str,
    arguments: Mapping[str, Any],
    *,
    label: str,
    unit: Unit,
    sign_convention: str,
    select: str | Callable[[Any], float | None] | None = None,
    measure: str | None = None,
    basis: Basis = "none",
    step: int | None = None,
    filters: Mapping[str, str] | None = None,
    computed_at: datetime | None = None,
) -> tuple[EvidenceItem, Any]:
    """Call analytic `name` with keyword `arguments`; return (sealed evidence, raw result).

    The evidence value is the result itself when it is a number (or None), a vector when it
    is a tuple of numbers, and otherwise the attribute (or function of the result) `select`.
    """
    spec = ANALYTICS[name]
    result = spec.function(**{key: _resolve(value) for key, value in arguments.items()})
    picked: Any = result
    if isinstance(select, str):
        picked = getattr(result, select)
    elif select is not None:
        picked = select(result)
    elif isinstance(result, BaseModel):
        raise ValueError(f"{name} returns {type(result).__name__}; say which field to select")
    value: float | None = None
    vector: tuple[float | None, ...] | None = None
    if isinstance(picked, tuple):
        vector = tuple(None if v is None else float(v) for v in picked)
    elif picked is not None:
        value = float(picked)
    inputs = [item for argument in arguments.values() for item in _evidence(argument)]
    run_ids = sorted({run for item in inputs for run in item.provenance.run_ids})
    files: dict[tuple[str, str | None], InputDigest] = {}
    for item in inputs:
        for digest in item.provenance.source_files:
            files[(digest.path, digest.sha256)] = digest
    arguments_json = {key: describe_argument(arguments[key]) for key in sorted(arguments)}
    item = EvidenceItem(
        evidence_id=unsealed_id(),
        label=label,
        measure=measure,
        basis=basis,
        step=step,
        filters=dict(filters or {}),
        unit=unit,
        sign_convention=sign_convention,
        shape="vector" if vector is not None else "scalar",
        value=value,
        vector=vector,
        provenance=Provenance(
            run_ids=tuple(run_ids),
            source_files=tuple(files[key] for key in sorted(files, key=str)),
            function=spec.qualified_name,
            function_version=package_version(),
            arguments_sha256=sha256_hex(canonical_json(arguments_json)),
            tool=f"avk_agents.analytics/{name}@{package_version()}",
            computed_at=computed_at or datetime.now(UTC),
            result_sha256=result_sha256(value=value, vector=vector),
        ),
    )
    return seal(item), result
