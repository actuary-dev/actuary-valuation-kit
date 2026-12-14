"""Backends for the run-store contract suite (WP22; plan sections 6.1 and 12).

The local folder and an in-process bucket (obstore's memory store, with the same create-only
puts) always run. The real-bucket cases carry the `objectstore` marker (deselected by default)
and skip unless `AVK_AGENTS_TEST_OBJECT_STORE_URL` names a disposable bucket, created with object
lock, on an S3-compatible store (AWS S3, MinIO AIStor or Ceph RGW):

    export AVK_AGENTS_TEST_OBJECT_STORE_URL=s3://<test bucket>
    export AVK_AGENTS_TEST_OBJECT_STORE_ENDPOINT=<endpoint, unless AWS>
    export AWS_ACCESS_KEY_ID=<key> AWS_SECRET_ACCESS_KEY=<secret>
    uv run pytest -m objectstore

Each such test writes under its own prefix (`t<hex>`): objects under object lock cannot be
removed, so the bucket is thrown away afterwards. Cases that also need Postgres carry the
`postgres` marker as well and use `tests/storage`'s database fixtures. The fixture and
parameter names say `minio` for the real bucket, whichever store it is.

Every run here is invented: a minimal engine output folder in the layout the engine writes
(two TERM policies, no projection), as in `tests/test_catalog.py`.
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

import avk.api
import polars as pl
import pytest

from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.ingest import ingest_run
from avk_agents.catalog.object_store import Bucket, _s3_bucket, memory_bucket
from avk_agents.catalog.remote_runs import RemoteRuns
from avk_agents.catalog.run_store import RunStore, file_sha256
from avk_agents.config import Settings
from avk_agents.schemas.provenance import RunRef
from tests.storage.conftest import Database, database, postgres_url  # noqa: F401 (fixtures)

FAKE_BUILD = EngineBuild(
    version=avk.api.version(), wheel="avk.whl", wheel_sha256="b" * 64, commit="abc123"
)
OBJECTSTORE = pytest.mark.objectstore


@dataclass(frozen=True)
class Backend:
    """One storage backend: the local folder (no bucket) or a bucket shared by replicas."""

    name: str
    bucket: Bucket | None

    def store(self, root: Path, remote: RemoteRuns | None = None) -> RunStore:
        """A replica's run store under `root` (its mirror, when there is a bucket)."""
        if self.bucket is None:
            return RunStore(root)
        return RunStore(root, remote or RemoteRuns(self.bucket))


@pytest.fixture(scope="session")
def minio_location() -> tuple[str, str | None]:
    url = os.environ.get("AVK_AGENTS_TEST_OBJECT_STORE_URL", "").strip()
    if not url:
        pytest.skip("AVK_AGENTS_TEST_OBJECT_STORE_URL is not set")
    endpoint = os.environ.get("AVK_AGENTS_TEST_OBJECT_STORE_ENDPOINT", "").strip() or None
    return url.rstrip("/"), endpoint


def minio_bucket(location: tuple[str, str | None]) -> Bucket:
    """A fresh prefix in the test bucket."""
    url, endpoint = location
    return _s3_bucket(f"{url}/t{uuid.uuid4().hex[:12]}", endpoint, "minio test bucket")


@pytest.fixture
def minio(minio_location: tuple[str, str | None]) -> Bucket:
    return minio_bucket(minio_location)


@pytest.fixture(
    params=[
        "local",
        "memory",
        pytest.param("minio", marks=OBJECTSTORE),
    ]
)
def backend(request: pytest.FixtureRequest) -> Backend:
    if request.param == "local":
        return Backend("local", None)
    if request.param == "memory":
        return Backend("memory", memory_bucket())
    location = request.getfixturevalue("minio_location")
    return Backend("minio", minio_bucket(location))


@pytest.fixture(params=["memory", pytest.param("minio", marks=OBJECTSTORE)])
def bucket_backend(request: pytest.FixtureRequest) -> Backend:
    """The object-storage backends only (mirror behaviour has no local equivalent)."""
    if request.param == "memory":
        return Backend("memory", memory_bucket())
    return Backend("minio", minio_bucket(request.getfixturevalue("minio_location")))


# Invented engine output ---------------------------------------------------------------------


def engine_output(root: Path, seriatim: tuple[float, float] = (40.0, 60.0)) -> Path:
    """A completed TERM output folder: aggregate reserves 100.0 and 90.5 at steps 0 and 1.

    `seriatim` changes the stored files but not the run id (the id hashes the settings, the
    input digests and the engine build): a different payload for the same run."""
    book, output = root / "book", root / "out"
    book.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    policies = book / "policies.csv"
    policies.write_text("Policy_Number,Age\n001,40\n002,41\n", encoding="utf-8")
    settings = {
        "Valuation_Date": "2025-12-31",
        "Run_Type": "Valuation",
        "Products_to_run": ["TERM"],
        "Output_path": str(output),
        "Batch_Size": 8192,
        "Inputs": {"Tables": {"policies": {"Path": str(policies), "Format": "avk_policies_v1"}}},
    }
    run_file = book / "valuation.json"
    run_file.write_text(json.dumps(settings), encoding="utf-8")
    inputs = {str(p): {"path": str(p), "sha256": file_sha256(p)} for p in (policies, run_file)}
    pl.DataFrame(
        {"Projection_Step": [0, 1], "cashflows_gross_reserve_reserving": [100.0, 90.5]}
    ).write_csv(output / "TERM_Base_aggregate_output.csv")
    pl.DataFrame(
        {"Policy_Number": ["001", "002"], "cashflows_gross_reserve_reserving": list(seriatim)}
    ).write_csv(output / "TERM_Base_seriatim_output.csv")
    (output / "main.log").write_text("ok\n", encoding="utf-8")
    record = {
        "cases": ["Base"],
        "diagnostics_path": None,
        "engine_version": avk.api.version(),
        "finished_at": "2026-01-01T00:00:01+00:00",
        "inputs": inputs,
        "kernel_identities": {"TERM": "c" * 64},
        "output_path": str(output),
        "product_summaries": ["TERM: 2 policies"],
        "resolved_root": str(book),
        "settings": settings,
        "started_at": "2026-01-01T00:00:00+00:00",
        "status": "completed",
        "stresses": [],
        "timings": {"wall": 1.0},
    }
    (output / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    return output


def staged_copy(tmp_path: Path, output: Path) -> tuple[Path, RunRef]:
    """A complete run folder for `output`, built in a scratch local store and copied out, as
    an ingester stages it before `RunStore.commit`."""
    scratch = RunStore(tmp_path / f"scratch-{uuid.uuid4().hex[:6]}")
    ref = ingest_run(scratch, output, FAKE_BUILD, purpose="contract test")
    staged = tmp_path / f"staged-{uuid.uuid4().hex[:6]}"
    shutil.copytree(scratch.run_dir(ref.run_id), staged)
    return staged, ref


def bucket_settings(tmp_path: Path, url: str, endpoint: str | None = None) -> Settings:
    settings = Settings.from_env(home=tmp_path / "home")
    return replace(settings, object_store_url=url, object_store_endpoint=endpoint)


@pytest.fixture
def output(tmp_path: Path) -> Iterator[Path]:
    yield engine_output(tmp_path / "run-a")
