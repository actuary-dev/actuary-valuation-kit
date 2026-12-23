"""Serve where one amount of a completed Studio run comes from.

Whether policies are shown is fixed by `AVK_OPERATOR_VISIBILITY` when the studio starts, as on
the Operations screen: a request cannot widen it.
"""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query

from avk import api
from avk.ui import logic
from avk.ui.studio.store import Store


def router(store: Store) -> APIRouter:
    routes = APIRouter()
    visibility = logic.settings().visibility

    @routes.get("/api/runs/{run_id}/trace")
    def trace(
        run_id: str,
        product: str,
        measure: str,
        step: Annotated[int | None, Query(ge=0)] = None,
        case: str = "Base",
        path: str | None = None,
        policy: str | None = None,
        top: Annotated[int, Query(ge=1, le=100)] = 10,
    ) -> dict[str, Any]:
        """The source, formula, components, tables and policies behind one amount."""
        if store.meta(run_id).status != "completed":
            raise HTTPException(409, "Trace an amount of a completed run.")
        try:
            found = api.trace_run(
                store.run_dir(run_id) / "output",
                product=product,
                measure=measure,
                step=step,
                case=case,
                path=path,
                policy=policy,
                visibility=visibility,
                top=top,
            )
        except api.AvkError as error:
            raise HTTPException(422, str(error)) from error
        return found.as_dict()

    return routes
