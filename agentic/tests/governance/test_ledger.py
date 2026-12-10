"""Plan §5 and §8.5 ledger contract and tamper detection."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import pytest

from avk_agents.governance.ledger import EvidenceLedger, InMemoryLedger
from avk_agents.governance.ledger_store import DuckDBLedger
from avk_agents.governance.planted import clean_case
from avk_agents.schemas.service import ThreadEvent


@pytest.fixture(params=["memory", "duckdb"])
def ledger(request: pytest.FixtureRequest, tmp_path: Path) -> EvidenceLedger:
    if request.param == "memory":
        return InMemoryLedger()
    store = DuckDBLedger(tmp_path / "ledger.duckdb")
    request.addfinalizer(store.close)
    return store


def test_content_addressing_is_global_and_batches_are_atomic(ledger: EvidenceLedger) -> None:
    case = clean_case()
    item, other = list(case.evidence.values())[:2]
    ledger.record("thread-a", [item])
    retry = item.model_copy(
        update={
            "provenance": item.provenance.model_copy(
                update={"computed_at": item.provenance.computed_at + timedelta(seconds=1)}
            )
        }
    )
    ledger.record("thread-a", [retry])
    conflict = item.model_copy(update={"label": "Changed label"})
    with pytest.raises(ValueError):
        ledger.record("thread-b", [other, conflict])
    assert ledger.items("thread-b") == {}
    assert ledger.get("thread-a", item.evidence_id) == item
    copy = ledger.get("thread-a", item.evidence_id)
    assert copy is not None
    copy.filters["changed"] = "outside the ledger"
    assert ledger.get("thread-a", item.evidence_id) == item


def test_event_sequence_and_retry(ledger: EvidenceLedger) -> None:
    event = ThreadEvent(
        seq=1, thread_id="thread", at=datetime.now(UTC), kind="status", message="Ready"
    )
    ledger.record_event("thread", event)
    later = event.model_copy(update={"seq": 3})
    ledger.record_event("thread", later)
    ledger.record_event("thread", event)
    with pytest.raises(ValueError):
        ledger.record_event("thread", event.model_copy(update={"seq": 2}))
    assert ledger.events("thread", after_seq=1) == (later,)


@pytest.mark.integration
@pytest.mark.parametrize("field", ["payload", "agent"])
def test_duckdb_threads_and_external_edit(tmp_path: Path, field: str) -> None:
    path = tmp_path / "ledger.duckdb"
    case = clean_case()
    with DuckDBLedger(path) as store:
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(
                pool.map(
                    lambda i: store.record(
                        f"thread-{i}", case.evidence.values(), node="lookup", agent="aoc"
                    ),
                    range(12),
                )
            )
        assert store.verify_chain()
        with duckdb.connect(str(path)) as editor:
            editor.execute(f"UPDATE evidence SET {field} = 'edited' WHERE seq = 1")
        assert not store.verify_chain()
    with DuckDBLedger(path) as reopened:
        assert not reopened.verify_chain()
