"""Provenance model shared by every tool result (AGENTIC_ECOSYSTEM_PLAN.md section 5).

Every figure an agent may cite is an `EvidenceItem` whose `Provenance` names the runs, the
output files and their digests, and the query or function that produced it. Identifiers are
content-addressed: the same content always gives the same id.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
RunId = Annotated[str, Field(pattern=r"^run_[0-9a-f]{16}$")]  # first 16 hex of the spec hash
EvidenceId = Annotated[str, Field(pattern=r"^ev_[0-9a-f]{12}$")]
RunType = Literal[
    "Valuation",
    "Sensitivities",
    "StressCapital",
    "IFRS17",
    "TechnicalProvisions",
    "USReserves",
    "USAnnuityReserves",
    "USGAAP",
    "SolvencyII",
]
Unit = Literal[
    "currency",
    "fraction",
    "percent_points",
    "basis_points",
    "lives",
    "count",
    "months",
    "ratio",
    "duration",
]
Basis = Literal["reserving", "be", "mc", "ifrs_current", "ifrs_locked", "none"]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class InputDigest(Frozen):
    logical_name: str | None  # e.g. "lapse_rates_ul"; None for the run file itself
    path: str  # path inside the run store, never a user home path
    sha256: Sha256 | None  # None only for an unreadable input on a failed run (audit-trail.md)


class RunRef(Frozen):
    """A run executed by the engine and ingested from its output folder."""

    run_id: RunId
    run_type: RunType
    products: tuple[str, ...]
    valuation_date: date
    status: Literal["completed", "failed"]
    engine_version: str  # run_record.json "engine_version"; not unique per build (G11)
    engine_build: Sha256  # SHA-256 of the installed avk wheel, recorded by the worker
    engine_commit: str | None  # source commit when built from a checkout
    kernel_identities: dict[str, str]  # product code -> 64-hex identity
    spec_sha256: Sha256  # canonical run identity (section 6.1; M0: see catalog.ingest)
    config_sha256: Sha256  # materialised run file bytes
    assumption_set_id: str | None  # registry id, e.g. "ul-be-2025H2@3"
    inputs: tuple[InputDigest, ...]
    cases: tuple[str, ...]
    stresses: tuple[str, ...]
    purpose: str  # free text from the requester, shown in governance views
    parent_run_ids: tuple[RunId, ...] = ()  # AoC chains and shock ladders
    created_at: datetime
    template_id: str | None = None  # registered template version used to materialise the run
    template_lineage: str | None = None  # stable lineage shared by comparable template versions


class SavedRunRef(Frozen):
    """An approved reference result (tests/saved/demo) catalogued without re-running it.

    Saved reporting tables carry no run_record.json, so nothing about the producing engine
    build is claimed: a saved reference is identified by its manifest entries and file digests.
    """

    run_id: RunId
    kind: Literal["saved_reference"] = "saved_reference"
    run_type: RunType
    products: tuple[str, ...]
    mode: str  # demo mode folder: valuation, cases, capital, measurement or rollforward
    source: str  # repository-relative folder, e.g. "tests/saved/demo/10000/TERM/valuation"
    reference: str  # the manifest's "reference" statement
    seed: int
    policies: int
    manifest_sha256: Sha256
    files: tuple[InputDigest, ...]  # saved tables and digests, relative to `source`
    cases: tuple[str, ...]


class Provenance(Frozen):
    run_ids: tuple[RunId, ...]
    source_files: tuple[InputDigest, ...]  # output files read, with digests
    query_sql: str | None = None  # exact DuckDB text executed
    query_sha256: Sha256 | None = None
    function: str | None = None  # e.g. "avk_agents.analytics.sensitivity.convexity"
    function_version: str | None = None  # package version plus git sha
    arguments_sha256: Sha256 | None = None  # canonical JSON of arguments
    # Derived items (run_analytic): parent evidence ids and the exact arguments, so the audit gate
    # (A4) can recompute the item. Both are left out of the id hash while empty, which keeps the
    # ids of non-derived items unchanged.
    parents: tuple[str, ...] = ()
    arguments: dict[str, Any] | None = None
    tool: str  # "actuarial-data-mcp/get_measure@1.0.0"
    computed_at: datetime
    result_sha256: Sha256  # canonical JSON of the returned values


class EvidenceItem(Frozen):
    evidence_id: EvidenceId  # derived from result_sha256 (content-addressed)
    label: str  # human label, e.g. "UL total reserve, reserving basis, step 1"
    measure: str | None  # semantic measure key (section 6.2) or output column
    basis: Basis = "none"
    step: int | None = None
    filters: dict[str, str] = {}
    unit: Unit
    sign_convention: str  # key into the sign registry, e.g. "liability_positive"
    shape: Literal["scalar", "vector", "table"]
    value: float | None = None  # scalar
    vector: tuple[float | None, ...] | None = None
    table_ref: str | None = None  # catalogue view materialised under the evidence id
    provenance: Provenance


def canonical_json(value: Any) -> bytes:
    """Sorted keys, no whitespace, shortest round-trip floats; NaN and infinity refused."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_id_for(spec_sha256: str) -> str:
    return "run_" + spec_sha256[:16]


def result_sha256(
    *,
    value: float | None = None,
    vector: tuple[float | None, ...] | None = None,
    table_ref: str | None = None,
) -> str:
    """Digest of the returned values only (the Provenance `result_sha256`)."""
    payload = {"value": value, "vector": list(vector) if vector is not None else None}
    return sha256_hex(canonical_json({**payload, "table_ref": table_ref}))


_UNSEALED = "ev_000000000000"


def seal(item: EvidenceItem) -> EvidenceItem:
    """Give an evidence item its content-addressed id.

    The id hashes the whole claim (label, measure, basis, step, filters, unit, sign, values and
    provenance) except `computed_at`, so a re-run of the same query on the same immutable
    files gives the same id. Hashing the values alone, as plan section 5 sketches, would give
    two different measures that both equal 0.0 the same id.
    """
    body = item.model_dump(mode="json", exclude={"evidence_id"})
    provenance = body["provenance"]
    del provenance["computed_at"]
    if not provenance["parents"]:
        del provenance["parents"]
    if provenance["arguments"] is None:
        del provenance["arguments"]
    return item.model_copy(update={"evidence_id": "ev_" + sha256_hex(canonical_json(body))[:12]})


def unsealed_id() -> str:
    """Placeholder id for an item that `seal` will replace."""
    return _UNSEALED
