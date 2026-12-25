"""The audit gate's `Verifier`, implemented over the tool gateway (interfaces.md sections 5-6).

The audit (`governance.audit.audit`) re-checks evidence through trusted tools, never through the
ledger copy it is checking:

- `refetch` (A3) re-issues the call that first produced the item: `get_measure` rereads the
  source files and reruns the query, `compare_runs` and the other data tools likewise;
- `recompute` (A4) re-issues the `run_analytic` call that derived the item, so the analytic is
  re-run from its parents in the server's evidence cache;
- `run_ref` (A3, A8) asks the engine for the run (`get_run`), falling back to the saved
  references of `list_runs`;
- `passage` (A10) rereads the passage (`get_passage`).

Each answer picks, among the re-issued call's items, the one with the same claim: label,
measure, basis, step, filters, unit, sign convention and shape. The values are then compared by
the audit with the parity classes. The producing call of every evidence id is recorded by the
tool-result guard (`evidence_origins` in the graph state); `bind` gives the verifier the
origins of one thread. The verifier's own calls bypass the question's tool-call budget and the
ledger: they check the answer, they are not part of it.

A bound verifier serves one audit. It re-issues each distinct producing call once and finds
every item that call produced in the same fresh result (WP17): a `compare_runs` over many
capital modules is re-read once per audit, not once per cited item. Nothing is kept between
audits, so each audit still rereads the current sources.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from avk_agents.agents.gateway import ToolCallFailed, ToolGateway, evidence_in, validate
from avk_agents.agents.tools import DATA, DOCS, ENGINE
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.provenance import EvidenceItem, RunRef, SavedRunRef, canonical_json
from avk_agents.schemas.tools import ToolError

CLAIM_FIELDS = ("label", "measure", "basis", "step", "filters", "unit", "sign_convention", "shape")


def same_claim(a: EvidenceItem, b: EvidenceItem) -> bool:
    return a.provenance.run_ids == b.provenance.run_ids and all(
        getattr(a, key) == getattr(b, key) for key in CLAIM_FIELDS
    )


class GatewayVerifier:
    """`governance.audit.Verifier` over the tool gateway."""

    def __init__(
        self,
        gateway: ToolGateway,
        origins: Mapping[str, Mapping[str, Any]] | None = None,
        *,
        memo: bool = False,
    ) -> None:
        self.gateway = gateway
        self.origins = dict(origins or {})
        # The fresh evidence of the calls re-issued by this (bound) verifier, by call.
        self._fresh: dict[bytes, list[EvidenceItem] | ToolError] | None = {} if memo else None

    def bind(self, origins: Mapping[str, Mapping[str, Any]]) -> GatewayVerifier:
        """A verifier for one audit of one thread: each producing call is re-issued once."""
        return GatewayVerifier(self.gateway, origins, memo=True)

    async def _producing(self, origin: Mapping[str, Any]) -> list[EvidenceItem] | ToolError:
        """The re-issued producing call's evidence, or its `ToolError` (once per call)."""
        key = canonical_json(
            {"server": origin["server"], "tool": origin["tool"], "arguments": origin["arguments"]}
        )
        if self._fresh is not None and key in self._fresh:
            return self._fresh[key]
        try:
            value = await self._call(origin["server"], origin["tool"], origin["arguments"])
            fresh: list[EvidenceItem] | ToolError
            fresh = value if isinstance(value, ToolError) else evidence_in(value)
        except ToolCallFailed as failed:
            fresh = failed.error
        if self._fresh is not None:
            self._fresh[key] = fresh
        return fresh

    async def _call(self, server: str, tool: str, arguments: Mapping[str, Any]) -> Any:
        return validate(server, tool, await self.gateway.call(server, tool, dict(arguments)))

    async def _reissue(self, item: EvidenceItem) -> EvidenceItem | ToolError:
        origin = self.origins.get(item.evidence_id)
        if origin is None:
            return ToolError(code="not_found", message="the producing call is not recorded")
        found = await self._producing(origin)
        if isinstance(found, ToolError):
            return found
        for fresh in found:
            if same_claim(item, fresh):
                return fresh
        return ToolError(code="not_found", message="the re-issued call no longer has the item")

    async def refetch(self, item: EvidenceItem) -> EvidenceItem | ToolError:
        return await self._reissue(item)

    async def recompute(
        self, item: EvidenceItem, parents: Mapping[str, EvidenceItem]
    ) -> EvidenceItem | ToolError:
        del parents  # the server resolves them from its evidence cache by id
        return await self._reissue(item)

    async def run_ref(self, run_id: str) -> RunRef | SavedRunRef | None:
        try:
            ref = await self._call(ENGINE, "get_run", {"run_id": run_id})
            if isinstance(ref, RunRef):
                return ref
        except ToolCallFailed:
            pass
        try:
            saved = await self._call(DATA, "list_runs", {"kind": "saved_reference", "limit": 500})
        except ToolCallFailed:
            return None
        return next((r for r in saved if isinstance(r, SavedRunRef) and r.run_id == run_id), None)

    async def passage(self, passage_id: str) -> Passage | None:
        try:
            found = await self._call(DOCS, "get_passage", {"passage_id": passage_id})
        except ToolCallFailed:
            return None
        return found if isinstance(found, Passage) else None
