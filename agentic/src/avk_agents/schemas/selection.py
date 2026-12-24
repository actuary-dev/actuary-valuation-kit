"""The requested pair and the identities checked when it was accepted."""

from datetime import date
from typing import Literal

from .provenance import Frozen, RunId, RunType, Sha256

SelectionSource = Literal["request", "thread", "question", "clarified"]


class RunSelection(Frozen):
    kind: Literal["run_pair"]
    product: str
    opening_run_id: RunId
    closing_run_id: RunId
    workspace_id: str | None = None
    measure: str | None = None
    basis: str | None = None
    opening_fingerprint: Sha256 | None = None
    closing_fingerprint: Sha256 | None = None


class BoundRun(Frozen):
    run_id: RunId
    run_type: RunType
    valuation_date: date
    template_id: str | None
    fingerprint: Sha256


class BoundSelection(Frozen):
    selection: RunSelection
    opening: BoundRun
    closing: BoundRun
    source: SelectionSource
    digest: Sha256
