"""Replay the pre-WP5 catalogue recipe on the saved demo (plan §§8.6 and 9.1)."""

import asyncio
from collections.abc import Mapping
from pathlib import Path

import pytest

from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.catalog.ingest import ingest_saved
from avk_agents.catalog.measures import Resolver
from avk_agents.catalog.run_store import RunStore, file_sha256
from avk_agents.governance.audit import AuditScope, audit
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.plan import Draft
from avk_agents.schemas.provenance import EvidenceItem, RunRef, SavedRunRef
from avk_agents.schemas.tools import ToolError
from tests.conftest import MANIFEST, REPOSITORY, SAVED


class _ResolverReplay:
    """Exercise the Verifier contract against real read-only queries in a temporary catalogue."""

    def __init__(self, resolver: Resolver) -> None:
        self.resolver = resolver

    def refetch(self, item: EvidenceItem) -> EvidenceItem | ToolError:
        store = self.resolver.store
        if any(
            file_sha256(store.root / file.path) != file.sha256
            for file in item.provenance.source_files
        ):
            return ToolError(code="not_found", message="Saved source digest differs")
        assert item.measure is not None
        [run_id] = item.provenance.run_ids
        return self.resolver.get_measure(
            run_id,
            item.measure,
            product=item.filters["product"],
            case=item.filters["case"],
            folder=item.filters.get("folder"),
        )

    def recompute(
        self,
        item: EvidenceItem,
        parents: Mapping[str, EvidenceItem],
    ) -> EvidenceItem | ToolError:
        assert not parents  # The existing catalogue owns this registered measure's recipe.
        return self.refetch(item)

    def run_ref(self, run_id: str) -> RunRef | SavedRunRef:
        return self.resolver.store.ref(run_id)

    def passage(self, passage_id: str) -> Passage | None:
        return None


@pytest.mark.integration
def test_existing_saved_measure_replay(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "store")
    catalog = Catalog(store)
    ref = ingest_saved(
        store,
        SAVED / "UNIT_LINKED" / "valuation",
        MANIFEST,
        REPOSITORY,
        catalog=catalog,
    )
    resolver = Resolver(catalog)
    item = resolver.get_measure(ref.run_id, "ul.gf_reserve_floor_bite")
    held = resolver.get_measure(ref.run_id, "ul.gf_reserve_held")
    dcf = resolver.get_measure(ref.run_id, "ul.gf_reserve_dcf")
    # The floor bite is the held reserve minus the unfloored DCF, at the same step and basis.
    assert held.value is not None and dcf.value is not None
    assert item.value == held.value - dcf.value
    assert item.provenance.parents == ()
    draft = Draft(
        markdown="The amount held above the unfloored reserve was {{E:"
        + item.evidence_id
        + "|money}}."
    )
    passages: dict[str, Passage] = {}
    args = (
        draft,
        (),
        {item.evidence_id: item},
        passages,
        _ResolverReplay(resolver),
        AuditScope(products=("UNIT_LINKED",), run_ids={"base": ref.run_id}),
    )
    report = asyncio.run(audit(*args))
    assert report.verdict == "pass", report
    # Edit only the ingested copy, never the saved reference.
    (store.root / item.provenance.source_files[0].path).write_bytes(b"changed")
    failed = asyncio.run(audit(*args))
    assert {check.check for check in failed.checks if not check.passed} >= {"A3", "A4"}
