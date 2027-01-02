"""The DuckDB catalogue over the run store (plan sections 6.2 and 12).

`catalog.duckdb` holds metadata tables about every stored run and one view per stored table,
named `r_<16 hex>__<table>`, over the run's immutable Parquet file. The catalogue is derived
data: `rebuild` recreates it from the run store at any time.

Reads go through `connect_readonly`, which opens the file read-only with one thread, allows
exactly the stored Parquet files, then disables all other file and network access and locks
the configuration, so a query can neither write (COPY is refused) nor reach another file.

With object storage (WP22; plan section 12, "DuckDB per MCP replica over a read-only Parquet
mirror; refreshed on ingest") each replica's catalogue covers its own mirror. `ensure` fetches
and registers a run committed elsewhere before a tool answers about it, and `refresh` mirrors
and registers every newly committed run (on a manifest notification, `catalog.refresh`).
Without a bucket both do nothing.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from typing import Any

import duckdb
import polars as pl

from avk_agents.catalog.run_store import RunStore
from avk_agents.schemas.provenance import RunRef, SavedRunRef

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id VARCHAR PRIMARY KEY,
    kind VARCHAR NOT NULL,            -- engine_run or saved_reference
    run_type VARCHAR NOT NULL,
    products VARCHAR[] NOT NULL,
    status VARCHAR NOT NULL,          -- completed, failed or saved
    valuation_date DATE,
    engine_version VARCHAR,
    engine_build VARCHAR,
    engine_commit VARCHAR,
    created_at TIMESTAMPTZ,
    purpose VARCHAR,
    source VARCHAR,                   -- saved references: repository-relative folder
    mode VARCHAR,                     -- saved references: demo mode
    ref_json VARCHAR NOT NULL
);
CREATE TABLE IF NOT EXISTS run_inputs (
    run_id VARCHAR, logical_name VARCHAR, path VARCHAR, sha256 VARCHAR
);
CREATE TABLE IF NOT EXISTS run_parents (run_id VARCHAR, parent_run_id VARCHAR);
CREATE TABLE IF NOT EXISTS run_kernels (run_id VARCHAR, product VARCHAR, identity VARCHAR);
CREATE TABLE IF NOT EXISTS run_files (run_id VARCHAR, path VARCHAR, sha256 VARCHAR, bytes BIGINT);
CREATE TABLE IF NOT EXISTS run_tables (
    run_id VARCHAR, name VARCHAR, view VARCHAR, parquet VARCHAR, parquet_sha256 VARCHAR,
    source VARCHAR, source_sha256 VARCHAR, rows BIGINT
);
CREATE TABLE IF NOT EXISTS run_columns (
    run_id VARCHAR, table_name VARCHAR, position INTEGER, column_name VARCHAR,
    tolerance_class VARCHAR
);
"""
log = logging.getLogger(__name__)
METADATA = (
    "run_columns",
    "run_tables",
    "run_files",
    "run_kernels",
    "run_parents",
    "run_inputs",
    "runs",
)


class CatalogError(RuntimeError):
    pass


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _quote_literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


# DuckDB shares one database instance between the connections a process holds on a file, and
# `allowed_paths`, `enable_external_access` and `lock_configuration` are settings of that
# instance: a second reader opened while the first is locked could not set its allow-list, and
# a writer cannot open the file while a reader holds it read-only. Connections to a catalogue
# are therefore taken one at a time per process (servers called in parallel, WP8 wiring).
_CONNECTIONS = RLock()


class Catalog:
    def __init__(self, store: RunStore) -> None:
        self.store = store
        self.path = store.catalog_path
        self._known: set[str] = set()  # runs confirmed registered (WP22 `ensure`)

    # Mirror refresh (WP22) -------------------------------------------------------------------

    def registered(self) -> set[str]:
        """The run ids the catalogue holds."""
        if not self.path.is_file():
            return set()
        with self._writer() as connection:
            rows = connection.execute("SELECT run_id FROM runs").fetchall()
        return {str(row[0]) for row in rows}

    def ensure(self, run_id: str) -> None:
        """Register a run committed by another replica before answering about it.

        Fetches it (verified) into the mirror when needed. Without a bucket it does nothing:
        a local store registers every run it ingests."""
        if self.store.remote is None:
            return
        if run_id in self._known and self.path.is_file():
            return
        if not self.path.is_file():
            self._known.clear()  # the mirror was deleted: every run is fetched again
        if self.path.is_file() and run_id in self.registered():
            self._known.add(run_id)
            return
        if self.store.exists(run_id):
            self.register(run_id)
            self._known.add(run_id)

    def refresh(self) -> list[str]:
        """Mirror every newly committed run and register what the catalogue lacks; the runs
        registered. A run that fails verification is logged and left out."""
        if self.store.remote is None:
            return []
        self.store.sync()
        held = self.registered()
        added = []
        for run_id in self.store.run_ids():
            if run_id in held:
                continue
            try:
                self.register(run_id)
            except CatalogError as error:
                log.warning("run %s is not catalogued: %s", run_id, error)
                continue
            added.append(run_id)
        self._known |= held | set(added)
        return added

    # Writing (one writer at a time; DuckDB locks the file) ---------------------------------

    @contextmanager
    def _writer(self) -> Iterator[duckdb.DuckDBPyConnection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _CONNECTIONS:
            connection = duckdb.connect(str(self.path), config={"threads": 1})
            try:
                connection.execute(SCHEMA)
                yield connection
            finally:
                connection.close()

    def register(self, run_id: str) -> None:
        """(Re)write the metadata and views of one stored run, in one transaction."""
        with self._writer() as connection:
            connection.execute("BEGIN TRANSACTION")
            try:
                self._register(connection, run_id)
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def forget(self, run_id: str) -> None:
        """Take a run out of the catalogue; its files stay where they are."""
        with self._writer() as connection:
            self._clear(connection, run_id)

    def rebuild(self) -> None:
        """Recreate the catalogue from the run store."""
        self._known.clear()
        self.path.unlink(missing_ok=True)
        Path(str(self.path) + ".wal").unlink(missing_ok=True)
        for run_id in self.store.run_ids():
            self.register(run_id)

    def _register(self, connection: duckdb.DuckDBPyConnection, run_id: str) -> None:
        problems = self.store.verify(run_id)
        if problems:
            raise CatalogError(f"run {run_id} failed verification: {problems}")
        ref = self.store.ref(run_id)
        stored = self.store.files(run_id)
        self._clear(connection, run_id)
        if isinstance(ref, RunRef):
            connection.execute(
                "INSERT INTO runs VALUES "
                "(?, 'engine_run', ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)",
                [
                    run_id,
                    ref.run_type,
                    list(ref.products),
                    ref.status,
                    ref.valuation_date,
                    ref.engine_version,
                    ref.engine_build,
                    ref.engine_commit,
                    ref.created_at,
                    ref.purpose,
                    ref.model_dump_json(),
                ],
            )
            inputs = [[run_id, i.logical_name, i.path, i.sha256] for i in ref.inputs]
            parents = [[run_id, parent] for parent in ref.parent_run_ids]
            kernels = [[run_id, p, k] for p, k in sorted(ref.kernel_identities.items())]
        else:
            assert isinstance(ref, SavedRunRef)
            connection.execute(
                "INSERT INTO runs VALUES (?, 'saved_reference', ?, ?, 'saved', NULL, NULL, NULL,"
                " NULL, NULL, ?, ?, ?, ?)",
                [
                    run_id,
                    ref.run_type,
                    list(ref.products),
                    ref.reference,
                    ref.source,
                    ref.mode,
                    ref.model_dump_json(),
                ],
            )
            inputs, parents, kernels = [], [], []
        if inputs:
            connection.executemany("INSERT INTO run_inputs VALUES (?, ?, ?, ?)", inputs)
        if parents:
            connection.executemany("INSERT INTO run_parents VALUES (?, ?)", parents)
        if kernels:
            connection.executemany("INSERT INTO run_kernels VALUES (?, ?, ?)", kernels)
        if stored.files:
            connection.executemany(
                "INSERT INTO run_files VALUES (?, ?, ?, ?)",
                [[run_id, f.path, f.sha256, f.bytes] for f in stored.files],
            )
        folder = self.store.run_dir(run_id)
        for table in stored.tables:
            connection.execute(
                "INSERT INTO run_tables VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    run_id,
                    table.name,
                    table.view,
                    table.parquet,
                    table.parquet_sha256,
                    table.source,
                    table.source_sha256,
                    table.rows,
                ],
            )
            connection.executemany(
                "INSERT INTO run_columns VALUES (?, ?, ?, ?, ?)",
                [
                    [run_id, table.name, position, column, table.classes[column]]
                    for position, column in enumerate(table.columns)
                ],
            )
            parquet = (folder / table.parquet).as_posix()
            connection.execute(
                f"CREATE VIEW {_quote_identifier(table.view)} AS "
                f"SELECT * FROM read_parquet({_quote_literal(parquet)})"
            )

    def _clear(self, connection: duckdb.DuckDBPyConnection, run_id: str) -> None:
        for name in METADATA:
            connection.execute(f"DELETE FROM {name} WHERE run_id = ?", [run_id])
        for view in self._views(connection, run_id):
            connection.execute(f"DROP VIEW IF EXISTS {_quote_identifier(view)}")

    @staticmethod
    def _views(connection: duckdb.DuckDBPyConnection, run_id: str) -> list[str]:
        prefix = f"r_{run_id.removeprefix('run_')}__"
        rows = connection.execute(
            "SELECT view_name FROM duckdb_views() WHERE NOT internal AND starts_with(view_name, ?)",
            [prefix],
        ).fetchall()
        return [row[0] for row in rows]

    # Reading -------------------------------------------------------------------------------

    def allowed_paths(self) -> list[str]:
        """Every stored Parquet file: the only files a read-only connection may open."""
        paths: list[str] = []
        for run_id in self.store.run_ids():
            folder = self.store.run_dir(run_id)
            paths.extend((folder / t.parquet).as_posix() for t in self.store.files(run_id).tables)
        return paths

    @contextmanager
    def connect_readonly(self) -> Iterator[duckdb.DuckDBPyConnection]:
        if not self.path.is_file():
            raise CatalogError("the catalogue has not been built")
        with _CONNECTIONS:
            connection = duckdb.connect(str(self.path), read_only=True, config={"threads": 1})
            try:
                # Order matters: the allow-list is fixed before external access is disabled,
                # and the configuration is locked last so a query cannot widen it.
                paths = ", ".join(_quote_literal(path) for path in self.allowed_paths())
                connection.execute(f"SET allowed_paths = [{paths}]")
                connection.execute("SET enable_external_access = false")
                connection.execute("SET lock_configuration = true")
                yield connection
            finally:
                connection.close()

    def query(self, sql: str, parameters: Sequence[Any] = ()) -> pl.DataFrame:
        """Run one read-only statement and return its rows.

        Results feed evidence hashes, so a statement returning more than one row must state
        its order: a statement without ORDER BY is refused unless it returns one row.
        """
        with self.connect_readonly() as connection:
            frame: pl.DataFrame = connection.sql(sql, params=list(parameters)).pl()
        if frame.height > 1 and "order by" not in " ".join(sql.lower().split()):
            raise CatalogError("a query returning several rows needs ORDER BY")
        return frame

    def view(self, run_id: str, table: str) -> str:
        """The view name of a stored table, e.g. view(run, "IFRS17_rollforward")."""
        return self.store.table(run_id, table).view
