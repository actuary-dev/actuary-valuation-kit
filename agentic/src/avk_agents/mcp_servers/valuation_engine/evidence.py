"""Evidence from stored engine output columns, and the server's evidence cache (plan 5, 6.1).

`column_evidence` reads one aggregate output column of a stored run through the DuckDB catalogue
(single-threaded, explicit ORDER BY, gap G12) and returns a sealed `EvidenceItem` whose
provenance names the run, the source file digest and the exact SQL. The unit and sign of a raw
column follow its name: `*_pp` columns are book ratios; `MCEV_bel*` is `mcev_bel`, other
`MCEV_*` columns `mcev_value`; reserve columns `liability_positive`; anything else
`signed_movement`.

Every item this server returns is kept in `<home>/engine-evidence.sqlite`, keyed by id, so a
later tool (`run_sandboxed_script`) receives evidence ids, never numbers from a model.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.catalog.run_store import RunStore
from avk_agents.schemas.catalog import StoredTable
from avk_agents.schemas.provenance import (
    EvidenceItem,
    InputDigest,
    Provenance,
    Unit,
    result_sha256,
    seal,
    sha256_hex,
    unsealed_id,
)

STEP = "Projection_Step"
SCENARIO = "Scenario"
SERVER = "valuation-engine"
VERSION = "1.0.0"


class EvidenceError(ValueError):
    pass


def tool_name(tool: str) -> str:
    return f"{SERVER}/{tool}@{VERSION}"


def _identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def column_semantics(column: str) -> tuple[Unit, str]:
    lowered = column.lower()
    if lowered.endswith("_pp") or "_pp_" in lowered:
        return "ratio", "book_ratio"
    if column.startswith("MCEV_bel"):
        return "currency", "mcev_bel"
    if column.startswith("MCEV_"):
        return "currency", "mcev_value"
    if "reserve" in lowered:
        return "currency", "liability_positive"
    return "currency", "signed_movement"


def aggregate_table(product: str, case: str) -> str:
    """The stored name of a product's aggregate output for a case (case folder unless Base)."""
    name = f"{product}_{case}_aggregate_output"
    return name if case == "Base" else f"{case}/{name}"


def seriatim_table(product: str, case: str) -> str:
    name = f"{product}_{case}_seriatim_output"
    return name if case == "Base" else f"{case}/{name}"


def _source(run_id: str, table: StoredTable) -> InputDigest:
    return InputDigest(
        logical_name=table.name,
        path=f"runs/{run_id}/original/{table.source}",
        sha256=table.source_sha256,
    )


def column_evidence(
    catalog: Catalog,
    run_id: str,
    table_name: str,
    column: str,
    *,
    step: int | None = None,
    steps: tuple[int, int] | None = None,
    scenario: str | None = None,
    label: str,
    filters: dict[str, str],
    tool: str,
    computed_at: datetime | None = None,
) -> EvidenceItem:
    """One column of a stored table: a scalar at `step`, else a vector over `steps`."""
    store: RunStore = catalog.store
    table = store.table(run_id, table_name)
    if column not in table.columns:
        raise EvidenceError(f"{table.name} has no column {column}")
    if STEP not in table.columns:
        raise EvidenceError(f"{table.name} has no projection steps")
    view = _identifier(table.view)
    where = []
    if scenario is not None:
        if SCENARIO not in table.columns:
            raise EvidenceError(f"{table.name} has no scenarios")
        where.append(f"{_identifier(SCENARIO)} = {_literal(scenario)}")
    unit, sign = column_semantics(column)
    value: float | None = None
    vector: tuple[float | None, ...] | None = None
    if step is not None:
        where.append(f"{_identifier(STEP)} = {_literal(str(step))}")
        sql = f"SELECT {_identifier(column)} FROM {view} WHERE " + " AND ".join(where)
        frame = catalog.query(sql)
        if frame.height != 1:
            raise EvidenceError(f"{table.name}: {frame.height} rows at step {step}")
        raw = frame.item(0, 0)
        value = None if raw is None else float(raw)
    else:
        if steps is not None:
            where.append(
                f"CAST({_identifier(STEP)} AS BIGINT) BETWEEN {int(steps[0])} AND {int(steps[1])}"
            )
        sql = f"SELECT {_identifier(column)} FROM {view}"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += f" ORDER BY CAST({_identifier(STEP)} AS BIGINT)"
        frame = catalog.query(sql)
        vector = tuple(None if v is None or v != v else float(v) for v in frame.to_series(0))
    item = EvidenceItem(
        evidence_id=unsealed_id(),
        label=label,
        measure=column,
        step=step,
        filters=filters,
        unit=unit,
        sign_convention=sign,
        shape="scalar" if step is not None else "vector",
        value=value,
        vector=vector,
        provenance=Provenance(
            run_ids=(run_id,),
            source_files=(_source(run_id, table),),
            query_sql=sql,
            query_sha256=sha256_hex(sql.encode("utf-8")),
            tool=tool_name(tool),
            computed_at=computed_at or datetime.now(UTC),
            result_sha256=result_sha256(value=value, vector=vector),
        ),
    )
    return seal(item)


class EvidenceCache:
    """Every evidence item this server returned, by id (SQLite, append-only)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS items"
                " (evidence_id TEXT PRIMARY KEY, item TEXT NOT NULL)"
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=60.0, isolation_level=None)
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            yield connection
        finally:
            connection.close()

    def put(self, items: Iterable[EvidenceItem]) -> None:
        rows = [[item.evidence_id, item.model_dump_json()] for item in items]
        if rows:
            with self._connect() as connection:
                connection.executemany("INSERT OR IGNORE INTO items VALUES (?, ?)", rows)

    def get(self, evidence_id: str) -> EvidenceItem | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT item FROM items WHERE evidence_id = ?", [evidence_id]
            ).fetchone()
        return None if row is None else EvidenceItem.model_validate_json(row[0])
