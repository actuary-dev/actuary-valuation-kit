"""`avk-agents runstore push` and `runstore verify` (WP22; plan sections 6.1 and 12).

`push_workspace` moves a local workspace's stored runs (with their captured inputs), derived
artefacts and run specs into the configured bucket, with the same write-once rules as an
ingest: a run whose local copy fails verification is not pushed, a run or object already stored
with the same digests is left as it is, and one stored with other content is refused. Every
pushed run is announced in the run manifest when Postgres is configured, then every pushed
object is re-hashed in the bucket. The source workspace is only read.

`verify_bucket` re-hashes everything committed in the bucket against its digests: each run's
files against its `files.json`, its metadata against the run manifest (when configured), its
captured inputs against their recorded SHA-256, and each derived artefact against its id and
digest. A command exits 1 on any refusal or mismatch.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from avk_agents.config import Settings
from avk_agents.schemas.engine import ArtefactRef
from avk_agents.schemas.provenance import RunRef

from .artefacts import BODY_FIELDS, ID_PREFIX, ArtefactError, ArtefactStore, artefact_id_for
from .object_store import (
    ARTEFACTS,
    RUNS,
    SPECS,
    Bucket,
    ObjectStoreError,
    is_run_id,
    open_bucket,
    sha256_of,
)
from .remote_runs import RemoteRunError, RemoteRuns
from .run_specs import RunSpecError, RunSpecStore
from .run_store import RunStore
from .stores import open_manifest


@dataclass
class Counts:
    created: int = 0
    unchanged: int = 0

    def add(self, created: bool) -> None:
        if created:
            self.created += 1
        else:
            self.unchanged += 1


@dataclass
class TransferReport:
    bucket: str  # `object_store.describe`: never a credential
    runs: Counts = field(default_factory=Counts)
    inputs: int = 0  # captured run inputs present in the bucket after the push
    artefacts: Counts = field(default_factory=Counts)
    specs: Counts = field(default_factory=Counts)
    checked: dict[str, int] = field(default_factory=dict)  # verified items by kind
    refused: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # verification failures

    @property
    def ok(self) -> bool:
        return not self.refused and not self.problems

    def as_dict(self) -> dict[str, object]:
        return {
            "bucket": self.bucket,
            "runs": vars(self.runs),
            "inputs": self.inputs,
            "artefacts": vars(self.artefacts),
            "specs": vars(self.specs),
            "checked": self.checked,
            "refused": self.refused,
            "problems": self.problems,
            "ok": self.ok,
        }


def _bucket(settings: Settings) -> Bucket:
    bucket = open_bucket(settings)
    if bucket is None:
        raise ValueError("AVK_AGENTS_OBJECT_STORE_URL is not set")
    return bucket


def push_workspace(
    settings: Settings, source_home: Path, *, bucket: Bucket | None = None
) -> TransferReport:
    """Upload a workspace's runs, artefacts and run specs write-once, then verify them."""
    bucket = bucket or _bucket(settings)
    remote = RemoteRuns(bucket, open_manifest(settings))
    report = TransferReport(bucket.description)
    source = RunStore(source_home / "runstore")
    pushed: list[str] = []
    for run_id in source.run_ids():
        local = source.verify(run_id)
        if local:
            report.refused.append(f"{run_id}: the local copy fails verification: {local[:3]}")
            continue
        ref = source.ref(run_id)
        try:
            if isinstance(ref, RunRef):
                for item in ref.inputs:
                    path = source.root / item.path
                    if item.sha256 is not None and item.path.startswith("artefacts/"):
                        if not path.is_file() or sha256_of(path) != item.sha256:
                            raise RemoteRunError(f"captured input {item.path} changed or missing")
                        remote.put_input(item.path, path)
                        report.inputs += 1
            report.runs.add(remote.commit(source.run_dir(run_id), run_id))
            pushed.append(run_id)
        except (RemoteRunError, ObjectStoreError) as error:
            report.refused.append(f"{run_id}: {error}")

    artefacts = ArtefactStore(source_home / "artefacts", bucket)
    published: list[str] = []
    if artefacts.root.is_dir():
        for folder in sorted(p for p in artefacts.root.iterdir() if p.name.startswith(ID_PREFIX)):
            if not (folder / "artefact.json").is_file():
                continue
            try:
                ref_ = ArtefactRef.model_validate_json((folder / "artefact.json").read_bytes())
                if sha256_of(folder / ref_.file_name) != ref_.sha256:
                    raise ArtefactError("the local content does not match its digest")
                existed = bucket.exists(ArtefactStore.key(folder.name, "artefact.json"))
                artefacts.publish(folder.name)
                report.artefacts.add(not existed)
                published.append(folder.name)
            except (ArtefactError, ObjectStoreError, ValidationError, OSError) as error:
                report.refused.append(f"{folder.name}: {error}")

    specs = RunSpecStore(source_home / "run-specs", bucket)
    sent: list[str] = []
    if specs.root.is_dir():
        for folder in sorted(p for p in specs.root.iterdir() if is_run_id(p.name)):
            if not (folder / "run.json").is_file():
                continue
            try:
                existed = bucket.exists(specs.key(folder.name))
                specs.publish(folder.name)
                report.specs.add(not existed)
                sent.append(folder.name)
            except (RunSpecError, ObjectStoreError) as error:
                report.refused.append(f"{folder.name} run file: {error}")

    for run_id in pushed:
        report.problems += remote.verify(run_id)
    report.problems += _verify_artefacts(bucket, published)
    for run_id in sent:
        stored = bucket.digest(specs.key(run_id))
        if stored != sha256_of(specs.path(run_id)):
            report.problems.append(f"{run_id} run file changed or missing in the bucket")
    report.checked = {"runs": len(pushed), "artefacts": len(published), "specs": len(sent)}
    return report


def _verify_artefacts(bucket: Bucket, ids: list[str]) -> list[str]:
    problems = []
    for artefact_id in ids:
        data = bucket.read(f"{ARTEFACTS}/{artefact_id}/artefact.json")
        if data is None:
            problems.append(f"{artefact_id}: no artefact.json")
            continue
        try:
            ref = ArtefactRef.model_validate_json(data)
        except ValidationError:
            problems.append(f"{artefact_id}: unreadable artefact.json")
            continue
        body = ref.model_dump(mode="json", include=set(BODY_FIELDS))
        if ref.artefact_id != artefact_id or artefact_id_for(body) != artefact_id:
            problems.append(f"{artefact_id}: artefact.json does not match its id")
        elif bucket.digest(f"{ARTEFACTS}/{artefact_id}/{ref.file_name}") != ref.sha256:
            problems.append(f"{artefact_id}: {ref.file_name} changed or missing")
    return problems


def verify_bucket(settings: Settings, *, bucket: Bucket | None = None) -> TransferReport:
    """Re-hash every committed run, captured input, artefact and run file in the bucket."""
    bucket = bucket or _bucket(settings)
    manifest = open_manifest(settings)
    remote = RemoteRuns(bucket, manifest)
    report = TransferReport(bucket.description)
    listed = [r for r in bucket.folders(RUNS) if is_run_id(r)]
    committed = [r for r in listed if remote.committed(r)]
    if manifest is not None:
        for run_id in manifest.run_ids():
            if run_id not in committed:
                report.problems.append(f"{run_id}: in the run manifest but not committed")
    for run_id in committed:
        report.problems += remote.verify(run_id)
    artefacts = [
        a
        for a in bucket.folders(ARTEFACTS)
        if a.startswith(ID_PREFIX) and bucket.exists(f"{ARTEFACTS}/{a}/artefact.json")
    ]
    report.problems += _verify_artefacts(bucket, artefacts)
    specs = [r for r in bucket.folders(SPECS) if is_run_id(r)]
    for run_id in specs:
        data = bucket.read(f"{SPECS}/{run_id}/run.json")
        try:
            json.loads(data or b"")
        except ValueError:
            report.problems.append(f"{run_id}: the stored run file is not readable JSON")
    report.checked = {
        "runs": len(committed),
        "uncommitted_run_folders": len(listed) - len(committed),
        "artefacts": len(artefacts),
        "specs": len(specs),
    }
    return report
