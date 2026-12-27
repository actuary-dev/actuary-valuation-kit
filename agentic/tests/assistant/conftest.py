"""A Studio with canned answers, so that the conversation is tested without the engine."""

from __future__ import annotations

import json
import tempfile
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
from avk import api
from avk.ui.studio import movers
from fastapi import FastAPI
from fastapi.testclient import TestClient

from avk_agents.assistant import cards
from avk_agents.assistant.loop import Assistant
from avk_agents.assistant.providers import FileKeys, Providers
from avk_agents.assistant.routes import router
from avk_agents.assistant.studio import Session, Studio, StudioError

Json = dict[str, Any]
BASE, WORSE = "20260101-100000-aaaa", "20260102-100000-bbbb"
PROFIT, RESERVE, BEL = (
    "MCEV_PVFP_BE",
    "CASHFLOWS_GROSS_RESERVE_PP_RESERVING",
    "MCEV_BEL_BE",
)
TERM: Json = {
    "policy_table": "policies_term",
    "code": "TERM",
    "label": "Term",
    "family": "protection",
    "measurement_model": "GMM",
    "supported_shocks": ["expense", "inflation", "interest", "lapse", "mortality"],
    "tables": [
        {
            "name": "mortality",
            "category": "Mortality and morbidity",
            "kinds": ["age_sex"],
            "units": ["probability"],
        },
        {
            "name": "lapse_rates_term",
            "category": "Persistency",
            "kinds": ["year_channel"],
            "units": ["probability"],
        },
    ],
    "parameters": ["Inflation", "Reserving Method"],
    "outputs": [{"source": "renewal_expenses"}],
    "headline_metrics": [RESERVE, BEL, PROFIT],
    "headline_step": 1,
    "seriatim": [PROFIT, BEL],
    "seriatim_steps": {PROFIT: 0, BEL: 0},
}
UNIT_LINKED = TERM | {"code": "UNIT_LINKED", "label": "Unit Linked", "tables": []}


def values(scale: float) -> Json:
    return {RESERVE: 300.0 * scale, BEL: 1_000_000.0 / scale, PROFIT: 800_000.0 / scale}


def headline(case: str, scale: float) -> Json:
    file = f"{'' if case == 'Base' else case + '/'}TERM_{case}_aggregate_output.csv"
    return {"file": file, "product": "TERM", "case": case, "step": 1, "values": values(scale)}


class FakeStudio(Studio):
    """Two finished runs of one book. A started run finishes at once and doubles as evidence of
    what was asked for: `started` holds every setup that ran."""

    def __init__(self, home: Path) -> None:
        self.home, self.made = home, []
        self.held: dict[str, Json] = {}
        self.started: list[Json] = []
        self.checked: list[Json] = []
        self.digest = "d1"  # of the book as it is now
        self.made_at = {"folder": str(home / "new")}  # where an invented book goes
        self.takes_cases = True
        self.policy_step = 1  # 0 when the engine cannot work policy values out at the headline
        self.drifted = 1.0  # another number: result files that changed after the run
        self.outcome = "completed"  # how a run ends
        self.workspaces = [{"id": "book", "name": "Demo Term", "created": "2026-01-01"}]
        self._add(BASE, "Base", [], scale=1.0)
        self._add(WORSE, "More deaths", [], scale=1.25, changes=1)

    def _add(
        self, run_id: str, label: str, cases: list[str], *, scale: float, changes: int = 0
    ) -> Json:
        meta = {
            "id": run_id,
            "label": label,
            "workspace": "book",
            "run_file": "valuation.json",
            "run_type": "Sensitivities" if cases else "Valuation",
            "products": ["TERM"],
            "valuation_date": "2025-12-31",
            "status": self.outcome,
            "stage": self.outcome,
            "changes": changes,
            "digest": "changed" if changes else self.digest,
            "currency": "INR",
            "error": "",
            "job": "",
        }
        lines = [headline("Base", scale)]
        lines += [headline(case, scale * (1 + 0.1 * n)) for n, case in enumerate(cases, 1)]
        files = [
            {
                "path": line["file"].replace("aggregate", "seriatim"),
                "kind": "seriatim",
                "product": "TERM",
                "case": line["case"],
            }
            for line in lines
        ]
        self.held[run_id] = {
            "run": meta,
            "headline": lines,
            "files": files,
            "changes": ["x"] * changes,
            "setup": {"workspace": "book", "run_file": "valuation.json"},
            "drift": [],
            "run_file": {"Cases": [{"Name": case} for case in cases]},
        }
        return meta

    def session(self) -> Session:
        return self

    async def only_own(self, *_: Any, **__: Any) -> None:
        """Its books have no folder."""

    async def products(self) -> dict[str, Json]:
        return {"TERM": TERM, "UNIT_LINKED": UNIT_LINKED}

    async def movers(self, run: str, **given: Any) -> Json:
        """Compared as the server does, from the files this double hands out."""
        with tempfile.TemporaryDirectory() as folder:
            sides = [
                await self.download(run, given["path"], Path(folder) / "a.csv"),
                await self.download(given["other"], given["other_path"], Path(folder) / "b.csv"),
            ]
            additive = cards.measures("TERM")[given["column"]].summable
            seen = movers.compare(sides[0], sides[1], given["column"], None, additive=additive)
        return seen | {"step": self.policy_step, "headline_step": 1}

    async def get(self, path: str, /, **params: Any) -> Any:
        if path.endswith("/movers"):
            return await self.movers(path.split("/")[-2], **params)
        if path == "/api/workspaces":
            return {"workspaces": self.workspaces}
        if path.endswith("/runfiles"):
            return {
                "run_files": [
                    {
                        "file": "valuation.json",
                        "run_type": "Valuation",
                        "products": ["TERM"],
                        "cases": False,
                        "roll_forward": False,
                        "problem": None,
                    }
                ]
            }
        if path == "/api/import/products":
            fields = asdict(api.import_fields("TERM"))["fields"]
            return {"products": [{"product": "TERM", "fields": fields, "parts": []}]}
        if path == "/api/runs":
            newest = sorted(self.held.values(), key=lambda run: str(run["run"]["id"]), reverse=True)
            return {"runs": [run["run"] for run in newest]}
        if path.endswith("/table"):
            if params["name"] == "lapse_rates_term":
                rows: list[list[Any]] = [[year, 0, 0.05] for year in range(1, 11)]
                return {
                    "columns": ["year", "channel", "value"],
                    "dtypes": {"year": "int", "channel": "int", "value": "float"},
                    "total": len(rows),
                    "rows": rows,
                    "editable": True,
                }
            rows = [[age, sex, 0.001 * age] for age in range(20, 101) for sex in ("female", "male")]
            return {
                "columns": ["age", "field", "value"],
                "dtypes": {"age": "int", "field": "text", "value": "float"},
                "total": len(rows),
                "rows": rows,
                "editable": True,
            }
        if path.endswith("/pair"):
            return {"blocked": False, "checks": []}
        if path.endswith("/trace"):
            return {
                "amount": 1_000_000.0,
                "expression": "nxt(pv_mcev_net_cf, 0)",
                "owner": "MarketConsistentValue",
                "components": [{"name": "pv_mcev_net_cf", "description": "Later cash"}],
                "tables": [{"name": "mortality"}],
            }
        if path.endswith("/series"):
            if "Scenario" not in params["columns"]:  # cash flows, which this double does not hold
                return {}
            values = [float(1000 - n) for n in range(48)]
            return {"Projection_Step": list(range(48)), params["columns"][-1]: values}
        if path.startswith("/api/jobs/"):
            return {"status": "completed", "result": self.made_at}
        if path.startswith("/api/runs/") and path.removeprefix("/api/runs/") in self.held:
            return self.held[path.removeprefix("/api/runs/")]
        raise StudioError("There is no such thing.", 404)

    async def post(self, path: str, body: Json) -> Any:
        self.started.append({"path": path, **body})
        if path == "/api/workspaces/demo":
            self.workspaces.append(
                {"id": "new", "name": "Demo", "created": "2026-02-01"} | self.made_at
            )
        if path == "/api/packs/":
            return self._pack(body)
        return {"id": "job", "job": {"id": "job"}}

    def _pack(self, body: Json) -> Json:
        """The files of a review pack that a report reads."""
        folder = self.home / "packs" / "pack1"
        folder.mkdir(parents=True, exist_ok=True)
        pair = "reference" in body
        rows = ["name,role" + (",against_a" if pair else "")]
        for name, role, state in (
            ("run file", "run file", "changed"),
            ("policies_term", "policy data", "same"),
            ("mortality", "assumption", "changed"),
        ):
            rows.append(f"{name},{role}" + (f",{state}" if pair else ""))
        (folder / "inputs.csv").write_text("\n".join(rows), encoding="utf-8")
        found = [{"severity": "review", "rule": "r", "message": "Look here.", "remedy": "Do it."}]
        (folder / "findings.json").write_text(json.dumps(found), encoding="utf-8")
        ties = [{"name": "policies read", "status": "ties"}]
        return {"id": "pack1", "digest": "abc123", "controls": ties}

    async def check(self, setup: Json) -> Json:
        self.checked.append(setup)
        settings = setup.get("settings") or {}
        if settings.get("Run_Type") == "Sensitivities" and not self.takes_cases:
            raise StudioError("TERM supports the Valuation run type only")
        return {
            "id": "scope",
            "digest": self.digest,
            "work": {"policies": 200},
            "timing": {"low": 2, "high": 5.5},
        }

    async def start(self, scope: str, digest: str, setup: Json) -> Json:
        self.started.append(setup)
        cases = [case["Name"] for case in (setup.get("settings") or {}).get("Cases") or ()]
        run_id = f"2026020{len(self.started)}-100000-cccc"
        scale = 1.0 if self.takes_cases else 1.0 + 0.05 * len(self.started)
        return self._add(run_id, setup["label"], cases, scale=scale, changes=len(cases))

    async def download(self, run_id: str, path: str, target: Path) -> Path:
        for line in self.held[run_id]["headline"]:
            if line["file"] == path:
                held = {name: value * self.drifted for name, value in line["values"].items()}
                names, numbers = ",".join(held), ",".join(map(repr, held.values()))
                target.write_text(
                    f"Projection_Step,{names}\n0{',0' * len(held)}\n1,{numbers}\n", encoding="utf-8"
                )
                return target
        held = self.held[run_id]["headline"][0]["values"]
        lines = [f"P{n},{held[PROFIT] * n / 10},{held[BEL] * n / 10}" for n in range(1, 5)]
        head = f"Policy_Number,{PROFIT},{BEL}\n"
        target.write_text(head + "\n".join(lines), encoding="utf-8")
        return target


@pytest.fixture(autouse=True)
def no_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """The movement command refuses at once here; the engine test runs the real one."""
    refuse = "import sys; sys.exit('MovementError: these runs have no files')"
    monkeypatch.setattr("avk_agents.assistant.comparing.RUN_AVK", refuse)


@pytest.fixture
def studio(tmp_path: Path) -> FakeStudio:
    return FakeStudio(tmp_path)


@pytest.fixture
def no_providers(tmp_path: Path) -> Providers:
    return Providers(tmp_path / "a", keys=FileKeys(tmp_path / "a" / "k.json"), environment={})


@pytest.fixture
def assistant(studio: FakeStudio, no_providers: Providers, tmp_path: Path) -> Assistant:
    return Assistant(studio, tmp_path / "a", providers=no_providers)


Events = list[tuple[str, Json]]


def read(text: str) -> Events:
    """A server-sent stream as its events."""
    found = []
    for part in text.strip().split("\n\n"):
        if part.startswith(":"):  # sent now and then, so that the connection stays open
            continue
        event, _, data = part.partition("\n")
        assert event.startswith("event: ") and data.startswith("data: ")
        found.append((event.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return found


class Talk:
    """One conversation over HTTP, as the screen holds it."""

    def __init__(self, client: TestClient) -> None:
        self.http = client
        self.thread = client.post("/api/assistant/threads", json={}).json()["thread_id"]

    def say(self, text: str, **context: str) -> Events:
        body = {"text": text, "context": context}
        answer = self.http.post(f"/api/assistant/threads/{self.thread}/messages", json=body)
        assert answer.status_code == 200, answer.text
        assert answer.headers["content-type"].startswith("text/event-stream")
        return read(answer.text)

    def decide(self, proposal: Json, decision: str, changes: list[Json] | None = None) -> Events:
        body: Json = {"decision": decision} | ({"changes": changes} if changes else {})
        answer = self.http.post(f"/api/assistant/proposals/{proposal['id']}", json=body)
        assert answer.status_code == 200, answer.text
        return read(answer.text)

    def replay(self) -> list[Json]:
        held = self.http.get(f"/api/assistant/threads/{self.thread}").json()
        return list(held["messages"])


@pytest.fixture
def talk(assistant: Assistant) -> Iterator[Talk]:
    app = FastAPI()
    app.include_router(router(assistant))
    with TestClient(app) as client:
        yield Talk(client)


def of(events: Events, name: str) -> list[Json]:
    return [data for event, data in events if event == name]


def said(events: Events) -> str:
    return "".join(data["delta"] for data in of(events, "text"))
