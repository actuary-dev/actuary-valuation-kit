"""Serve where one amount of a completed Studio run comes from.

Whether policies are shown is fixed by `AVK_OPERATOR_VISIBILITY` when the studio starts, as on
the Operations screen: a request cannot widen it.
"""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query

from avk import api
from avk.ui import logic
from avk.ui.studio import movers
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
            raise HTTPException(
                409, "This run is not completed. Open a completed run to trace a figure."
            )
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

    @routes.get("/api/runs/{run_id}/weights")
    def weights(
        run_id: str,
        product: str,
        measure: str,
        step: Annotated[int, Query(ge=0)],
        case: str = "Base",
        other: str | None = None,
        other_case: str = "Base",
        top: Annotated[int, Query(ge=1, le=25)] = 10,
    ) -> dict[str, Any]:
        """The policies with the largest part of one figure, or with `other`, of its change from
        that run and case. `reason` says why there are none."""
        if visibility != "policy":
            return {"reason": "Policies are not shown on this server."}
        measure = api.column_name(measure)
        asked = [(run_id, case)] if other is None else [(other, other_case), (run_id, case)]
        if any(store.meta(key).status != "completed" for key, _ in asked):
            raise HTTPException(
                409, "This run is not completed. Open a completed run to see its policies."
            )
        try:
            files = [
                movers.by_policy(
                    store.run_dir(key),
                    product,
                    None if name == "Base" else name,
                    measure,
                    step,
                )
                for key, name in asked
            ]
            if other is None:
                return movers.heaviest(files[0], measure, top)
            found = movers.compare(files[0], files[1], measure, additive=True)
        except ValueError as error:
            return {"reason": str(error)}
        bridge = found["bridge"]
        total = None if bridge is None else sum(value or 0.0 for value in bridge.values())
        rows = [{"id": row["id"], "value": row["diff"]} for row in found["rows"][:top]]
        listed = sum(row["value"] or 0.0 for row in rows)
        return {
            "policies": found["matched"] + found["only_a"] + found["only_b"],
            "total": total,
            "other": None if total is None else total - listed,
            "rows": rows,
        }

    return routes
