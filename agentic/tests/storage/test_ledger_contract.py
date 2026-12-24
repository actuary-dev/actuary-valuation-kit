"""The evidence ledger's contract on DuckDB and on Postgres (plan sections 5, 8.5 and 12; WP18).

Hand calculation of a chain: the first row of table `t` hashes the canonical JSON array
`[t, 1, thread_id, record_id, payload, node, agent, "0" * 64]`, and row `n` hashes the same
array with `n` and row `n - 1`'s hash in place of the zeros. Both stores must agree on it.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from avk_agents.governance.entitlement import reading_as
from avk_agents.governance.ledger import _TABLES, _Entry
from avk_agents.governance.ledger_store import DuckDBLedger, LedgerStore
from avk_agents.governance.planted import clean_case
from avk_agents.schemas.online import OnlineScore
from avk_agents.schemas.plan import AnswerRecord
from avk_agents.schemas.provenance import (
    EvidenceItem,
    canonical_json,
    seal,
    sha256_hex,
    unsealed_id,
)
from avk_agents.schemas.service import ThreadEvent

from .conftest import POSTGRES, Database

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
Factory = Callable[[], LedgerStore]


@pytest.fixture(params=["duckdb", pytest.param("postgres", marks=POSTGRES)])
def ledgers(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Factory]:
    """Opens ledger instances on one store: each instance has its own connection."""
    opened: list[LedgerStore] = []
    if request.param == "duckdb":

        def duckdb_factory() -> LedgerStore:
            ledger = DuckDBLedger(tmp_path / "ledger.duckdb")
            opened.append(ledger)
            return ledger

        yield duckdb_factory
    else:
        from avk_agents.governance.ledger_postgres import PostgresLedger

        database: Database = request.getfixturevalue("database")

        def postgres_factory() -> LedgerStore:
            ledger = PostgresLedger(database.url, schema=database.schema)
            opened.append(ledger)
            return ledger

        yield postgres_factory
    for ledger in opened:
        ledger.close()


def with_product(item: EvidenceItem, product: str) -> EvidenceItem:
    return seal(
        item.model_copy(update={"filters": {"product": product}, "evidence_id": unsealed_id()})
    )


def derived_from(item: EvidenceItem, *parents: EvidenceItem) -> EvidenceItem:
    provenance = item.provenance.model_copy(
        update={"parents": tuple(p.evidence_id for p in parents)}
    )
    return seal(
        item.model_copy(
            update={"provenance": provenance, "filters": {}, "evidence_id": unsealed_id()}
        )
    )


def answer(answer_id: str, thread_id: str, *cited: str) -> AnswerRecord:
    return AnswerRecord(
        answer_id=answer_id,
        thread_id=thread_id,
        question="What moved the reserve?",
        user_id="demo-analyst",
        status="answered",
        verdict="pass",
        markdown="The reserve rose.",
        draft_sha256="e" * 64,
        evidence_ids=cited,
        appendix=(),
        citations=(),
        approvals=(),
        audit=None,
        created_at=NOW,
    )


def event(thread_id: str, seq: int) -> ThreadEvent:
    return ThreadEvent(seq=seq, thread_id=thread_id, at=NOW, kind="status", message=f"step {seq}")


def online_score(answer_id: str) -> OnlineScore:
    """The online evaluation of one answer (WP20), all checks passed."""
    return OnlineScore(
        answer_id=answer_id,
        released_at=NOW,
        scored_at=NOW,
        status="scored",
        question_class="read_only",
        checks={"numeric_fidelity": True, "privacy": True, "latency": True},
        seconds=1.5,
    )


def fill(ledger: LedgerStore) -> None:
    """One fixed sequence of entries touching every ledger table."""
    case = clean_case()
    items = list(case.evidence.values())
    ledger.record("thread-a", items[:3], node="lookup", agent="aoc")
    ledger.record("thread-b", items[1:], node="lookup", agent="sensitivity")
    ledger.record_passages("thread-a", case.passages.values())
    ledger.record_answer(answer("ans_0001", "thread-a", items[0].evidence_id))
    for seq in (1, 2, 5):
        ledger.record_event("thread-a", event("thread-a", seq))
    ledger.record_event("thread-b", event("thread-b", 1))
    ledger.record_online_score("thread-a", online_score("ans_" + "0" * 20 + "0001"))


def test_entries_round_trip_and_conflicts_are_refused(ledgers: Factory) -> None:
    ledger = ledgers()
    fill(ledger)
    case = clean_case()
    item, other = list(case.evidence.values())[:2]
    assert ledger.get("thread-a", item.evidence_id) == item
    assert set(ledger.items("thread-b")) == set(list(case.evidence)[1:])
    assert ledger.passages("thread-a") == case.passages
    assert [a.answer_id for a in ledger.answers()] == ["ans_0001"]
    assert ledger.answers("thread-b") == ()
    assert [e.seq for e in ledger.events("thread-a", after_seq=1)] == [2, 5]
    score = online_score("ans_" + "0" * 20 + "0001")
    assert ledger.online_scores() == (score,)
    ledger.record_online_score("thread-a", score)  # one score per answer: a retry is a no-op
    assert len(ledger.chain_rows("online_scores")) == 1
    with pytest.raises(ValueError):
        ledger.record_online_score("thread-a", score.model_copy(update={"seconds": 2.0}))
    # A retry of the same item (only computed_at differs) is accepted and stored once.
    retry = item.model_copy(
        update={
            "provenance": item.provenance.model_copy(
                update={"computed_at": item.provenance.computed_at + timedelta(seconds=1)}
            )
        }
    )
    ledger.record("thread-a", [retry])
    assert len(ledger.chain_rows("evidence")) == 3 + 4
    # A batch holding a conflicting item is refused whole.
    with pytest.raises(ValueError):
        ledger.record("thread-c", [other, item.model_copy(update={"label": "Changed"})])
    assert ledger.items("thread-c") == {}
    with pytest.raises(ValueError):
        ledger.record_event("thread-a", event("thread-a", 4))  # sequence must increase
    ledger.record_event("thread-a", event("thread-a", 5))  # a retry of seq 5 is a no-op
    assert ledger.verify_chain()


def test_the_first_row_hash_matches_the_hand_calculation(ledgers: Factory) -> None:
    ledger = ledgers()
    fill(ledger)
    first = ledger.chain_rows("evidence")[0]
    seq, thread_id, key, payload, node, agent, prev_hash, row_hash = first
    assert (seq, thread_id, node, agent, prev_hash) == (1, "thread-a", "lookup", "aoc", "0" * 64)
    expected = sha256_hex(
        canonical_json(["evidence", 1, thread_id, key, payload, node, agent, "0" * 64])
    )
    assert row_hash == expected
    second = ledger.chain_rows("evidence")[1]
    assert second[6] == row_hash  # row 2 links to row 1


def test_concurrent_appends_keep_every_chain_valid(ledgers: Factory) -> None:
    """Two ledger instances (two connections on Postgres), eight threads, every table."""
    first, second = ledgers(), ledgers()
    case = clean_case()
    items = list(case.evidence.values())
    barrier = threading.Barrier(8)

    def work(index: int) -> None:
        ledger = first if index % 2 else second
        thread = f"thread-{index}"
        barrier.wait(10)
        for seq in range(1, 6):
            ledger.record(thread, items[seq % len(items) :], node="lookup", agent=f"a{index}")
            ledger.record_event(thread, event(thread, seq))
        ledger.record_passages(thread, case.passages.values())
        ledger.record_answer(answer(f"ans_{index:04d}", thread, items[0].evidence_id))

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(work, range(8)))
    assert first.verify_chain() and second.verify_chain()
    for table in _TABLES:
        rows = first.chain_rows(table)
        assert [row[0] for row in rows] == list(range(1, len(rows) + 1))
    assert len(first.chain_rows("events")) == 8 * 5
    assert len(first.chain_rows("answers")) == 8
    assert len(first.chain_rows("evidence")) == 8 * len(items)  # each thread holds each item once


@POSTGRES
def test_one_sequence_gives_identical_hashes_in_duckdb_and_postgres(
    database: Database, tmp_path: Path
) -> None:
    from avk_agents.governance.ledger_postgres import PostgresLedger

    with DuckDBLedger(tmp_path / "ledger.duckdb") as duck:
        fill(duck)
        expected = {table: duck.chain_rows(table) for table in _TABLES}
    postgres = PostgresLedger(database.url, schema=database.schema)
    fill(postgres)
    for table in _TABLES:
        assert postgres.chain_rows(table) == expected[table], table
    assert all(expected[table] for table in _TABLES)  # every table took part
    assert postgres.verify_chain()


@POSTGRES
def test_the_ledger_is_append_only_inside_the_database(database: Database) -> None:
    import psycopg

    from avk_agents.governance.ledger_postgres import PostgresLedger
    from avk_agents.storage.postgres import APP_ROLE, connect

    ledger = PostgresLedger(database.url, schema=database.schema)
    fill(ledger)
    refused = (
        "UPDATE {t} SET payload = 'edited'",
        "DELETE FROM {t}",
        "TRUNCATE {t}",
    )
    # The application role holds INSERT and SELECT only.
    with connect(database.url, schema=database.schema, role=APP_ROLE) as app:
        for table in _TABLES:
            for statement in refused:
                with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
                    app.execute(statement.format(t=table))
    # The trigger refuses the owner (here a superuser) as well.
    with connect(database.url, schema=database.schema) as owner:
        for table in _TABLES:
            for statement in refused:
                with pytest.raises(psycopg.errors.InsufficientPrivilege, match="append-only"):
                    owner.execute(statement.format(t=table))
    assert ledger.verify_chain()


@POSTGRES
def test_verification_catches_an_edit_made_around_the_trigger(database: Database) -> None:
    from avk_agents.governance.ledger_postgres import PostgresLedger
    from avk_agents.storage.postgres import connect

    ledger = PostgresLedger(database.url, schema=database.schema)
    fill(ledger)
    assert ledger.verify_chain()
    with connect(database.url, schema=database.schema) as owner, owner.transaction():
        owner.execute("ALTER TABLE evidence DISABLE TRIGGER evidence_append_only")
        owner.execute("UPDATE evidence SET agent = 'edited' WHERE seq = 2")
        owner.execute("ALTER TABLE evidence ENABLE TRIGGER evidence_append_only")
    assert not ledger.verify_chain()


@POSTGRES
def test_answers_are_read_by_entitlement(database: Database) -> None:
    """Row-level security: a reader sees an answer only if it may see all its products."""
    from avk_agents.governance.ledger_postgres import PostgresLedger
    from avk_agents.storage.postgres import APP_ROLE, PRODUCTS_SETTING, connect

    ledger = PostgresLedger(database.url, schema=database.schema)
    base = list(clean_case().evidence.values())
    term = with_product(base[0], "TERM")
    unit = with_product(base[1], "UNIT_LINKED")
    mixed = derived_from(base[2], term, unit)  # draws on both through its parents
    ledger.record("t-term", [term])
    ledger.record("t-unit", [unit])
    ledger.record("t-mixed", [term, unit, mixed])
    ledger.record_answer(answer("ans_term", "t-term", term.evidence_id))
    ledger.record_answer(answer("ans_unit", "t-unit", unit.evidence_id))
    ledger.record_answer(answer("ans_mixed", "t-mixed", mixed.evidence_id))
    ledger.record_answer(answer("ans_none", "t-none"))
    # An answer that stopped for insufficient evidence cites nothing, but its text may report
    # what its thread found: it takes the products of every item recorded for the thread.
    ledger.record_answer(answer("ans_stopped", "t-unit"))

    def visible(products: tuple[str, ...] | None) -> set[str]:
        with reading_as(products):
            return {a.answer_id for a in ledger.answers()}

    everything = {"ans_term", "ans_unit", "ans_mixed", "ans_none", "ans_stopped"}
    assert visible(None) == everything  # the service itself
    assert visible(("TERM", "UNIT_LINKED")) == everything
    assert visible(("TERM",)) == {"ans_term", "ans_none"}
    assert visible(("UNIT_LINKED", "CREDIT_LIFE")) == {"ans_unit", "ans_none", "ans_stopped"}
    assert visible(()) == {"ans_none"}
    with reading_as(("TERM",)):
        assert ledger.answers("t-mixed") == ()
        assert ledger.verify_chain()  # verification always reads the whole chain
    with connect(database.url, schema=database.schema) as owner:
        stored = owner.execute("SELECT record_id, products FROM answers ORDER BY seq").fetchall()
    assert {row["record_id"]: row["products"] for row in stored} == {
        "ans_term": ["TERM"],
        "ans_unit": ["UNIT_LINKED"],
        "ans_mixed": ["TERM", "UNIT_LINKED"],
        "ans_none": [],
        "ans_stopped": ["UNIT_LINKED"],
    }
    # Without the setting, or with an empty one, the application role reads no answer at all.
    with connect(database.url, schema=database.schema, role=APP_ROLE) as app:
        assert app.execute("SELECT count(*) AS n FROM answers").fetchone() == {"n": 0}
        with app.transaction():
            app.execute("SELECT set_config(%s, '', true)", [PRODUCTS_SETTING])
            assert app.execute("SELECT count(*) AS n FROM answers").fetchone() == {"n": 0}
        # Evidence rows: term, unit, then term, unit and mixed again in t-mixed = 5.
        assert app.execute("SELECT count(*) AS n FROM evidence").fetchone() == {"n": 5}


def test_the_file_ledger_ignores_the_reader_scope(tmp_path: Path) -> None:
    """Unchanged behaviour without Postgres: DuckDB has no row-level security."""
    with DuckDBLedger(tmp_path / "ledger.duckdb") as ledger:
        fill(ledger)
        with reading_as(()):
            assert [a.answer_id for a in ledger.answers()] == ["ans_0001"]


def test_the_postgres_tables_follow_the_ledger_tables() -> None:
    """A table added to `ledger._TABLES` gets a table, a trigger and grants with no new code."""
    from avk_agents.governance.ledger_postgres import SCOPED, ddl

    statements = "\n".join(ddl("avk_agents"))
    for table in _TABLES:
        assert f'CREATE TABLE IF NOT EXISTS "avk_agents"."{table}"' in statements
        assert f'"{table}_append_only"' in statements
        assert f'GRANT SELECT, INSERT ON "avk_agents"."{table}" TO "avk_agents_app"' in statements
    assert SCOPED == ("answers",)
    assert statements.count("ENABLE ROW LEVEL SECURITY") == 1


@POSTGRES
def test_a_table_added_to_the_ledger_needs_no_postgres_code(
    postgres_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uuid

    from avk_agents.governance import ledger_postgres
    from avk_agents.governance.ledger_postgres import PostgresLedger
    from avk_agents.governance.ledger_store import _chain
    from avk_agents.storage import bootstrap
    from avk_agents.storage.bootstrap import init_database

    from .conftest import _drop

    tables = (*_TABLES, "annotations")
    monkeypatch.setattr(ledger_postgres, "_TABLES", tables)
    monkeypatch.setattr(bootstrap, "_TABLES", tables)
    schema = f"avk_test_{uuid.uuid4().hex[:12]}"
    try:
        report = init_database(postgres_url, schema=schema)
        assert report.ledger_tables == tables
        ledger = PostgresLedger(postgres_url, schema=schema)
        payload = json.dumps({"note": "useful"}, sort_keys=True)
        entry = _Entry("thread-a", "note-1", payload, None, None)
        ledger._append("annotations", [entry])  # type: ignore[arg-type]
        assert ledger.chain_rows("annotations") == _chain("annotations", None, [entry])  # type: ignore[arg-type]
        assert ledger.verify_chain()
    finally:
        _drop(postgres_url, schema)
