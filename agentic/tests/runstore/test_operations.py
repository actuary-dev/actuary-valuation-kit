"""Settings, factories, `runstore push` / `runstore verify` and the run manifest (WP22).

Plan sections 6.1 and 12. Push and verify run on an in-process bucket always, and from the
command line against a real bucket under the `objectstore` marker. The manifest's own cases need
Postgres (`postgres` marker).
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import replace
from pathlib import Path

import obstore
import pytest

from avk_agents.catalog.artefacts import ArtefactStore
from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.catalog.ingest import ingest_run
from avk_agents.catalog.object_store import RUNS, SPECS, describe, location, memory_bucket
from avk_agents.catalog.remote_runs import RemoteRuns
from avk_agents.catalog.run_store import RunStore
from avk_agents.catalog.stores import (
    open_artefact_store,
    open_catalog,
    open_manifest,
    open_run_store,
    open_spec_store,
)
from avk_agents.catalog.transfer import push_workspace, verify_bucket
from avk_agents.config import Settings
from avk_agents.service.cli import main
from avk_agents.storage.run_manifest import RunManifest
from tests.storage.conftest import Database as DatabaseFixture

from .conftest import FAKE_BUILD, OBJECTSTORE, engine_output
from .test_artefacts_specs import put_curve

POSTGRES = pytest.mark.postgres
SECRET = "wp22-not-a-real-secret"  # an invented credential that must never be printed


# Settings and factories ------------------------------------------------------------------------


def test_unset_the_stores_are_the_workspace_folders(tmp_path: Path) -> None:
    settings = Settings.from_env(home=tmp_path / "home")
    assert settings.object_store_url is None
    assert open_run_store(settings).remote is None
    assert open_artefact_store(settings).bucket is None
    assert open_spec_store(settings).bucket is None
    assert open_manifest(settings) is None
    assert open_catalog(settings).store.root == settings.runstore
    assert describe(settings) == "not set (runs stay in the workspace)"


def test_settings_never_show_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AVK_AGENTS_OBJECT_STORE_URL", "s3://avk-runs/production")
    monkeypatch.setenv("AVK_AGENTS_OBJECT_STORE_ENDPOINT", f"http://admin:{SECRET}@127.0.0.1:59000")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "admin")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", SECRET)
    settings = Settings.from_env(home=tmp_path / "home")
    assert settings.object_store_url == "s3://avk-runs/production"
    assert SECRET not in repr(settings)
    shown = describe(settings)
    assert shown == "s3://avk-runs/production at http://127.0.0.1:59000 (credentials set)"
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY")
    assert describe(settings).endswith("(credentials not set)")
    assert location("s3://bucket") == ("bucket", "")
    for bad in ("https://bucket/x", "s3://user:pw@bucket/x", "s3://bucket/x?versionId=1"):
        with pytest.raises(ValueError):
            location(bad)
    monkeypatch.setenv("AVK_AGENTS_OBJECT_STORE_REFRESH_SECONDS", "10")
    with pytest.raises(ValueError, match="at least 30"):
        Settings.from_env(home=tmp_path / "home")


def test_set_the_factories_mirror_the_bucket(tmp_path: Path) -> None:
    settings = replace(
        Settings.from_env(home=tmp_path / "home"),
        object_store_url="s3://avk-runs/prefix",
        object_store_endpoint="http://127.0.0.1:1",  # never contacted: nothing is read here
    )
    store = open_run_store(settings)
    assert store.remote is not None and store.root == settings.runstore
    assert store.remote.manifest is None  # no database: readers list commit markers
    assert open_artefact_store(settings).bucket is store.remote.bucket
    assert open_spec_store(settings).root == settings.home / "run-specs"
    database = replace(settings, database_url="postgresql://u@127.0.0.1:1/db")
    manifest = open_manifest(database)
    assert manifest is not None and "postgresql" not in repr(manifest)


# Push and verify ---------------------------------------------------------------------------------


def workspace(tmp_path: Path) -> tuple[Path, str]:
    """A local workspace with one stored run, one artefact and one run file."""
    home = tmp_path / "source"
    ref = ingest_run(
        RunStore(home / "runstore"),
        engine_output(tmp_path / "run-a"),
        FAKE_BUILD,
        purpose="push test",
    )
    put_curve(ArtefactStore(home / "artefacts"))
    spec = home / "run-specs" / ref.run_id / "run.json"
    spec.parent.mkdir(parents=True)
    spec.write_text('{"Run_Type": "Valuation"}\n', encoding="utf-8")
    return home, ref.run_id


def test_push_moves_a_workspace_write_once_and_verify_rehashes_it(tmp_path: Path) -> None:
    home, run_id = workspace(tmp_path)
    bucket = memory_bucket("push")
    settings = Settings.from_env(home=tmp_path / "target")
    report = push_workspace(settings, home, bucket=bucket)
    assert report.ok, report.as_dict()
    assert (report.runs.created, report.artefacts.created, report.specs.created) == (1, 1, 1)
    assert report.inputs == 2  # the policy table and the run file, captured at ingest
    assert report.checked == {"runs": 1, "artefacts": 1, "specs": 1}
    again = push_workspace(settings, home, bucket=bucket)
    assert again.ok and (again.runs.unchanged, again.artefacts.unchanged) == (1, 1)
    assert again.specs.unchanged == 1 and again.runs.created == 0
    checked = verify_bucket(settings, bucket=bucket)
    assert checked.ok and checked.checked == {
        "runs": 1,
        "uncommitted_run_folders": 0,
        "artefacts": 1,
        "specs": 1,
    }
    # A replica answers from the pushed runs alone.
    replica = Catalog(RunStore(tmp_path / "replica" / "runstore", RemoteRuns(bucket)))
    assert replica.refresh() == [run_id]
    # A changed object in the bucket fails verification (exit 1 from the command line).
    table = RunStore(home / "runstore").table(run_id, "TERM_Base_aggregate_output").parquet
    obstore.put(bucket.store, f"{RUNS}/{run_id}/{table}", b"changed")
    tampered = verify_bucket(settings, bucket=bucket)
    assert not tampered.ok and tampered.problems == [f"{run_id}/{table} changed or missing"]


def test_push_refuses_a_changed_or_corrupted_local_run(tmp_path: Path) -> None:
    home, run_id = workspace(tmp_path)
    bucket = memory_bucket("push")
    settings = Settings.from_env(home=tmp_path / "target")
    assert push_workspace(settings, home, bucket=bucket).ok
    # The same run id with other files (a different payload): refused loudly, nothing changes.
    other = tmp_path / "other"
    ingest_run(
        RunStore(other / "runstore"),
        engine_output(tmp_path / "run-b", seriatim=(41.0, 60.0)),
        FAKE_BUILD,
        purpose="push test",
    )
    refused = push_workspace(settings, other, bucket=bucket)
    assert not refused.ok and refused.refused[0].startswith(f"{run_id}: run {run_id} is already")
    # A local copy that fails its own verification is not pushed at all.
    shutil.rmtree(other)
    shutil.copytree(home, other)
    table = RunStore(other / "runstore").table(run_id, "TERM_Base_aggregate_output").parquet
    path = other / "runstore" / "runs" / run_id / table
    path.write_bytes(path.read_bytes() + b"\0")
    report = push_workspace(settings, other, bucket=memory_bucket("fresh"))
    assert report.refused == [
        f"{run_id}: the local copy fails verification: ['{table} changed or missing']"
    ]


def test_the_command_needs_a_bucket(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["runstore", "verify"]) == 2
    assert "AVK_AGENTS_OBJECT_STORE_URL is not set" in capsys.readouterr().err


@OBJECTSTORE
def test_push_and_verify_from_the_command_line_against_minio(
    tmp_path: Path,
    minio_location: tuple[str, str | None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home, run_id = workspace(tmp_path)
    url, endpoint = minio_location
    monkeypatch.setenv("AVK_AGENTS_OBJECT_STORE_URL", f"{url}/cli{os.getpid()}{tmp_path.name}")
    if endpoint:
        monkeypatch.setenv("AVK_AGENTS_OBJECT_STORE_ENDPOINT", endpoint)
    monkeypatch.setenv("AVK_AGENTS_HOME", str(tmp_path / "target"))
    assert main(["runstore", "push", "--from-home", str(home)]) == 0
    printed = capsys.readouterr().out
    report = json.loads(printed)
    assert report["ok"] and report["runs"] == {"created": 1, "unchanged": 0}
    assert "credentials set" in report["bucket"]
    secret = os.environ.get("AWS_SECRET_ACCESS_KEY", "")
    assert secret and secret not in printed
    assert main(["runstore", "verify"]) == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified["checked"]["runs"] == 1 and verified["problems"] == []
    # Object lock and create-only puts: the stored run cannot be replaced through the client.
    settings = Settings.from_env()
    store = open_run_store(settings)
    assert store.remote is not None and store.remote.committed(run_id)
    assert store.remote.bucket.create(f"{RUNS}/{run_id}/run_ref.json", b"{}") is False
    assert store.remote.bucket.create(f"{SPECS}/{run_id}/run.json", b"{}") is False


# The run manifest ---------------------------------------------------------------------------------


@POSTGRES
def test_the_manifest_is_append_only_and_notifies(database: DatabaseFixture) -> None:
    import psycopg

    from avk_agents.storage.postgres import pooled
    from avk_agents.storage.run_manifest import Listener

    manifest = RunManifest(database.url, database.schema)
    listener = Listener(manifest)
    try:
        assert listener.wait(0.1) == []  # listening from here on
        objects = {"run_ref.json": "a" * 64, "files.json": "b" * 64}
        assert manifest.announce("run_" + "1" * 16, "engine_run", objects) is True
        assert manifest.announce("run_" + "1" * 16, "engine_run", {"files.json": "c" * 64}) is False
        assert manifest.announce("run_" + "2" * 16, "saved_reference", objects) is True
        assert manifest.run_ids() == ["run_" + "1" * 16, "run_" + "2" * 16]  # commit order
        assert manifest.objects("run_" + "1" * 16) == objects  # the first record stands
        assert manifest.objects("run_" + "3" * 16) is None
        received = listener.wait(5.0)
        assert received is not None and received[0] == "run_" + "1" * 16
    finally:
        listener.close()
    with pooled(database.url, database.schema) as db:  # as the application role
        for statement in ("UPDATE run_manifest SET kind = 'x'", "DELETE FROM run_manifest"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute(statement)
