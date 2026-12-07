"""What the run store keeps for each ingested run (files.json beside run_ref.json)."""

from __future__ import annotations

from typing import Literal

from .provenance import Frozen, RunId, Sha256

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


class RunFiles(Frozen):
    run_id: RunId
    kind: Literal["engine_run", "saved_reference"]
    files: tuple[StoredFile, ...]
    tables: tuple[StoredTable, ...]
