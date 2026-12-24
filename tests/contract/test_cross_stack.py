"""One small run from the engine's job store into the agent's run store, and the cases in which
it must not arrive there: a cancelled job and inputs that changed after the run.

Runs in the agent package's environment, which installs the engine as a wheel:

    cd agentic && uv run pytest -c pyproject.toml ../tests/contract
"""

import hashlib
import json
import shutil
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from avk.api import (
    JobError,
    generate_demo,
    job_result,
    replay_job,
    submit_job,
    verify_job,
    version,
)

pytest.importorskip("avk_agents", reason="runs in the agent package's environment")

from avk_agents.catalog.duckdb_catalog import Catalog  # noqa: E402
from avk_agents.catalog.engine_build import EngineBuild  # noqa: E402
from avk_agents.catalog.run_store import RunStore  # noqa: E402
from avk_agents.jobs.ingest import ingest_engine_result  # noqa: E402

POLICIES = 40
SPEC = hashlib.sha256(b"cross-stack contract").hexdigest()
BUILD = EngineBuild(
    version=version(),
    wheel="contract.whl",
    wheel_sha256=hashlib.sha256(b"").hexdigest(),
    commit=None,
)


def ingest(store: RunStore, result: Path, config: Path, run_id: str):
    manifest = json.loads((result / "manifest.json").read_text(encoding="utf-8"))
    return ingest_engine_result(
        store,
        Catalog(store),
        result=result,
        run_id=run_id,
        spec_sha256=SPEC,
        config=config,
        engine=BUILD,
        run_type="Valuation",
        product="TERM",
        valuation_date=date.fromisoformat(manifest["run"]["valuation_date"]),
        purpose="contract",
    )


@pytest.fixture(scope="module")
def job(tmp_path_factory):
    """A TERM job of 40 invented policies whose identifiers begin with zeros."""
    folder = tmp_path_factory.mktemp("contract")
    config = generate_demo(folder / "book", "TERM", POLICIES)
    settings = json.loads(config.read_text())
    policies = next(
        Path(item["Path"]) for key, item in settings["Inputs"]["Replace"].items() if "polic" in key
    )
    frame = pl.read_csv(policies, infer_schema_length=None)
    number = next(name for name in frame.columns if name.replace(" ", "_") == "Policy_Number")
    frame.with_columns(
        pl.Series(number, [f"{n:08d}" for n in range(1, POLICIES + 1)], dtype=pl.String)
    ).write_csv(policies)
    status = submit_job(config, store=folder / "jobs", snapshot=folder / "snapshots")
    assert status.state == "succeeded", status.error
    return folder, config, policies, status.job_id


def test_a_finished_job_reaches_the_run_store_unchanged(job, tmp_path):
    folder, config, _, job_id = job
    published = job_result(job_id, store=folder / "jobs")
    store = RunStore(tmp_path / "runs")
    ref = ingest(store, published.folder, config, "run_00000000c0ac7001")
    assert ref.kernel_identities == {
        code: product.kernel_identity for code, product in published.manifest.products.items()
    }
    assert not store.verify(ref.run_id)
    for entry in published.manifest.results:
        stored = pl.read_parquet(store.table_path(ref.run_id, entry.name))
        typed = published.table(entry.name)
        assert stored.columns == typed.columns and stored.height == entry.rows
        for name in typed.columns:
            if typed[name].dtype == pl.Float64:
                # A blank is NaN in the engine's typed copy and missing in the run store.
                assert stored[name].fill_null(float("nan")).equals(typed[name]), name
            else:
                assert stored[name].cast(pl.String).equals(typed[name].cast(pl.String)), name
    seriatim = pl.read_parquet(store.table_path(ref.run_id, "TERM_Base_seriatim_output"))
    assert seriatim.to_series(0).to_list() == [f"{n:08d}" for n in range(1, POLICIES + 1)]


def test_a_replay_reproduces_the_stored_results(job):
    folder, _, _, job_id = job
    replayed = replay_job(folder / "snapshots" / job_id, store=folder / "jobs")
    assert replayed.identical, replayed.differences


def test_a_cancelled_job_has_nothing_to_ingest(job):
    folder, config, _, _ = job

    def cancel(event):
        if event["event"] == "stage":
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        submit_job(config, store=folder / "cancelled", progress=cancel)
    (only,) = (folder / "cancelled" / "jobs").iterdir()
    assert not (only / "result").exists()
    with pytest.raises(JobError, match="cancelled"):
        job_result(only.name, store=folder / "cancelled")


def test_inputs_changed_after_the_run_are_named_and_never_ingested(job, tmp_path):
    folder, config, policies, job_id = job
    kept = tmp_path / "kept.csv"
    shutil.copyfile(policies, kept)
    try:
        policies.write_bytes(policies.read_bytes() + b"\n")
        problems = verify_job(job_id, store=folder / "jobs").problems
        assert any("has changed since job" in problem for problem in problems)
        assert not any(str(folder) in problem for problem in problems)
        store = RunStore(tmp_path / "runs")
        published = job_result(job_id, store=folder / "jobs")
        with pytest.raises(Exception, match="changed|no longer matches"):
            ingest(store, published.folder, config, "run_00000000c0ac7002")
        assert store.run_ids() == []
    finally:
        shutil.copyfile(kept, policies)
