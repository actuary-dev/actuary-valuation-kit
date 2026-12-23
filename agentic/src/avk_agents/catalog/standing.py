"""Read a stored run's standing from its lineage and signed basis decisions."""

from datetime import UTC, datetime
from json import JSONDecodeError

from avk_agents.catalog.run_store import RunStore
from avk_agents.jobs.decisions import DecisionBook
from avk_agents.jobs.ingest import lineage
from avk_agents.schemas.decisions import Standing


def run_standing(store: RunStore, decisions: DecisionBook, run_id: str) -> Standing:
    """Only a current reviewer basis approval can confer official standing."""
    at = datetime.now(UTC)
    designated = False
    for receipt in decisions.for_run(run_id):
        if receipt.permission == "basis" and receipt.decision == "approve":
            designated = True
            if decisions.check(
                receipt.decision_id, "basis", receipt.subject_sha256, "reviewer", at
            )[0]:
                return "official"
    try:
        recorded = lineage(store, run_id).get("standing")
    except (JSONDecodeError, OSError):
        return "research"
    return "research" if designated or recorded == "research" else "unrecorded"
