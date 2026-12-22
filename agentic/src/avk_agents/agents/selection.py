"""Pure rules shared by the explorer, intake and scope resolution."""

import re
from collections.abc import Sequence

from avk_agents.schemas.provenance import RunRef, canonical_json, sha256_hex
from avk_agents.schemas.selection import BoundRun, BoundSelection, RunSelection, SelectionSource
from avk_agents.schemas.tools import TemplateRef

RUN_ID = re.compile(r"\brun_[0-9a-f]{16}\b", re.I)
LATEST = re.compile(
    r"\b(?:last two valuations|latest valuations?|since the previous valuation)\b", re.I
)


def identity(ref: RunRef) -> BoundRun:
    fields = ref.model_dump(
        mode="json",
        include={
            "spec_sha256",
            "config_sha256",
            "engine_build",
            "kernel_identities",
            "assumption_set_id",
            "inputs",
        },
    )
    return BoundRun(
        run_id=ref.run_id,
        run_type=ref.run_type,
        valuation_date=ref.valuation_date,
        template_id=ref.template_id,
        fingerprint=sha256_hex(canonical_json(fields)),
    )


def selection_digest(selection: RunSelection, a: BoundRun, b: BoundRun) -> str:
    return sha256_hex(
        canonical_json(
            {
                "selection": selection.model_dump(
                    mode="json", exclude={"opening_fingerprint", "closing_fingerprint"}
                ),
                "opening": a.model_dump(mode="json"),
                "closing": b.model_dump(mode="json"),
            }
        )
    )


def bind(
    selection: RunSelection, opening: RunRef, closing: RunRef, source: SelectionSource
) -> BoundSelection:
    a, b = identity(opening), identity(closing)
    return BoundSelection(
        selection=selection,
        opening=a,
        closing=b,
        source=source,
        digest=selection_digest(selection, a, b),
    )


def official_ids(templates: Sequence[TemplateRef]) -> set[str] | None:
    return {
        t.source_run_id
        for t in templates
        if t.run_type == "Valuation" and t.source_run_id and not t.counterfactual_of
    } or None


def invalid_pair(
    selection: RunSelection, a: RunRef, b: RunRef, officials: set[str] | None
) -> str | None:
    if (a.run_id, b.run_id) != (selection.opening_run_id, selection.closing_run_id):
        return "The selected runs could not be verified."
    if a.run_id == b.run_id:
        return "Choose different opening and closing runs."
    if any(r.products != (selection.product,) for r in (a, b)):
        return "Both runs must be for the selected product."
    if any(
        r.run_type != "Valuation"
        or r.status != "completed"
        or r.parent_run_ids
        or (officials is not None and r.run_id not in officials)
        for r in (a, b)
    ):
        return "Both runs must be completed official valuations."
    if a.valuation_date > b.valuation_date:
        return "The opening valuation must not be dated after the closing valuation."
    return None


def matches_by_date(runs: Sequence[RunRef], anchor: RunRef, run_type: str) -> list[RunRef]:
    """Prefer the same template and allow missing template ids in older workspaces."""
    if anchor.run_type == run_type:
        return [anchor]
    matches = [
        r
        for r in runs
        if r.run_type == run_type
        and r.valuation_date == anchor.valuation_date
        and r.products == anchor.products
        and r.status == "completed"
        and not r.parent_run_ids
    ]
    exact = [r for r in matches if anchor.template_id and r.template_id == anchor.template_id]
    return exact or [r for r in matches if not (anchor.template_id and r.template_id)]


def by_date(runs: Sequence[RunRef], anchor: RunRef, run_type: str) -> RunRef | None:
    matches = matches_by_date(runs, anchor, run_type)
    return matches[0] if len(matches) == 1 else None
