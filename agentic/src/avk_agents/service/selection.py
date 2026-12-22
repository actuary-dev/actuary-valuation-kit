"""Bind only runs the caller can read in this workspace."""

import json
from uuid import uuid4

from avk_agents.agents.gateway import ToolCallFailed, ToolGateway, validate
from avk_agents.agents.selection import RUN_ID, bind, identity, invalid_pair, official_ids
from avk_agents.agents.tools import ENGINE
from avk_agents.config import Settings
from avk_agents.schemas.provenance import RunRef, canonical_json, sha256_hex
from avk_agents.schemas.selection import BoundSelection, RunSelection, SelectionSource
from avk_agents.schemas.service import AskRequest
from avk_agents.schemas.tools import Principal

from .wiring import acting_as

RESELECT = "The selection could not be verified in this workspace. Please select the runs again."


class SelectionError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def workspace_id(settings: Settings) -> str:
    """Publish a complete file exactly once, even across concurrent first requests."""
    if settings.workspace_id:
        return settings.workspace_id
    if settings.database_url:
        from psycopg.conninfo import conninfo_to_dict

        from avk_agents.storage.postgres import SCHEMA

        parts = conninfo_to_dict(settings.database_url)
        identity = [
            parts.get("host", ""),
            parts.get("port") or "5432",
            parts.get("dbname", ""),
            SCHEMA,
        ]
        return sha256_hex(canonical_json(identity))[:20]
    path = settings.home / "workspace.json"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        key = uuid4().hex
        temp = path.with_name(f".workspace-{key}.tmp")
        try:
            temp.write_bytes(canonical_json({"workspace_id": key}))
            try:
                path.hardlink_to(temp)
            except FileExistsError:
                pass
        finally:
            temp.unlink(missing_ok=True)
    value = json.loads(path.read_bytes())["workspace_id"]
    if not isinstance(value, str) or not value:
        raise ValueError("Invalid workspace identity.")
    return value


async def resolve_selection(
    request: AskRequest,
    previous: BoundSelection | None,
    principal: Principal,
    gateway: ToolGateway,
    workspace: str,
) -> BoundSelection | None:
    """Check caller expectations and preserve identities when a pair is resubmitted."""
    inherited = previous if request.selection is None else None
    selection = inherited.selection if inherited else request.selection
    ids = list(dict.fromkeys(RUN_ID.findall(request.question.lower())))
    if selection is None and len(ids) != 2:
        return None
    if selection:
        if selection.workspace_id is not None and selection.workspace_id != workspace:
            raise SelectionError(409, RESELECT)
        if not principal.may_see(selection.product):
            if inherited:
                raise SelectionError(409, RESELECT)
            raise SelectionError(403, "This product is outside your access.")
        requested = [selection.opening_run_id, selection.closing_run_id]
    else:
        requested = ids
    refs: list[RunRef] = []
    with acting_as(principal):
        try:
            for key in requested:
                raw = await gateway.call(ENGINE, "get_run", {"run_id": key})
                ref: RunRef = validate(ENGINE, "get_run", raw)
                if ref.run_id != key or not all(principal.may_see(p) for p in ref.products):
                    raise (
                        SelectionError(409, RESELECT)
                        if inherited
                        else SelectionError(404, "Run not found.")
                    )
                refs.append(ref)
            if selection is None:
                refs.sort(key=lambda r: (r.valuation_date, r.created_at))
                if len(refs[0].products) != 1:
                    raise SelectionError(422, "Choose valuations for a single product.")
                selection = RunSelection(
                    kind="run_pair",
                    product=refs[0].products[0],
                    opening_run_id=refs[0].run_id,
                    closing_run_id=refs[1].run_id,
                )
            raw = await gateway.call(ENGINE, "list_templates", {"product": selection.product})
            officials = official_ids(validate(ENGINE, "list_templates", raw))
        except ToolCallFailed:
            if inherited:
                raise SelectionError(409, RESELECT) from None
            raise SelectionError(404, "Run not found.") from None
    a, b = refs
    same_pair = previous and [a.run_id, b.run_id] == [
        previous.opening.run_id,
        previous.closing.run_id,
    ]
    for current, expected, stored in (
        (a, selection.opening_fingerprint, previous.opening if previous else None),
        (b, selection.closing_fingerprint, previous.closing if previous else None),
    ):
        if expected is not None:
            if identity(current).fingerprint != expected:
                raise SelectionError(409, RESELECT)
        elif same_pair and identity(current) != stored:
            raise SelectionError(409, RESELECT)
    problem = invalid_pair(selection, a, b, officials)
    if problem:
        if inherited:
            raise SelectionError(409, RESELECT)
        raise SelectionError(422, problem)
    if set(ids) - set(requested):
        raise SelectionError(422, "The question names a run outside the selected pair.")
    source: SelectionSource = (
        "thread" if inherited else "request" if request.selection else "question"
    )
    bound = bind(selection.model_copy(update={"workspace_id": workspace}), a, b, source)
    if inherited and inherited.model_copy(update={"source": "thread"}) != bound:
        raise SelectionError(409, RESELECT)
    return bound
