"""The job files: strict models for every JSON record a job store holds.

Private records (`job.json`, `claim.json`, `sources.json`, the snapshot index) may name
local paths and stay in the store or the custodian's snapshot. The shareable manifest
(`Manifest`) never holds a local path, a credential, a setting value outside its run summary
or a policy row.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

JOB_SCHEMA = "avk.job/1"
MANIFEST_SCHEMA = "avk.job-manifest/1"
SNAPSHOT_SCHEMA = "avk.job-snapshot/1"

JobState = Literal["queued", "running", "interrupted", "succeeded", "failed", "cancelled"]
TerminalState = Literal["succeeded", "failed", "cancelled"]
AttemptState = Literal["running", "succeeded", "failed", "cancelled", "superseded", "abandoned"]


class Record(BaseModel):
    # A record may later be shown in an error; never repeat a rejected value.
    model_config = ConfigDict(
        frozen=True, extra="forbid", populate_by_name=True, hide_input_in_errors=True
    )


class Governance(Record):
    """How a job's assumption set stood when the job was submitted (`avk approvals`)."""

    mode: Literal["governed", "research"] = Field(
        description="'governed': an approval in force was required; 'research': an explicit "
        "run on assumptions that need not be approved, labelled as such."
    )
    basis: str | None = Field(default=None, description="The basis the run is valued for.")
    assumption_set: str = Field(description="SHA-256 digest of the declared assumption set.")
    version: str | None = Field(
        default=None, description="The set's register label ('<name> v<number>'), if registered."
    )
    status: Literal["approved", "unapproved", "revoked", "superseded"] = Field(
        description="The set's approval for this run's scope when it was submitted."
    )
    decision: str | None = Field(
        default=None, description="The approval in force at submission (governed runs)."
    )
    approver: str | None = None
    decided_at: datetime | None = None
    checked_at: datetime


class JobFile(Record):
    """`jobs/<job_id>/job.json`: the submission, written once. Private."""

    schema_: Literal["avk.job/1"] = Field(default="avk.job/1", alias="schema")
    job_id: str = Field(description="Unique job ID, 'j<UTC date>-<UTC time>-<6 hex>'.")
    submitted_at: datetime
    engine_version: str
    run_file: str = Field(description="Absolute local path of the run file. Private.")
    run_file_sha256: str
    frozen_sha256: str | None = Field(default=None, exclude_if=lambda value: value is None)
    root: str | None = Field(
        default=None, description="Base folder passed as 'root', if any. Private."
    )
    snapshot: str | None = Field(
        default=None,
        description="Custodian snapshot folder to fill after a successful run. Private.",
    )
    replay_of: str | None = Field(default=None, description="The job ID this job replays.")
    input_names: dict[str, str] = Field(
        default_factory=dict,
        description="Local path to logical input name, for a replay from a snapshot. Private.",
    )
    stale_after: float = Field(
        gt=0,
        description="Seconds without a heartbeat after which a running attempt is abandoned.",
    )
    governance: Governance | None = Field(
        default=None, description="The assumption-set check made at submission, if any."
    )


class Claim(Record):
    """`attempts/<attempt_id>/claim.json`: who runs the attempt. Created exclusively."""

    job_id: str
    shard_id: str | None = Field(
        default=None, description="The shard the attempt computes; null for a job attempt."
    )
    attempt_id: str = Field(description="'a001', 'a002', ...: unique within the job or shard.")
    pid: int
    host: str
    claimed_at: datetime
    token: str = Field(description="Random token distinguishing this claim.")
    queue_reservation: int | None = Field(default=None, exclude_if=lambda value: value is None)


class Abandonment(Record):
    """`attempts/<attempt_id>/abandoned.json`: a later worker found the attempt dead."""

    detected_at: datetime
    reason: str
    by_pid: int


class CancelRequest(Record):
    """`jobs/<job_id>/cancel.json`: a cancellation request, honoured at the next checkpoint."""

    requested_at: datetime
    by_pid: int


class FileDigest(Record):
    file: str = Field(description="Path relative to the result folder, with '/' separators.")
    bytes: int
    sha256: str


class Column(Record):
    name: str
    type: str = Field(description="Arrow type of the typed result column.")
    nulls: int | None = Field(default=None, description="Count of null values.")
    nans: int | None = Field(default=None, description="Count of floating-point NaNs.")


class ResultEntry(Record):
    name: str = Field(description="Result name: the file name without extension.")
    scenario: str | None = Field(
        default=None,
        description="Scenario (case) ID, 'Base' for the base run; null for run tables.",
    )
    product: str | None = None
    csv: FileDigest
    parquet: FileDigest
    rows: int
    columns: list[Column]
    typed_from: Literal["frames", "csv"] = Field(
        description="'frames': written from the run's own typed frames; 'csv': typed by "
        "inference from a CSV written outside the sink."
    )


class InputEntry(Record):
    sha256: str
    role: Literal["run_file", "table", "locator", "file"] = Field(
        description="'table': a logical table; 'locator': the table list or scenario index; "
        "'file': another referenced file; 'run_file': the run file itself."
    )


class RunSummary(Record):
    run_type: str | None = None
    valuation_date: str | None = None
    projection_term: int | None = None
    products: list[str] = Field(default_factory=list)
    scenarios: list[str] = Field(
        default_factory=list, description="Scenario (case) IDs in run order, 'Base' first."
    )


class Engine(Record):
    name: str
    version: str
    python: str
    libraries: dict[str, str]
    source_sha256: str | None = Field(
        default=None,
        description="Digest of the engine's source; null in manifests of older engines.",
    )


class ProductIdentity(Record):
    kernel_identity: str
    summary: str | None = None


class Environment(Record):
    """Where a shard was computed or combined: everything that may change a floating-point bit.

    The kernel identity is checked per product separately; the host name and process are in
    the private claim, not here."""

    engine: str = Field(description="actuary-valuation-kit version.")
    python: str = Field(description="Python implementation and version.")
    numba: str
    llvmlite: str
    llvm: str = Field(description="LLVM version llvmlite was built with.")
    numpy: str
    os: str = Field(description="Operating system and release.")
    machine: str = Field(description="Machine architecture.")
    cpu: str = Field(description="CPU target the kernels are compiled for.")
    cpu_features: str = Field(description="CPU features the kernels may use.")
    backend: str = Field(description="Execution device ('cpu').")
    precision: Literal["float64"] = "float64"
    fastmath: Literal[False] = False


class ReusedShard(Record):
    """The earlier result a shard took instead of projecting."""

    job_id: str = Field(description="The job whose result was copied.")
    shard_id: str
    attempt_id: str
    projected_in: str = Field(
        description="The job that projected it; an earlier one when job_id reused it too."
    )


class ShardSummary(Record):
    """How a sharded job's results were combined (no paths, hosts or values)."""

    plan_sha256: str
    shards: int
    environments: list[str] = Field(
        description="SHA-256 fingerprints of the worker and combining environments."
    )
    qualified: bool = Field(
        description="True when mixed environments were accepted by a qualification record."
    )
    contribution_bytes: int = Field(description="Bytes of stored block contributions.")
    bytes_read: int = Field(description="Contribution bytes the combine read.")
    shard_seconds: float = Field(description="Seconds the shards took to compute, summed.")
    combine_seconds: float = Field(description="Seconds the combine took to reduce them.")
    reused: dict[str, ReusedShard] | None = Field(
        default=None,
        description="Shard to the earlier result it took; null when no reuse was asked for.",
    )
    recomputed: dict[str, list[str]] | None = Field(
        default=None,
        description="Shard to what had changed, for the shards that could not reuse a result.",
    )


class Manifest(Record):
    """The shareable manifest: `jobs/<job_id>/result/manifest.json` and `avk job manifest`."""

    schema_: Literal["avk.job-manifest/1"] = Field(default="avk.job-manifest/1", alias="schema")
    job_id: str
    attempt_id: str | None
    state: TerminalState
    replay_of: str | None = None
    engine: Engine
    run: RunSummary
    products: dict[str, ProductIdentity] = Field(
        default_factory=dict, description="Product code to kernel identity."
    )
    inputs: dict[str, InputEntry] = Field(
        default_factory=dict, description="Logical input name to digest. No locations."
    )
    paths: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Scenario ID to result files (relative); run tables under 'run'.",
    )
    results: list[ResultEntry] = Field(default_factory=list)
    timings: dict[str, float] = Field(default_factory=dict, description="Seconds by step.")
    submitted_at: datetime
    started_at: datetime | None = None
    finished_at: datetime
    error: str | None = Field(
        default=None, description="The failure, with local paths and credentials removed."
    )
    governance: Governance | None = Field(
        default=None,
        description="Governed or research run: the assumption set and the approval in force "
        "at submission. Null for a job submitted without an assumption-set check.",
    )
    shards: ShardSummary | None = Field(
        default=None, description="For a job combined from shards: how it was combined."
    )


class Outcome(Record):
    """`jobs/<job_id>/outcome.json`: the job's single terminal outcome. Created exclusively;
    the first writer wins and every other party adopts it."""

    state: TerminalState
    attempt_id: str | None = Field(
        default=None,
        description="The attempt that ended the job; null for a cancel before any run.",
    )
    finished_at: datetime
    error: str | None = None
    manifest: Manifest


class AttemptOutcome(Record):
    """`attempts/<attempt_id>/outcome.json`: how the attempt itself ended."""

    state: Literal["succeeded", "failed", "cancelled", "superseded"]
    finished_at: datetime
    error: str | None = None


class Source(Record):
    path: str
    sha256: str
    role: Literal["run_file", "table", "locator", "file"]


class Sources(Record):
    """`attempts/<attempt_id>/sources.json`: where each logical input was read. Private."""

    inputs: dict[str, Source]


class SnapshotInput(Record):
    file: str = Field(description="Copy relative to the snapshot folder.")
    sha256: str
    role: Literal["run_file", "table", "locator", "file"]


class Snapshot(Record):
    """`<snapshot folder>/<job_id>/snapshot.json`: the custodian's input copy. Private."""

    schema_: Literal["avk.job-snapshot/1"] = Field(default="avk.job-snapshot/1", alias="schema")
    job_id: str
    run_file: str = Field(description="Rewritten run file, relative to the snapshot folder.")
    inputs: dict[str, SnapshotInput]
    manifest: Manifest = Field(description="The original job's shareable manifest.")


PLAN_SCHEMA = "avk.shard-plan/1"
CONTRIBUTION_SCHEMA = "avk.shard-contribution/1"
QUALIFICATION_SCHEMA = "avk.shard-qualification/1"


class Ratio(Record):
    output: str
    numerator: str = Field(description="Kernel column summed as the numerator.")
    denominator: str = Field(description="Kernel column summed as the denominator.")
    sign: float


class Slice(Record):
    column: str = Field(description="Kernel column read once per policy.")
    step: int = Field(description="Projection step (month) the value is read at.")


class ShardProduct(Record):
    """One product's projection layout; every contribution to it must match."""

    kernel_identity: str
    policies: int = Field(ge=0)
    paths: int = Field(ge=1)
    months: int = Field(ge=1)
    blocks: int = Field(ge=0, description="Logical blocks of block_size policies.")
    scenarios_sha256: str = Field(description="SHA-256 of the path (scenario) IDs in order.")
    aggregate: list[str] = Field(description="Kernel columns summed per block, in order.")
    ratios: list[Ratio] = Field(
        default_factory=list,
        description="Book ratios computed after the combine from summed numerators and "
        "denominators.",
    )
    slices: list[Slice] = Field(default_factory=list)


class ShardRange(Record):
    """One shard: a product, a range of global path indices and an aligned block range."""

    shard_id: str = Field(description="'s0001', 's0002', ...: in canonical order.")
    product: str
    paths: tuple[int, int] = Field(description="Global path indices [start, stop).")
    path_ids: tuple[str, str] = Field(description="IDs of the first and the last path.")
    blocks: tuple[int, int] = Field(description="Global logical blocks [first, stop).")
    policies: tuple[int, int] = Field(description="Policies [start, stop) in input order.")


class ShardPlan(Record):
    """`jobs/<job_id>/shards/plan.json`: how the run is cut. Written once, with the job."""

    schema_: Literal["avk.shard-plan/1"] = Field(default="avk.shard-plan/1", alias="schema")
    job_id: str
    created_at: datetime
    run_file_sha256: str
    block_size: int = Field(description="Policies per logical block (1024).")
    blocks_per_shard: int = Field(ge=1)
    paths_per_shard: int | None = Field(
        default=None, ge=1, description="Paths per shard; null for every path in one range."
    )
    inputs: dict[str, InputEntry] = Field(
        description="Logical input name to digest, as read when the job was split."
    )
    products: dict[str, ShardProduct]
    shards: list[ShardRange]
    reuse: list[str] = Field(
        default=[], description="Earlier jobs whose unchanged shard results may be reused."
    )


class Work(Record):
    """What a shard's projection reads. Equal digests mean the same computation."""

    sha256: str = Field(description="Digest over every part.")
    parts: dict[str, str] = Field(
        description="Digest by part: policies, scenarios, each table, the parameters of each "
        "basis, the outputs, the formulas, the engine source and the environment."
    )


class Contribution(Record):
    """`shards/<shard_id>/result/contribution.json`: one shard's stored block contributions.

    `partials.npy` holds float64 `(blocks, paths, aggregate columns, months)`: each logical
    block's per-path sums, in global block order. `slices.npy` holds float64
    `(paths, slices, policies)`."""

    schema_: Literal["avk.shard-contribution/1"] = Field(
        default="avk.shard-contribution/1", alias="schema"
    )
    job_id: str
    shard_id: str
    attempt_id: str
    plan_sha256: str
    product: str
    paths: tuple[int, int]
    blocks: tuple[int, int]
    policies: tuple[int, int]
    kernel_identity: str
    inputs: dict[str, InputEntry] = Field(description="Logical input name to digest, as read.")
    environment: Environment
    environment_sha256: str
    files: list[FileDigest]
    seconds: float = Field(description="Seconds the shard took to project and store.")
    work: Work | None = Field(
        default=None, description="What the shard read; null in records of older engines."
    )
    reused: ReusedShard | None = Field(
        default=None, description="The earlier result this one was copied from, if it was."
    )
    changed: list[str] | None = Field(
        default=None,
        description="With reuse asked for, what kept this shard from taking an earlier result.",
    )


class ShardOutcome(Record):
    """`shards/<shard_id>/outcome.json`: the shard's single outcome. Created exclusively."""

    state: Literal["succeeded", "failed", "cancelled"]
    attempt_id: str
    finished_at: datetime
    error: str | None = None
    contribution: Contribution | None = None


class Conflict(Record):
    """`shards/<shard_id>/conflict.json`: a later attempt computed different bytes for the
    shard. It blocks the combine until the job is split again."""

    attempt_id: str
    detected_at: datetime
    files: list[str] = Field(description="Contribution files whose digests differ.")


class Qualification(Record):
    """A maintainer's record accepting a mixed set of environments for one combine
    (`avk job combine --qualification`). Kept as `shards/qualification.json`."""

    schema_: Literal["avk.shard-qualification/1"] = Field(
        default="avk.shard-qualification/1", alias="schema"
    )
    environments: list[str] = Field(
        min_length=1, description="Accepted environment fingerprints (SHA-256)."
    )
    reference: str = Field(
        description="The single-environment float64 reference the set was qualified against."
    )
    note: str = ""
