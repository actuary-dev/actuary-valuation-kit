"""The studio's operator endpoints under /api/operator: validate a book, run it as a
governed, research or plain job in the job store, watch, resume or cancel it, compare base
and shock, trace an amount to its policies, download the redacted run record and keep the
approval register.

Every answer comes from `avk.ui.logic` and `avk.api`. The job store and the approval register
default to `AVK_JOB_STORE` and `AVK_APPROVALS`, as `avk job` and `avk operator` read them, and a
request may name others. What the operator may see below an aggregate amount is set only by
`AVK_OPERATOR_VISIBILITY` when the studio starts: a request cannot widen it.
"""

import math
from datetime import date
from typing import Any, Literal

import polars as pl
from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, Field

from avk import api
from avk.ui import logic


class Places(BaseModel):
    # "register" would shadow BaseModel.register: the field keeps the name only on the wire.
    store: str | None = None
    approvals: str | None = Field(None, alias="register")


class ValidateRequest(Places):
    run_file: str
    root: str | None = None


class LaunchRequest(ValidateRequest):
    mode: Literal["governed", "research", "plain"] = "governed"
    basis: str | None = "be"


class CompareRequest(Places):
    job_id: str
    other: str | None = None
    base_scenario: str = "Base"
    shock_scenario: str | None = None
    step: int = Field(1, ge=0)
    changed_only: bool = True


class TraceRequest(Places):
    job_id: str
    product: str
    measure: str
    scenario: str = "Base"
    step: int = Field(1, ge=0)
    policy: str | None = None


class RecordRequest(Places):
    job_id: str
    compare: CompareRequest | None = None
    trace: TraceRequest | None = None


class ApproveRequest(Places):
    target: str
    by: str
    products: list[str]
    bases: list[str]
    effective_from: date
    name: str | None = None
    supersedes: str | None = None


class RevokeRequest(Places):
    decision_id: str
    by: str
    reason: str


def _clean(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, date):
        return value.isoformat()
    return value


def records(frame: pl.DataFrame) -> dict[str, Any]:
    """A table as columns and rows of JSON values (a non-finite number becomes null)."""
    return {
        "columns": frame.columns,
        "rows": [[_clean(value) for value in row] for row in frame.iter_rows()],
    }


def router() -> APIRouter:
    config = logic.settings()
    routes = APIRouter(prefix="/api/operator")

    def store_of(places: Places | None = None, store: str | None = None) -> str:
        return (places.store if places else None) or store or config.store

    def register_of(places: Places | None = None, register: str | None = None) -> str:
        return (places.approvals if places else None) or register or config.register

    def comparison(body: CompareRequest) -> api.Comparison:
        return api.compare_jobs(
            body.job_id,
            body.other or None,
            store=store_of(body),
            base_scenario=body.base_scenario,
            shock_scenario=body.shock_scenario or None,
            step=body.step,
        )

    def trace(body: TraceRequest) -> api.Trace:
        return api.trace_amount(
            body.job_id,
            store=store_of(body),
            product=body.product,
            measure=body.measure,
            step=body.step,
            scenario=body.scenario,
            policy=body.policy or None,
            visibility=config.visibility,
        )

    @routes.get("/settings")
    def settings() -> dict[str, Any]:
        return {
            "store": config.store,
            "register": config.register,
            "visibility": config.visibility,
            "first_measure": logic.FIRST_MEASURE,
        }

    @routes.post("/validate")
    def validate(body: ValidateRequest) -> dict[str, Any]:
        checked = logic.validate(body.run_file, body.root)
        assumptions = (
            list(logic.assumption_lines(body.run_file, register_of(body))) if checked.ok else []
        )
        return {"ok": checked.ok, "lines": list(checked.lines), "assumptions": assumptions}

    @routes.post("/jobs")
    def launch(body: LaunchRequest) -> dict[str, Any]:
        job_id, message = logic.launch(
            body.run_file,
            mode=body.mode,
            basis=body.basis,
            store=store_of(body),
            register=register_of(body),
            root=body.root,
        )
        return {"job_id": job_id, "message": message}

    @routes.get("/jobs")
    def jobs(store: str | None = None) -> dict[str, Any]:
        return records(logic.jobs(store_of(store=store)))

    @routes.get("/jobs/{job_id}")
    def job(job_id: str, store: str | None = None, register: str | None = None) -> dict[str, Any]:
        where = store_of(store=store)
        found = logic.progress(job_id, where)
        data: dict[str, Any] = {
            "job_id": job_id,
            "state": found.state,
            "stage": found.stage,
            "tables": found.tables,
            "done": found.done,
            "text": found.text,
            "fraction": found.fraction,
            "governance": list(
                logic.governance_lines(job_id, where, register_of(register=register))
            ),
            "scenarios": [],
            "products": [],
        }
        if found.state == "succeeded":
            manifest = api.job_manifest(job_id, store=where)
            data["scenarios"] = list(manifest["run"]["scenarios"]) or ["Base"]
            data["products"] = list(manifest["run"]["products"])
        return data

    @routes.post("/jobs/{job_id}/resume")
    def resume(job_id: str, store: str | None = None) -> dict[str, Any]:
        status = api.resume_job(job_id, store=store_of(store=store), detach=True)
        return {"job_id": status.job_id, "state": status.state}

    @routes.post("/jobs/{job_id}/cancel")
    def cancel(job_id: str, store: str | None = None) -> dict[str, Any]:
        status = api.cancel_job(job_id, store=store_of(store=store))
        return {"job_id": status.job_id, "state": status.state}

    @routes.post("/compare")
    def compare(body: CompareRequest) -> dict[str, Any]:
        found = comparison(body)
        first = logic.first_measure(found.rows)
        headline = None
        if first is not None:
            row = found.row(found.rows["Product"][0], first)
            headline = {
                "measure": first,
                "base": _clean(row["Base"]),
                "shock": _clean(row["Shock"]),
                "change": _clean(row["Change"]),
            }
        return {
            "lines": list(logic.side_lines(found)),
            "stale": found.stale,
            "headline": headline,
            "table": records(logic.comparison_table(found, changed_only=body.changed_only)),
        }

    @routes.get("/measures")
    def measures(product: str) -> dict[str, Any]:
        dictionary = api.output_dictionary([product])
        found = dictionary.filter(pl.col("Table") != "seriatim")["Output"].to_list()
        names = [name for name in found if name != "Projection_Step"]
        default = logic.FIRST_MEASURE if logic.FIRST_MEASURE in names else (names or [None])[0]
        return {"measures": names, "default": default}

    @routes.post("/trace")
    def trace_route(body: TraceRequest) -> dict[str, Any]:
        found = trace(body)
        policies = records(found.policies) if found.policies is not None else None
        return {
            "lines": list(logic.trace_lines(found)),
            "trace": found.as_dict(),
            "policies": policies,
        }

    @routes.post("/record")
    def record(body: RecordRequest) -> Response:
        data = logic.record_bytes(
            body.job_id,
            store=store_of(body),
            register=register_of(body),
            comparison=comparison(body.compare) if body.compare else None,
            trace=trace(body.trace) if body.trace else None,
        )
        return Response(
            data,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{body.job_id}-record.json"'},
        )

    @routes.get("/approvals")
    def approvals(register: str | None = None) -> dict[str, Any]:
        return records(logic.history_table(register_of(register=register)))

    @routes.post("/approvals")
    def approve(body: ApproveRequest) -> dict[str, Any]:
        decision = api.approve_assumption_set(
            body.target,
            by=body.by,
            products=[p.strip() for p in body.products if p.strip()],
            bases=[b.strip() for b in body.bases if b.strip()],
            effective_from=body.effective_from,
            name=body.name or None,
            supersedes=body.supersedes or None,
            register=register_of(body),
        )
        return {
            "decision_id": decision.decision_id,
            "message": f"{decision.decision_id}: approved {decision.version}",
        }

    @routes.post("/approvals/revoke")
    def revoke(body: RevokeRequest) -> dict[str, Any]:
        revoked = api.revoke_approval(
            body.decision_id, by=body.by, reason=body.reason, register=register_of(body)
        )
        return {
            "decision_id": revoked.decision_id,
            "message": f"{revoked.decision_id}: revoked {revoked.revokes}",
        }

    return routes
