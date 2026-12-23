"""Selecting the backend, `avk-agents db init` and `db copy` (plan section 12; WP18).

The checks without a database always run: the URL selects nothing when unset, its password is
never shown, and the default install never imports psycopg. The rest need Postgres.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from avk_agents.config import Settings
from avk_agents.governance.ledger import _TABLES
from avk_agents.governance.ledger_store import DuckDBLedger, open_ledger
from avk_agents.jobs.decisions import DecisionBook
from avk_agents.jobs.queue import JobQueue, open_queue
from avk_agents.jobs.worker import child_environment
from avk_agents.schemas.decisions import DecisionScope
from avk_agents.service import cli
from avk_agents.storage.postgres import describe, loop_factory, uvicorn_loop

from .conftest import POSTGRES, Database
from .test_ledger_contract import answer, derived_from, event, fill, with_product
from .test_queue_contract import OTHER, SPEC, submit

URL = "postgresql://avk:s3cr3t-value@db.internal:6543/avk?sslmode=require"


# Without a database ---------------------------------------------------------------------------


def test_the_url_is_shown_only_as_set_or_not_set() -> None:
    assert describe(None) == "not set" and describe("") == "not set"
    assert describe(URL) == "postgresql://avk@db.internal:6543/avk (password set)"
    assert describe("postgresql://avk@localhost/avk") == (
        "postgresql://avk@localhost:5432/avk (password not set)"
    )
    conninfo = "host=db port=5433 dbname=avk user=avk password='s3cr3t-value'"
    assert describe(conninfo) == "postgresql://avk@db:5433/avk (password set)"
    settings = replace(Settings.from_env(), database_url=URL)
    assert "s3cr3t" not in repr(settings) and "database_url" not in repr(settings)


def test_unset_keeps_the_file_stores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings.from_env(home=tmp_path / "home")
    assert settings.database_url is None
    with open_ledger(settings) as ledger:
        assert isinstance(ledger, DuckDBLedger)
    assert type(open_queue(settings)) is JobQueue
    monkeypatch.setenv("AVK_AGENTS_DATABASE_URL", "  ")
    assert Settings.from_env(home=tmp_path / "home").database_url is None  # blank is unset
    monkeypatch.setenv("AVK_AGENTS_DATABASE_URL", URL)
    assert Settings.from_env(home=tmp_path / "home").database_url == URL


def test_the_engine_child_follows_its_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AVK_AGENTS_DATABASE_URL", URL)  # a stray variable in the parent
    files = Settings.from_env(home=tmp_path)
    files = replace(files, database_url=None)
    assert "AVK_AGENTS_DATABASE_URL" not in child_environment(files)
    postgres = replace(files, database_url=URL)
    assert child_environment(postgres)["AVK_AGENTS_DATABASE_URL"] == URL


def test_windows_needs_the_selector_loop_only_for_postgres() -> None:
    windows = sys.platform == "win32"
    assert (loop_factory(URL) is not None) == windows and loop_factory(None) is None
    assert uvicorn_loop(None) == "auto"
    assert uvicorn_loop(URL) == ("asyncio:SelectorEventLoop" if windows else "auto")


def test_the_default_install_never_imports_psycopg() -> None:
    script = (
        "import sys\n"
        "import avk_agents.service.app, avk_agents.service.cli, avk_agents.jobs.worker\n"
        "import avk_agents.governance.ledger_store, avk_agents.agents.checkpoint\n"
        "import avk_agents.mcp_servers.valuation_engine.service\n"
        "drivers = ('psycopg', 'psycopg_pool', 'psycopg_binary')\n"
        "print(sorted(m for m in sys.modules if m.split('.')[0] in drivers\n"
        "    or m.startswith('langgraph.checkpoint.postgres')))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True, timeout=300
    )
    assert result.stdout.strip() == "[]"


def test_db_commands_need_the_url(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["db", "init"]) == 2
    assert "AVK_AGENTS_DATABASE_URL is not set" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["db", "copy", "--help"])
    shown = capsys.readouterr().out
    assert "Checkpoints stay behind" in shown and "--from-home" in shown


# With a database ------------------------------------------------------------------------------


def workspace(home: Path) -> Settings:
    """A file workspace with a ledger touching every table, answers by product and jobs."""
    settings = Settings.from_env(home=home).ensure()
    with DuckDBLedger(settings.ledger_db) as ledger:
        fill(ledger)
        items = list(ledger.items("thread-a").values())
        term = with_product(items[0], "TERM")
        unit = with_product(items[1], "UNIT_LINKED")
        ledger.record("thread-p", [term, unit, derived_from(items[2], term, unit)])
        ledger.record_answer(answer("ans_mixed", "thread-p"))  # TERM and UNIT_LINKED
        ledger.record("thread-t", [term])
        ledger.record_answer(answer("ans_term", "thread-t", term.evidence_id))
    queue = JobQueue(settings.jobs_db)
    done, _ = submit(queue)
    queue.set_state(done.job_id, "completed")
    submit(queue, OTHER)  # still queued: reported as active
    queue.record_request("r" * 64, "submit_run", SPEC, "alice")
    book = DecisionBook(queue, settings)
    decided = datetime.now(UTC)
    receipt = book.issue(
        permission="compute",
        decision="approve",
        decided_by="ruth",
        role="reviewer",
        requester="alice",
        decided_at=decided,
        scope=DecisionScope(
            submit_tool="submit_run",
            request_sha256="e" * 64,
            spec_sha256=SPEC,
            run_ids=("run_0123456789abcdef",),
        ),
    )
    book.record(receipt)
    book.use(done.job_id, receipt.decision_id, decided)
    return settings


def test_a_workspace_older_than_the_decision_tables_is_read(tmp_path: Path) -> None:
    from avk_agents.storage.copy import _rows

    source = workspace(tmp_path / "home")
    with sqlite3.connect(source.jobs_db) as db:
        assert len(_rows(db, "decisions")[1]) == 1 and len(_rows(db, "jobs")[1]) == 2
        db.execute("DROP TABLE decisions")
        assert _rows(db, "decisions") == ([], [])


@POSTGRES
def test_copy_moves_a_workspace_and_verifies_it(database: Database, tmp_path: Path) -> None:
    from avk_agents.governance.entitlement import reading_as
    from avk_agents.governance.ledger_postgres import PostgresLedger
    from avk_agents.jobs.queue_postgres import PostgresJobQueue
    from avk_agents.storage.copy import CopyRefused, copy_workspace

    source = workspace(tmp_path / "home")
    report = copy_workspace(source.ledger_db, source.jobs_db, database.url, schema=database.schema)
    assert report.chains_verified and report.hashes_identical and report.jobs_present
    with DuckDBLedger(source.ledger_db) as duck:
        counts = {table: len(duck.chain_rows(table)) for table in _TABLES}
    assert {c.table: (c.source_rows, c.copied) for c in report.ledger} == {
        table: (counts[table], counts[table]) for table in _TABLES
    }
    assert {c.table: c.copied for c in report.jobs} == {
        "jobs": 2,
        "job_runs": 4,
        "requests": 1,
        "approval_records": 0,
        "decisions": 1,
        "decision_runs": 1,
        "decision_uses": 1,
    }
    assert report.active_jobs == (submit_id(OTHER),)
    assert report.database.endswith("(password set)")

    target = PostgresLedger(database.url, schema=database.schema)
    with reading_as(("TERM",)):  # the copied answers are scoped like appended ones
        assert {a.answer_id for a in target.answers()} == {"ans_0001", "ans_term"}
    queue = PostgresJobQueue(database.url, schema=database.schema)
    assert [j.state for j in queue.list_jobs()] == ["queued", "completed"]
    assert queue.claim_next() is not None  # the copied queue works as a queue

    again = copy_workspace(source.ledger_db, source.jobs_db, database.url, schema=database.schema)
    assert all(c.copied == 0 and c.already_present == c.source_rows for c in again.ledger)
    assert all(c.copied == 0 for c in again.jobs) and again.hashes_identical

    # A workspace whose chain differs from the one in Postgres is refused, not merged.
    other = Settings.from_env(home=tmp_path / "other").ensure()
    with DuckDBLedger(other.ledger_db) as ledger:
        ledger.record_event("thread-z", event("thread-z", 1))
    with pytest.raises(CopyRefused, match="not a prefix"):
        copy_workspace(other.ledger_db, other.jobs_db, database.url, schema=database.schema)


def submit_id(spec: str) -> str:
    from avk_agents.jobs.queue import job_id_for

    return job_id_for(spec, 1)


@POSTGRES
def test_copy_refuses_a_tampered_workspace(database: Database, tmp_path: Path) -> None:
    import duckdb

    from avk_agents.storage.copy import CopyRefused, copy_workspace

    source = workspace(tmp_path / "home")
    with duckdb.connect(str(source.ledger_db)) as editor:
        editor.execute("UPDATE evidence SET payload = 'edited' WHERE seq = 1")
    with pytest.raises(CopyRefused, match="fails its hash chain"):
        copy_workspace(source.ledger_db, source.jobs_db, database.url, schema=database.schema)


@POSTGRES
def test_db_init_and_copy_from_the_command_line(
    default_schema: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    password = default_schema.url.split("@")[0].rsplit(":", 1)[-1]
    assert cli.main(["db", "init"]) == 0
    assert cli.main(["db", "init"]) == 0  # idempotent
    shown = capsys.readouterr().out
    first = json.loads(shown[: shown.index("}\n{") + 1])
    assert first["schema"] == "avk_agents" and first["checkpoints"] == "ready"
    assert first["ledger_tables"] == list(_TABLES)
    source = workspace(tmp_path / "home")
    assert cli.main(["db", "copy", "--from-home", str(source.home)]) == 0
    copied = json.loads(capsys.readouterr().out)
    assert copied["chains_verified"] and copied["hashes_identical"] and copied["jobs_present"]
    assert copied["checkpoints"].startswith("not copied")
    assert password not in shown and password not in json.dumps(copied)
