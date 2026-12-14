"""The run manifest: how replicas learn about newly stored runs (WP22; plan sections 6.1 and 12).

With object storage and `AVK_AGENTS_DATABASE_URL` both set, the writer of a run adds one row
here after the run's commit marker is in the bucket, and notifies the channel
`<schema>_run_manifest` with the run id in the same transaction. Every replica's catalogue
listens on that channel and refreshes its mirror (`catalog.refresh`); the table is also the
list a replica reads on start and after a missed notification. A row is never changed: the
application role may only `SELECT` and `INSERT` it, and an existing run id is left as it is.

Each row records the SHA-256 of the run's metadata objects (`run_ref.json`, `files.json`,
`lineage.json`), so a replica can check what it downloads against an independent record
before the data files are checked against `files.json`. psycopg is imported inside functions.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from typing import Any

from .postgres import APP_ROLE, SCHEMA, connect, ensure_ready, identifier, pooled

TABLE = "run_manifest"


def channel(schema: str = SCHEMA) -> str:
    return f"{schema}_{TABLE}"


def ddl(schema: str = SCHEMA) -> list[str]:
    """Idempotent statements creating the manifest table and its grants in `schema`."""
    s, role, table = identifier(schema), identifier(APP_ROLE), identifier(TABLE)
    return [
        f"""CREATE TABLE IF NOT EXISTS {s}.{table} (
            seq BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
            run_id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            objects JSONB NOT NULL,
            committed_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )""",
        f"REVOKE ALL ON {s}.{table} FROM {role}",
        f"GRANT SELECT, INSERT ON {s}.{table} TO {role}",
    ]


class RunManifest:
    """The manifest table of one database and schema."""

    def __init__(self, url: str, schema: str = SCHEMA) -> None:
        self.url = url
        self.schema = schema
        self.channel = channel(schema)

    def __repr__(self) -> str:  # never the URL: it may carry a password
        return f"RunManifest(schema={self.schema!r})"

    def _ready(self) -> None:
        ensure_ready(self.url, self.schema, (TABLE,))

    def announce(self, run_id: str, kind: str, objects: Mapping[str, str]) -> bool:
        """Record a committed run and notify listeners; False when it was recorded already."""
        self._ready()
        with pooled(self.url, self.schema) as db, db.transaction():
            row = db.execute(
                f"INSERT INTO {identifier(TABLE)} (run_id, kind, objects) VALUES (%s, %s, %s) "
                "ON CONFLICT (run_id) DO NOTHING RETURNING seq",
                [run_id, kind, json.dumps(dict(sorted(objects.items())))],
            ).fetchone()
            if row is not None:
                db.execute("SELECT pg_notify(%s, %s)", [self.channel, run_id])
        return row is not None

    def run_ids(self) -> list[str]:
        """Every recorded run, in the order they were committed."""
        self._ready()
        with pooled(self.url, self.schema) as db:
            rows = db.execute(f"SELECT run_id FROM {identifier(TABLE)} ORDER BY seq").fetchall()
        return [str(row["run_id"]) for row in rows]

    def objects(self, run_id: str) -> dict[str, str] | None:
        """The recorded metadata digests of a run, or None when it is not recorded."""
        self._ready()
        with pooled(self.url, self.schema) as db:
            row = db.execute(
                f"SELECT objects FROM {identifier(TABLE)} WHERE run_id = %s", [run_id]
            ).fetchone()
        if row is None:
            return None
        value: Any = row["objects"]
        parsed = json.loads(value) if isinstance(value, str) else value
        return {str(k): str(v) for k, v in parsed.items()}


class Listener:
    """A held `LISTEN` connection on the manifest channel (no notification is lost between two
    waits). It connects as the URL's own user: listening needs no table privilege."""

    def __init__(self, manifest: RunManifest) -> None:
        self.manifest = manifest
        self._db: Any = None

    def wait(self, timeout: float, stop: threading.Event | None = None) -> list[str] | None:
        """Announced run ids within `timeout` ([] when none); None after a connection failure."""
        import psycopg

        try:
            if self._db is None:
                self._db = connect(self.manifest.url)
                self._db.execute(f"LISTEN {identifier(self.manifest.channel)}")
            received: list[str] = []
            remaining = timeout
            while remaining > 0 and not received and not (stop and stop.is_set()):
                step = min(remaining, 2.0)
                received += [note.payload for note in self._db.notifies(timeout=step)]
                remaining -= step
            return received
        except psycopg.Error:
            self.close()
            return None

    def close(self) -> None:
        if self._db is not None:
            try:
                self._db.close()
            finally:
                self._db = None
