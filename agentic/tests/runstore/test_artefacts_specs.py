"""Derived artefacts and run specs on object storage (WP22; plan sections 6.1 and 12, G-5).

The same write-once rules as runs: content first, the marker last, create-only puts, and every
fetch checked (an artefact against its content-addressed id and digest, a run file against the
digest its job was queued with). Replicas are stores over one bucket with their own roots.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import obstore
import pytest

from avk_agents.catalog.artefacts import ArtefactError, ArtefactStore
from avk_agents.catalog.object_store import ARTEFACTS
from avk_agents.catalog.run_specs import RunSpecError, RunSpecStore, ensure_inputs
from avk_agents.catalog.run_store import RunStore
from avk_agents.config import Settings
from avk_agents.jobs.decisions import DecisionBook
from avk_agents.jobs.queue import JobQueue, RunRow
from avk_agents.jobs.worker import EngineWorker
from avk_agents.schemas.decisions import DecisionScope
from avk_agents.schemas.engine import ArtefactRef
from avk_agents.schemas.provenance import sha256_hex

from .conftest import FAKE_BUILD, Backend

CURVE = b"Maturity,Rate\n1,0.0300\n2,0.0310\n"  # an invented shocked curve
RUN_ID = "run_" + "1" * 16


def put_curve(store: ArtefactStore) -> ArtefactRef:
    return store.put(
        CURVE,
        kind="curve",
        logical_name="interest_rates",
        product="TERM",
        file_name="curve.csv",
        rows=2,
        transform="avk_agents.transforms.derive_shocked_curve",
        transform_version="1.0.0",
        inputs={"interest_rates": "a" * 64},
        parameters={"shift_bp": 10},
    )


def test_an_artefact_stored_on_one_replica_is_verified_on_another(
    bucket_backend: Backend, tmp_path: Path
) -> None:
    bucket = bucket_backend.bucket
    assert bucket is not None
    a, b = ArtefactStore(tmp_path / "a", bucket), ArtefactStore(tmp_path / "b", bucket)
    ref = put_curve(a)
    assert bucket.exists(f"{ARTEFACTS}/{ref.artefact_id}/artefact.json")
    assert put_curve(a) == ref  # the same derivation again: the same id, nothing written
    assert b.exists(ref.artefact_id) and b.get(ref.artefact_id) == ref
    assert b.path(ref.artefact_id).read_bytes() == CURVE
    assert [r.artefact_id for r in ArtefactStore(tmp_path / "c", bucket).list("TERM")] == [
        ref.artefact_id
    ]
    # The first approval recorded in the bucket stands for every replica (G-5).
    assert a.approve(ref.artefact_id, by="reviewer-1", role="reviewer").approved_by == "reviewer-1"
    assert b.approve(ref.artefact_id, by="reviewer-2", role="reviewer").approved_by == "reviewer-1"
    assert ArtefactStore(tmp_path / "d", bucket).get(ref.artefact_id).approval == "approved"


def test_a_changed_artefact_in_the_bucket_is_refused(
    bucket_backend: Backend, tmp_path: Path
) -> None:
    bucket = bucket_backend.bucket
    assert bucket is not None
    ref = put_curve(ArtefactStore(tmp_path / "a", bucket))
    obstore.put(bucket.store, f"{ARTEFACTS}/{ref.artefact_id}/curve.csv", b"Maturity,Rate\n")
    reader = ArtefactStore(tmp_path / "b", bucket)
    with pytest.raises(ArtefactError, match="failed verification"):
        reader.get(ref.artefact_id)
    assert not reader.exists(ref.artefact_id)  # never visible
    # A marker whose body no longer hashes to its id is refused before any download.
    forged = ref.model_copy(update={"rows": 3}).model_dump_json()
    obstore.put(bucket.store, f"{ARTEFACTS}/{ref.artefact_id}/artefact.json", forged.encode())
    with pytest.raises(ArtefactError, match="does not match its id"):
        ArtefactStore(tmp_path / "c", bucket).get(ref.artefact_id)


def test_signed_artefact_receipts_and_legacy_approval_mirror(
    bucket_backend: Backend, tmp_path: Path
) -> None:
    bucket = bucket_backend.bucket
    assert bucket is not None
    a, b = ArtefactStore(tmp_path / "first", bucket), ArtefactStore(tmp_path / "second", bucket)
    ref = put_curve(a)
    aid = ref.artefact_id
    a.approve(aid, by="legacy reviewer", role="reviewer")
    legacy = b.get(aid)
    assert legacy.approval == "approved" and legacy.approved_by == "legacy reviewer"
    assert not legacy.basis_approved and not legacy.decision_ids
    settings = Settings.from_env(home=tmp_path)
    book = DecisionBook(JobQueue(settings.jobs_db), settings)
    scope = DecisionScope(
        submit_tool="submit_run",
        request_sha256="a" * 64,
        spec_sha256="b" * 64,
        run_ids=(RUN_ID,),
        products=("TERM",),
        artefacts={aid: ref.sha256},
    )
    compute = book.issue(
        permission="compute",
        decision="approve",
        decided_by="one",
        requester="researcher",
        role="reviewer",
        decided_at=datetime.now(UTC),
        scope=scope,
    )
    basis = book.issue(
        permission="basis",
        decision="approve",
        decided_by="two",
        requester="researcher",
        role="reviewer",
        decided_at=datetime.now(UTC),
        scope=scope,
        linked=(compute.decision_id,),
    )
    a.record_decision(aid, compute)
    b.record_decision(aid, basis)
    fresh = ArtefactStore(tmp_path / "fresh", bucket)
    assert fresh.get(aid).basis_approved
    assert fresh.get(aid).approved_by == "legacy reviewer"
    assert fresh.approvals(aid) == tuple(sorted((compute, basis), key=lambda r: r.decision_id))
    # A changed receipt file approves nothing and does not hide the others.
    changed = fresh.folder(aid) / "decisions" / f"{basis.decision_id}.json"
    for text in ("{}", basis.model_dump_json().replace('"two"', '"six"')):
        changed.write_text(text, encoding="utf-8")
        assert fresh.approvals(aid) == (compute,) and not fresh.get(aid).basis_approved


def test_receipts_move_to_the_bucket_with_their_artefact(
    bucket_backend: Backend, tmp_path: Path
) -> None:
    local = ArtefactStore(tmp_path / "local")
    ref = put_curve(local)
    settings = Settings.from_env(home=tmp_path)
    receipt = DecisionBook(JobQueue(settings.jobs_db), settings).issue(
        permission="compute",
        decision="approve",
        decided_by="one",
        requester="researcher",
        role="reviewer",
        decided_at=datetime.now(UTC),
        scope=DecisionScope(
            submit_tool="submit_run",
            request_sha256="a" * 64,
            spec_sha256="b" * 64,
            artefacts={ref.artefact_id: ref.sha256},
        ),
    )
    local.record_decision(ref.artefact_id, receipt)
    ArtefactStore(tmp_path / "local", bucket_backend.bucket).publish(ref.artefact_id)
    moved = ArtefactStore(tmp_path / "moved", bucket_backend.bucket)
    assert moved.approvals(ref.artefact_id) == (receipt,)


def test_run_files_are_written_once_and_fetched_by_digest(
    bucket_backend: Backend, tmp_path: Path
) -> None:
    bucket = bucket_backend.bucket
    assert bucket is not None
    a = RunSpecStore(tmp_path / "a" / "run-specs", bucket)
    path = a.path(RUN_ID)
    path.parent.mkdir(parents=True)
    path.write_text('{"Run_Type": "Valuation"}\n', encoding="utf-8")
    digest = sha256_hex(path.read_bytes())
    a.publish(RUN_ID)
    a.publish(RUN_ID)  # identical: a no-op
    b = RunSpecStore(tmp_path / "b" / "run-specs", bucket)
    assert b.fetch(RUN_ID, "0" * 64) is None  # another digest than the job's: not used
    fetched = b.fetch(RUN_ID, digest)
    assert fetched == b.path(RUN_ID) and fetched.read_bytes() == path.read_bytes()
    # The same run materialised under another home path is refused, never replaced.
    c = RunSpecStore(tmp_path / "c" / "run-specs", bucket)
    c.path(RUN_ID).parent.mkdir(parents=True)
    c.path(RUN_ID).write_text('{"Run_Type": "Valuation", "Output_path": "x"}\n', "utf-8")
    with pytest.raises(RunSpecError, match="replicas must share one home path"):
        c.publish(RUN_ID)


def test_a_worker_fetches_a_run_file_validated_on_another_replica(
    tmp_path: Path, bucket_backend: Backend
) -> None:
    bucket = bucket_backend.bucket
    assert bucket is not None
    home = tmp_path / "home"  # one home path, as replicas share in deployment
    settings = Settings.from_env(home=home).ensure()
    engine_side = ArtefactStore(settings.artefacts, bucket)
    curve = put_curve(engine_side)
    specs = RunSpecStore(settings.home / "run-specs", bucket)
    run_file = specs.path(RUN_ID)
    run_file.parent.mkdir(parents=True)
    content: dict[str, Any] = {
        "Run_Type": "Valuation",
        "Inputs": {
            "Tables": {"interest_rates": {"Path": str(engine_side.path(curve.artefact_id))}}
        },
    }
    run_file.write_text(json.dumps(content, sort_keys=True), encoding="utf-8")
    digest = sha256_hex(run_file.read_bytes())
    specs.publish(RUN_ID)
    # The worker's replica holds neither the run file nor the artefact.
    for local in (run_file, settings.artefacts / curve.artefact_id):
        if local.is_dir():
            for item in sorted(local.iterdir()):
                item.unlink()
            local.rmdir()
        else:
            local.unlink()
    worker = EngineWorker(
        settings,
        queue=JobQueue(settings.jobs_db),
        store=RunStore(settings.runstore),
        catalog=cast(Any, None),
        engine=FAKE_BUILD,
        specs=specs,
        artefacts=ArtefactStore(settings.artefacts, bucket),
    )
    row = cast(
        RunRow,
        SimpleNamespace(
            run_id=RUN_ID, spec={"config_path": str(run_file), "config_sha256": digest}
        ),
    )
    worker._fetch_run_file(row)
    assert sha256_hex(run_file.read_bytes()) == digest
    assert (settings.artefacts / curve.artefact_id / "curve.csv").read_bytes() == CURVE
    assert ensure_inputs(run_file, ArtefactStore(settings.artefacts, bucket)) == [curve.artefact_id]


def test_without_a_bucket_nothing_is_published(tmp_path: Path) -> None:
    artefacts = ArtefactStore(tmp_path / "artefacts")
    ref = put_curve(artefacts)
    assert artefacts.bucket is None and artefacts.get(ref.artefact_id) == ref
    specs = RunSpecStore(tmp_path / "run-specs")
    specs.publish(RUN_ID)  # no bucket: nothing to do, and no file is needed
    assert specs.fetch(RUN_ID, "0" * 64) is None
