"""Shared provenance assembly for actuarial-data (plan sections 5, 6.2 and 7)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from avk_agents.analytics.evidence import package_version
from avk_agents.schemas.catalog import StoredTable
from avk_agents.schemas.provenance import (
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


def tool_version(tool: str) -> str:
    return f"actuarial-data/{tool}@1.0.0"


def table_source(run_id: str, table: StoredTable) -> InputDigest:
    return InputDigest(
        logical_name=table.name, path=f"runs/{run_id}/{table.parquet}", sha256=table.parquet_sha256
    )


def stamp(item: EvidenceItem, tool: str) -> EvidenceItem:
    """Preserve source resolution provenance under the MCP tool version."""
    return seal(
        item.model_copy(
            update={"provenance": item.provenance.model_copy(update={"tool": tool_version(tool)})}
        )
    )


def make_evidence(
    tool: str,
    label: str,
    *,
    parents: Sequence[EvidenceItem] = (),
    sources: Iterable[InputDigest] = (),
    runs: Iterable[str] = (),
    function: str | None = None,
    arguments: Mapping[str, Any] | None = None,
    sql: str | None = None,
    value: float | None = None,
    vector: tuple[float | None, ...] | None = None,
    table_ref: str | None = None,
    unit: Unit = "currency",
    measure: str | None = None,
    source: EvidenceItem | None = None,
    sign: str = "signed_movement",
    filters: Mapping[str, str] | None = None,
) -> EvidenceItem:
    """Seal a scalar, vector or Parquet reference, including replay arguments.

    `filters` replaces the source's filters; interfaces.md 5.4 labels arrive this way.
    """
    files = {
        (f.path, f.sha256): f
        for f in (*sources, *(f for p in parents for f in p.provenance.source_files))
    }
    payload = {"value": value, "vector": vector, "table_ref": table_ref}
    args = dict(arguments) if arguments is not None else None
    return seal(
        EvidenceItem(
            evidence_id=unsealed_id(),
            label=label,
            measure=measure,
            unit=unit,
            sign_convention=sign,
            basis=source.basis if source else "none",
            step=source.step if source else None,
            filters=dict(filters) if filters is not None else source.filters if source else {},
            shape="table"
            if table_ref is not None
            else "vector"
            if vector is not None
            else "scalar",
            **payload,
            provenance=Provenance(
                run_ids=tuple(
                    sorted(set(runs) | {r for p in parents for r in p.provenance.run_ids})
                ),
                source_files=tuple(files[key] for key in sorted(files, key=str)),
                query_sql=sql,
                query_sha256=sha256_hex(sql.encode("utf-8")) if sql else None,
                function=function,
                function_version=package_version() if function else None,
                arguments=args,
                arguments_sha256=sha256_hex(canonical_json(args)) if args is not None else None,
                parents=tuple(p.evidence_id for p in parents),
                computed_at=datetime.now(UTC),
                result_sha256=result_sha256(value=value, vector=vector, table_ref=table_ref),
                tool=tool_version(tool),
            ),
        )
    )
