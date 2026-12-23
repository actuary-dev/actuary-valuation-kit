"""Frozen scopes: what a run will value, checked once, approved and then used unchanged.

    home/drafts/<session>/scopes/<id>/   run.json, setup.json, changes.json, inputs/
                                         the composed run, as the person checked it
                                         frozen.json  its setup, stamps and approval
                                         job/         the check and its result
    home/submitted/<id>/                 the same files, for a job in a job store

A check composes the setup into a folder of its own and resolves the engine's run scope: one
digest over every setting, input, output choice and the engine build. The person approves that
digest to spend the computing time; it is not an approval of the assumptions. A run, a rerun and
a submitted job get a copy of the folder with the digest pinned in the run file, so the engine
refuses to project if anything in it changed. Editing the setup, or a file it reads, makes the
scope stale.

A scope belongs to a browser session, like the drafts it comes from, and is removed with it.
"""

import hashlib
import json
import math
import shutil
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from avk import api
from avk.ui import logic
from avk.ui.studio.compose import ComposeError, Setup, base_path, compose, named_files
from avk.ui.studio.drafts import DraftStore, session_token
from avk.ui.studio.jobs import Job, JobManager
from avk.ui.studio.store import RunMeta, Store, new_id, now, read_json, stamps, write_json

AGAIN = "Check and approve it again."


class FreezeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    setup: Setup


class ApproveScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digest: str
    by: str = Field("", max_length=120)  # as typed: the studio does not verify who it is
    setup: Setup | None = None  # what the page shows now; without it, the stored draft


class SubmitScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digest: str
    setup: Setup | None = None
    mode: Literal["governed", "research", "plain"] = "governed"
    basis: str | None = "be"
    store: str | None = None
    approvals: str | None = Field(None, alias="register")


class ScopeRefused(Exception):
    """The scope cannot be used as asked; the message says what to do."""


# What a setup and a composed folder are ------------------------------------------------------


def setup_digest(store: Store, setup: Setup) -> str:
    """One digest of a person's setup and the run file it edits. The label is not part of it."""
    data = setup.model_dump(exclude={"label"})
    if setup.policies is not None:
        data["policies"] = sorted(set(setup.policies))
    data["base"] = hashlib.sha256(base_path(store, setup).read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def input_files(config: Path) -> list[str]:
    """The input tables a run file names itself, known before it is checked."""
    return [str(info.path) for info in api.describe_run(config).inputs if info.path]


def _moved(node: Any, source: Path, target: Path) -> Any:
    """Every path inside `source` as the same path inside `target`."""
    if isinstance(node, dict):
        return {key: _moved(value, source, target) for key, value in node.items()}
    if isinstance(node, list):
        return [_moved(value, source, target) for value in node]
    if isinstance(node, str) and Path(node).is_relative_to(source):
        return str(target / Path(node).relative_to(source))
    return node


def copy_frozen(source: Path, target: Path, digest: str) -> dict[str, Any]:
    """Copy a composed folder to `target`, pinned to `digest`; returns its settings. The digest
    does not depend on where the files lie, so the copy is the same scope."""
    target.mkdir(parents=True, exist_ok=True)
    for name in ("setup.json", "changes.json", "scope.json"):
        if (source / name).is_file():
            shutil.copyfile(source / name, target / name)
    if (source / "inputs").is_dir():
        shutil.copytree(source / "inputs", target / "inputs")
    content = api.read_run_file_content(source / "run.json")
    settings = _moved(content.settings, source.resolve(), target.resolve())
    settings.update(Output_path=str(target / "output"), Scope_Digest=digest)
    write_json(target / "run.json", api.spell_run_file(settings, content.version))
    return dict(settings)


# How much work it is -------------------------------------------------------------------------


def workload(scope: dict[str, Any]) -> dict[str, int]:
    """The projection's size: at most `policy_months`, since policies can end sooner."""
    months = int(scope["projection_term"]) * 12
    paths = scope["paths"]
    own = scope.get("case_inputs", {})
    cases = scope["cases"] or ["Base"]
    points = sum(  # a case can value policies of its own
        n * int(paths[code]["count"])
        for name in cases
        for code, n in own.get(name, scope)["policies"].items()
    )
    detailed = scope["outputs"]["per_policy_month"]
    return {
        "policies": sum(scope["policies"].values()),
        "months": months,
        "projections": len(cases) * (1 + len(scope["stresses"])),
        "policy_months": points * months * (1 + len(scope["stresses"])),
        "detail_rows": points * months if detailed else 0,
    }


def timing(work: int, scope: dict[str, Any], runs: Iterable[RunMeta]) -> dict[str, Any] | None:
    """Seconds to expect, from the completed run of the same kind that is closest in size.

    Part of a run's time does not grow with its size, so the answer is the range between that
    run's time and the same time in proportion. None when nothing comparable has been run."""
    comparable = [
        run
        for run in runs
        if run.status == "completed"
        and run.run_type == scope["run_type"]
        and run.products == list(scope["products"])
        and run.seconds > 0
        and run.policy_months > 0
    ]
    if not comparable or work <= 0:
        return None
    nearest = min(comparable, key=lambda run: abs(math.log(work / run.policy_months)))
    share = work / nearest.policy_months
    return {
        "low": round(nearest.seconds * min(1.0, share), 1),
        "high": round(nearest.seconds * max(1.0, share), 1),
        "run": nearest.id,
        "label": nearest.label,
        "seconds": nearest.seconds,
        "policy_months": nearest.policy_months,
    }


# The scopes of a session ----------------------------------------------------------------------


class ScopeStore:
    """The current frozen scope of each run file a session works on."""

    def __init__(self, store: Store, drafts: DraftStore, jobs: JobManager) -> None:
        self.store = store
        self.drafts = drafts
        self.jobs = jobs
        self.lock = threading.RLock()

    def _root(self, token: str | None) -> Path:
        return self.drafts.require(token) / "scopes"

    def _folder(self, token: str | None, scope_id: str) -> Path:
        root = self._root(token)
        # Compared with the folders that exist, so an identifier is never used as a path.
        if scope_id not in {path.name for path in (root.iterdir() if root.is_dir() else ())}:
            raise KeyError("This check no longer exists. Check the run again.")
        return root / scope_id

    def _held(self, token: str | None) -> list[tuple[Path, dict[str, Any]]]:
        root = self._root(token)
        found = []
        for folder in sorted(root.iterdir(), reverse=True) if root.is_dir() else ():
            data = read_json(folder / "frozen.json")
            if isinstance(data, dict):
                found.append((folder, data))
        return found

    def freeze(self, token: str | None, setup: Setup) -> dict[str, Any]:
        """Compose the setup and start checking it. It replaces the run file's earlier scope."""
        with self.lock:
            for folder, data in self._held(token):
                if (data["workspace"], data["run_file"]) == (setup.workspace, setup.run_file):
                    self._stop(data)
                    shutil.rmtree(folder, ignore_errors=True)
            folder = self._root(token) / f"{time.time_ns():x}-{new_id()[-4:]}"
            folder.mkdir(parents=True)
            try:
                before = setup_digest(self.store, setup)
                compose(self.store, setup, folder)
                data = {
                    "id": folder.name,
                    "workspace": setup.workspace,
                    "run_file": setup.run_file,
                    "label": setup.label,
                    "created": now(),
                    "setup": before,
                    "stamps": stamps(
                        [*input_files(folder / "run.json"), *named_files(self.store, setup)]
                    ),
                    "approval": None,
                }
                job = self.jobs.submit(
                    "freeze",
                    {"config": str(folder / "run.json")},
                    label=f"Check {setup.run_file}",
                    folder=folder / "job",
                )
            except Exception:
                shutil.rmtree(folder, ignore_errors=True)
                raise
            write_json(folder / "frozen.json", data | {"job": job.id})
            return self.view(token, folder.name, setup)

    def _stop(self, data: dict[str, Any]) -> None:
        if self._job(data) is not None:
            self.jobs.stop(data["job"])

    def _job(self, data: dict[str, Any]) -> Job | None:
        job = self.jobs.get(data["job"]) if data.get("job") in self.jobs.jobs else None
        return job if job is not None and job.status in ("queued", "running") else None

    def latest(
        self, token: str | None, workspace: str, run_file: str, setup: Setup | None = None
    ) -> dict[str, Any] | None:
        for _, data in self._held(token):
            if (data["workspace"], data["run_file"]) == (workspace, run_file):
                return self.view(token, data["id"], setup)
        return None

    def view(self, token: str | None, scope_id: str, setup: Setup | None = None) -> dict[str, Any]:
        """The scope as the screens show it. `setup` is what the person sees now; without it
        the stored draft is compared."""
        folder = self._folder(token, scope_id)
        data = read_json(folder / "frozen.json", {})
        result = read_json(folder / "job" / "result.json", None)
        job = self._job(data)
        state = "checking" if job else "interrupted" if result is None else "failed"
        seen: dict[str, Any] = {
            "id": scope_id,
            "state": state,
            "stage": job.stage if job else "",
            "workspace": data["workspace"],
            "run_file": data["run_file"],
            "label": data["label"],
            "created": data["created"],
            "changes": read_json(folder / "changes.json", []),
            "digest": None,
            "scope": None,
            "summaries": [],
            "notes": [],
            "work": None,
            "timing": None,
            "approval": None,
            "stale": self._stale(token, folder, data, setup),
            "error": "",
        }
        if job is None and result is not None and not result.get("ok"):
            seen["error"] = f"{result.get('error', '')}: {result.get('message', '')}"
        if job is None and result is not None and result.get("ok"):
            scope = result["scope"]
            work = workload(scope)
            seen.update(
                state="ready",
                digest=result["digest"],
                scope={key: value for key, value in scope.items() if key != "settings"},
                summaries=result["summaries"],
                notes=result["notes"],
                work=work,
                timing=timing(work["policy_months"], scope, self.store.runs()),
                approval=data["approval"],
            )
        return seen

    def _stale(
        self, token: str | None, folder: Path, data: dict[str, Any], setup: Setup | None
    ) -> list[str]:
        """What changed since the check, as far as it shows without reading the inputs. The
        engine compares their contents before it projects, whatever this says."""
        name = data["run_file"]
        if setup is not None and (setup.workspace, setup.run_file) != (data["workspace"], name):
            return [f"This check is of {name}, not of {setup.run_file}."]
        current = setup or self.drafts.setup(token, data["workspace"], name)
        reasons = []
        try:
            if setup_digest(self.store, current) != data["setup"]:
                reasons.append(f"The setup or {name} was edited after this check.")
        except (ComposeError, KeyError, OSError):
            reasons.append(f"{name} can no longer be read.")
        # The check adds the files that only a case, stress set or generator names. A stamp taken
        # before the check comes first: it also shows an edit made while the check was reading.
        result = read_json(folder / "job" / "result.json", None) or {}
        known = result.get("stamps", {}) | data["stamps"]
        found = stamps(known)
        moved = sorted({Path(key).name for key in known if found.get(key) != known[key]})
        if moved:
            named = ", ".join(moved[:5]) + (f" and {len(moved) - 5} more" if moved[5:] else "")
            reasons.append(f"Input files changed after this check: {named}.")
        return reasons

    def approve(self, token: str | None, scope_id: str, body: ApproveScope) -> dict[str, Any]:
        with self.lock:
            seen = self.view(token, scope_id, body.setup)
            self._usable(seen, body.digest)
            path = self._folder(token, scope_id) / "frozen.json"
            approval = {"digest": body.digest, "by": body.by.strip(), "at": now()}
            write_json(path, read_json(path, {}) | {"approval": approval})
            return seen | {"approval": approval}

    @staticmethod
    def _usable(seen: dict[str, Any], digest: str) -> None:
        if seen["state"] == "checking":
            raise ScopeRefused("The check has not finished.")
        if seen["state"] != "ready":
            raise ScopeRefused(f"The check did not pass. {AGAIN}")
        if digest != seen["digest"]:
            raise ScopeRefused(f"Another check replaced the one on screen. {AGAIN}")
        if seen["stale"]:
            raise ScopeRefused(" ".join([*seen["stale"], AGAIN]))

    def take(
        self, token: str | None, scope_id: str, digest: str, target: Path, setup: Setup | None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Copy an approved, current scope to `target`; returns its view and its settings."""
        with self.lock:
            seen = self.view(token, scope_id, setup)
            self._usable(seen, digest)
            if not seen["approval"]:
                raise ScopeRefused("Approve what this run will value before it starts.")
            folder = self._folder(token, scope_id)
            settings = copy_frozen(folder, target, digest)
            result = read_json(folder / "job" / "result.json", {})
            write_json(
                target / "scope.json",
                {"digest": digest, "approval": seen["approval"], "scope": result["scope"]},
            )
            return seen, settings

    def submit(self, token: str | None, scope_id: str, body: SubmitScope) -> dict[str, Any]:
        """Launch the approved scope in a job store, with the digest the person approved."""
        config = logic.settings()
        approval = self.view(token, scope_id, body.setup)["approval"]
        if body.mode == "governed" and approval and not approval["by"]:
            raise ScopeRefused("A governed job needs a name on its approval. Approve it again.")
        target = self.store.home / "submitted" / new_id()
        seen, _ = self.take(token, scope_id, body.digest, target, body.setup)
        job_id, message = logic.launch(
            str(target / "run.json"),
            mode=body.mode,
            basis=body.basis,
            store=body.store or config.store,
            register=body.approvals or config.register,
        )
        if job_id is None:
            shutil.rmtree(target, ignore_errors=True)
        else:
            write_json(
                target / "submission.json",
                {
                    "job_id": job_id,
                    "mode": body.mode,
                    "workspace": seen["workspace"],
                    "run_file": seen["run_file"],
                    "submitted": now(),
                },
            )
        return {"job_id": job_id, "message": message, "digest": body.digest}


def router(scopes: ScopeStore) -> APIRouter:
    routes = APIRouter(prefix="/api/scopes")

    def token(request: Request) -> str | None:
        return session_token(request, scopes.store.home)

    @routes.post("")
    def freeze(request: Request, body: FreezeRequest) -> dict[str, Any]:
        return scopes.freeze(token(request), body.setup)

    @routes.get("")
    def latest(request: Request, workspace: str, file: str) -> dict[str, Any]:
        return {"scope": scopes.latest(token(request), workspace, file)}

    @routes.get("/{scope_id}")
    def one(request: Request, scope_id: str) -> dict[str, Any]:
        return scopes.view(token(request), scope_id)

    @routes.post("/{scope_id}/approve")
    def approve(request: Request, scope_id: str, body: ApproveScope) -> dict[str, Any]:
        return scopes.approve(token(request), scope_id, body)

    @routes.post("/{scope_id}/submit")
    def submit(request: Request, scope_id: str, body: SubmitScope) -> dict[str, Any]:
        return scopes.submit(token(request), scope_id, body)

    return routes
