"""What the run store keeps for each ingested run (files.json beside run_ref.json)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import field_validator

from avk_agents.schemas.names import column_name

from .provenance import Frozen, InputDigest, RunId, Sha256

ToleranceClassName = Literal["identifier", "text", "list", "rate", "decrement", "value"]


class StoredFile(Frozen):
    """A file copied byte for byte from the run's output folder (or the saved reference)."""

    path: str  # relative to the run's "original" folder, POSIX separators
    sha256: Sha256
    bytes: int


class StoredTable(Frozen):
    """A tabular output converted to Parquet, with the tolerance class of every column."""

    name: str  # relative path without suffix, e.g. "Opening/TERM_Base_aggregate_output"
    source: str  # the StoredFile path it was converted from
    source_sha256: Sha256
    parquet: str  # relative to the run folder, e.g. "tables/IFRS17_rollforward.parquet"
    parquet_sha256: Sha256
    rows: int
    columns: tuple[str, ...]  # in writer order
    classes: dict[str, ToleranceClassName]
    view: str  # DuckDB view name, r_<16 hex>__<sanitised name>

    @field_validator("columns", "classes", mode="before")
    @classmethod
    def current_names(cls, value: Any) -> Any:
        """Runs catalogued before result columns were in capitals read under today's names."""
        if isinstance(value, dict):
            return {column_name(name): item for name, item in value.items()}
        return tuple(column_name(name) for name in value)


def table_source(run_id: str, table: StoredTable) -> InputDigest:
    return InputDigest(
        logical_name=table.name, path=f"runs/{run_id}/{table.parquet}", sha256=table.parquet_sha256
    )


class RunFiles(Frozen):
    run_id: RunId
    kind: Literal["engine_run", "saved_reference"]
    files: tuple[StoredFile, ...]
    tables: tuple[StoredTable, ...]
