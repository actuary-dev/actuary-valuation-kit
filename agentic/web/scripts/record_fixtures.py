"""Record the frontend's offline fixtures from the live agent service (WP8; plan 9, 14).

    uv run python web/scripts/record_fixtures.py            # record (needs the demo workspace)
    uv run python web/scripts/record_fixtures.py --check    # validate the committed recordings
    uv run python web/scripts/record_fixtures.py --views-only --home PATH
    uv run python web/scripts/record_fixtures.py --tuning-only

Recording runs `avk_agents.service.app` in process on the demo workspace that
`avk-agents demo init` builds (`AVK_AGENTS_HOME`), with the offline graph and the three real
servers, and calls its HTTP API exactly as the frontend does. Approved compute runs through the
engine worker, one engine run at a time under the engine lock. Every thread, event, run,
measure value, waterfall, comparison, job and passage in the fixtures is a recorded response.
These edits are made, and all are listed under `recorded` in `threads.json` and
`catalogue.json`:

- thread ids are replaced by stable slugs, so the frontend tests can name them;
- the qualified answer comes from the same graph with a scripted advisory critic, because
  the offline mode has no critic and only a critic's caveats qualify an answer (plan 8.6);
- the thread that waits for its release is read as its reviewer, because the service shows the
  draft and its evidence to nobody else (the offline transport hides them from others);
- the workspace path in recorded run descriptions (the IFRS 17 run's input paths) is replaced
  by `<workspace>`, because it names the recording machine's user. No figure changes.

`--check` needs no workspace: it validates every recorded object against the wire schemas and
checks that the recordings are internally consistent (waterfalls telescope, comparison deltas
are b - a, every cited evidence item is in its thread, and the statuses the frontend needs are
present), and that no fixture records a local user path.

The recordings are kept compressed in `src/mocks/recordings`. The frontend's scripts unpack them
into `src/mocks/fixtures`, which git ignores (`scripts/unpack_recordings.mjs`).
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from pydantic import TypeAdapter

ROOT = Path(__file__).resolve().parents[1] / "src/mocks/recordings"
REQUESTER = {"X-AVK-User": "demo-analyst", "X-AVK-Role": "requester"}
REVIEWER = {"X-AVK-User": "demo-reviewer", "X-AVK-Role": "reviewer"}
RELEASE_NOTE = "release-review: read as its reviewer, who alone sees the draft before release"
Q1 = "What is the primary driver behind the increased reserves in the Unit-Linked (UL) block?"
Q2 = "Why is capital decreasing under IFRS 17 while increasing under Solvency II?"
Q3 = "Why are sensitivities less sensitive on a downward shock compared to an upward shock?"
Q4 = "Why did the unit-linked reserves increase between the last two valuations?"
Q5 = "Why did term reserves increase?"
CRITIC_CAVEAT = (
    "The Solvency II side is a liability-side proxy: read the unmapped line of the bridge as "
    "movement the capital runs do not split, not as an error."
)

# slug, question, tags, the card kind to stop at (None: run to the end), where it is asked:
# "workspace", "critic" (the workspace with a scripted advisory critic) or "planted" (a
# planted-driver book whose chain has not run, so the compute card appears; nothing runs).
THREADS: tuple[tuple[str, str, tuple[str, ...], str | None, str], ...] = (
    ("reserve-movement", Q1, (), None, "workspace"),
    ("compute-review", Q4, (), "approve_compute", "planted"),
    ("capital-bases", Q2, (), None, "critic"),
    ("directional-shocks", Q3, (), None, "workspace"),
    ("missing-term-measure", Q5, (), None, "workspace"),
    (
        "scope-review",
        "How did the unit-linked IFRS 17 CSM move over the roll-forward?",
        (),
        "clarify_scope",
        "workspace",
    ),  # fmt: skip
    ("override-review", Q3, (), "approve_override", "workspace"),
    ("release-review", Q2, ("external",), "release_answer", "workspace"),
)
MEASURES = ("ul.total_reserve", "ul.be_reserve", "ul.unit_reserve", "capital.total")
SEARCHES = ("unit-linked reserve components", "stress capital", "CSM roll-forward", "floor")
WORKSPACE = "<workspace>"
# A user's home directory, also as JSON text writes it (a Windows separator is "\\" there).
LOCAL_PATH = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]|/Users/|/home/")
SCRUB_EDIT = f"descriptions: workspace paths in run settings replaced by {WORKSPACE}"


# Scrubbing --------------------------------------------------------------------------------------


def _scrub(value: Any, home: str) -> Any:
    """The workspace path in `value`'s strings, replaced by `<workspace>`: it names the
    recording machine's user. Numbers and every other string are returned unchanged."""
    if isinstance(value, dict):
        return {key: _scrub(item, home) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item, home) for item in value]
    if isinstance(value, str):
        return value.replace(home, WORKSPACE).replace(home.replace("\\", "/"), WORKSPACE)
    return value


def scrub_descriptions(catalogue: dict[str, Any], home: str) -> bool:
    """Scrub the workspace path from the catalogue's run descriptions in place (the engine
    writes absolute input paths into IFRS 17 run settings). True when anything changed."""
    descriptions = catalogue.get("descriptions") or []
    catalogue["descriptions"] = _scrub(descriptions, home)
    return bool(catalogue["descriptions"] != descriptions)


# Recording --------------------------------------------------------------------------------------


def _scripted_models() -> Any:
    """An advisory critic that always returns one caveat, on the strong tier (plan 8.6)."""
    from langchain_core.language_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult

    from avk_agents.agents.models import ModelFactory

    reply = json.dumps({"downgrade": False, "caveats": [CRITIC_CAVEAT]})

    class AdvisoryCritic(BaseChatModel):
        @property
        def _llm_type(self) -> str:
            return "scripted-advisory-critic"

        def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None,
                      **kwargs: Any) -> ChatResult:  # fmt: skip
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content=reply))])

        def bind_tools(self, tools: Any, **kwargs: Any) -> AdvisoryCritic:
            return self

        def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
            raise NotImplementedError  # the factory then asks for JSON and validates it

    class CriticOnly(ModelFactory):
        """Only the critic runs on the chat model; every other role keeps its offline path
        (the strong tier also serves the planner, the synthesiser and cross-basis)."""

        def uses_llm(self, role: str) -> bool:
            return role == "critic"

    return CriticOnly(provider="offline", chat_models={"strong": AdvisoryCritic()})


def _decide(card: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    kind, allowed = card["kind"], card["allowed_decisions"]
    if kind == "clarify_scope":
        options = card["payload"].get("interpretations") or []
        chosen = next((o for o in options if o.get("default")), options[0] if options else {})
        value = {"choice": str(chosen.get("key") or chosen.get("label") or "")}
        return {"decision": "choice", "value": value}, REQUESTER
    if kind == "release_answer":
        return {"decision": "release"}, REVIEWER
    return {"decision": "approve" if "approve" in allowed else allowed[0]}, REVIEWER


def _settle(client: Any, thread_id: str, timeout: float = 900.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        view: dict[str, Any] = client.get(f"/api/threads/{thread_id}").json()
        if view["summary"]["status"] != "running":
            return view
        if time.monotonic() > deadline:
            raise TimeoutError(f"thread {thread_id} still running")
        time.sleep(0.2)


def _thread(client: Any, question: str, tags: tuple[str, ...], stop: str | None) -> str:
    body = {"question": question, "tags": list(tags)}
    thread_id = str(client.post("/api/threads", json=body, headers=REQUESTER).json()["thread_id"])
    view = _settle(client, thread_id)
    for _ in range(16):
        pending = view.get("pending") or []
        if view["summary"]["status"] != "awaiting_human" or not pending:
            break
        card = pending[0]
        if card["kind"] == stop:
            break
        request, headers = _decide(card)
        request["interrupt_id"] = card["interrupt_id"]
        reply = client.post(f"/api/threads/{thread_id}/resume", json=request, headers=headers)
        reply.raise_for_status()
        view = _settle(client, thread_id)
    return thread_id


def _record_threads(
    app: Any, client: Any, plan: Any
) -> tuple[list[Any], dict[str, Any], dict[str, Any]]:
    """Ask each planned thread; return its view, its events and the passages it retrieved."""
    views, events, passages = [], {}, {}
    for slug, question, tags, stop, _where in plan:
        thread_id = _thread(client, question, tags, stop)
        # Only a reviewer sees the draft and evidence of an answer that waits for its release.
        reader = REVIEWER if stop == "release_answer" else REQUESTER
        view = client.get(f"/api/threads/{thread_id}", headers=reader).json()
        timeline = client.get(f"/api/threads/{thread_id}/events", headers=reader).json()
        if stop is not None and not any(c["kind"] == stop for c in view.get("pending") or []):
            raise RuntimeError(f"{slug}: no {stop} card ({view['summary']['status']})")
        for key, passage in app.state.wiring.ledger.passages(thread_id).items():
            passages[key] = passage.model_dump(mode="json")
        text = json.dumps([view, timeline]).replace(thread_id, slug)
        view, timeline = json.loads(text)
        views.append(view)
        events[slug] = timeline
        status = view["summary"]["status"]
        print(f"  {slug}: {status} {view['summary'].get('verdict') or ''}", flush=True)
    return views, events, passages


def _ok(response: Any) -> Any:
    return response.json() if response.status_code == 200 else None


def _record_catalogue(client: Any, views: list[Any]) -> dict[str, Any]:
    def get(path: str, **params: Any) -> Any:
        return _ok(client.get(path, params=params, headers=REQUESTER))

    runs = get("/api/runs", limit=500)
    descriptions = [d for r in runs if (d := get(f"/api/runs/{r['run_id']}"))]
    values: list[Any] = []
    for run in runs:
        if run.get("kind") == "saved_reference":
            continue
        for measure in MEASURES:
            values += get(f"/api/runs/{run['run_id']}/measures/{measure}") or []
    waterfalls = [
        w for r in runs if r.get("run_type") == "IFRS17"
        if (w := get(f"/api/runs/{r['run_id']}/rollforward"))
    ]  # fmt: skip
    scope = (views[0].get("scope") or {}).get("run_ids", {}) if views else {}
    pair = [scope.get(f"UNIT_LINKED:{role}_valuation") for role in ("opening", "closing")]
    comparisons = []
    if all(pair):  # the Q1 walkthrough's official opening and closing valuations
        for a in pair:
            for b in pair:
                body = {"run_a": a, "run_b": b, "measures": ["ul.total_reserve"], "group_by": []}
                found = _ok(client.post("/api/compare", json=body, headers=REQUESTER))
                if found:
                    comparisons.append(found)
    return {
        "info": get("/api/info"),
        "runs": runs,
        "descriptions": descriptions,
        "measures": get("/api/measures"),
        "measure_values": values,
        "waterfalls": waterfalls,
        "comparisons": comparisons,
        "jobs": get("/api/jobs"),
    }


def _record_views(client: Any) -> dict[str, Any]:
    """Record read-only explorer responses through the in-process HTTP service (plan 12)."""
    from itertools import permutations

    from pydantic import TypeAdapter

    from avk_agents.schemas.provenance import RunRef
    from avk_agents.service.explorer import is_valuation

    def get(path: str, **params: str | int) -> Any:
        # The recording includes existing composite job manifests, independent of who ran them.
        response = client.get(path, params=params, headers=REVIEWER)
        response.raise_for_status()
        return response.json()

    runs = TypeAdapter(list[RunRef]).validate_python(get("/api/runs", kind="engine_run", limit=500))
    singleton = {run.products[0] for run in runs if len(run.products) == 1}
    bases, movement, ladders = [], [], []
    for product in sorted(singleton):
        ladders.append(get("/api/views/ladders", product=product))
        valuations = [r.run_id for r in runs if r.products == (product,) and is_valuation(r)]
        for a, b in permutations(valuations, 2):
            scope = {"product": product, "run_a": a, "run_b": b}
            bases.append(get("/api/views/bases", **scope))
            movement.append(get("/api/views/movement", **scope))
    return {
        "recorded": {
            "source": "avk-agents read-only HTTP views on the demo workspace",
            "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        },
        "bases": bases,
        "ladders": ladders,
        "movement": movement,
    }


def record_tuning() -> None:
    """Record read-only settings with the offline demo world (plan 8, 12 and 14)."""
    from fastapi.testclient import TestClient

    from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
    from avk_agents.config import Settings
    from avk_agents.schemas.tools import Principal
    from avk_agents.schemas.tuning import TuningView
    from avk_agents.service.app import create_app
    from avk_agents.service.wiring import StaticGateway

    with TemporaryDirectory(prefix="avk-tuning-") as home:
        root = Path(home)
        settings = Settings(
            home=root,
            repo_root=Settings.from_env(home=root).repo_root,
            principal=Principal(user_id="demo-analyst", role="requester"),
            model_provider="offline",
        )
        app = create_app(
            settings,
            worker=False,
            start_threads=False,
            static=None,
            tools=StaticGateway(WorldGateway(DemoWorld())),
        )
        with TestClient(app) as client:
            response = client.get("/api/tuning")
            response.raise_for_status()
            view = TuningView.model_validate(response.json())
    write("tuning", view.model_dump(mode="json"))


def record_views(home: Path | None) -> None:
    """Read an existing workspace with the worker and checkpoint recovery disabled (plan 12)."""
    from fastapi.testclient import TestClient

    from avk_agents.config import Settings
    from avk_agents.service.app import create_app

    settings = Settings.from_env(home=home)
    if not settings.runstore.is_dir():
        raise SystemExit(f"No existing run store at {settings.runstore}")
    app = create_app(settings, worker=False, start_threads=False, static=None)
    with TestClient(app) as client:
        data = _record_views(client)
    _check_views(data)
    write("views", data)


def _planted_home(settings: Any) -> Any:
    """A demo book with two changes on one date (curve and lapse), whose chain has a step no
    official run covers, so its compute card appears. A one-change book would not do: every
    step of its chain is one of its official runs, so the AoC deduplicates with no card."""
    import dataclasses

    from avk_agents.evals import datasets
    from avk_agents.evals.books import build_book
    from avk_agents.evals.datasets import PlantedBook
    from avk_agents.jobs.queue import JobQueue

    books = datasets.planted_books()
    for attempt in range(1, 10):
        book = PlantedBook(
            change=f"recorder-two-changes-{attempt}",
            driver="Economic",
            interest_shift=-0.005,
            lapse_multiplier=1.3,
        )
        planted = build_book(settings, books, book, print)
        jobs = JobQueue(planted.jobs_db).list_jobs(limit=1000)
        if not any(row.kind == "aoc" and row.state != "awaiting_approval" for row in jobs):
            return dataclasses.replace(planted, principal=settings.principal)
    raise RuntimeError("no planted book without a completed AoC is left")


def record(home: Path | None) -> None:
    from fastapi.testclient import TestClient

    from avk_agents.config import Settings
    from avk_agents.service.app import create_app
    from avk_agents.service.cli import ensure_docs_index

    settings = Settings.from_env(home=home)
    ensure_docs_index(settings)
    views: list[Any] = []
    events: dict[str, Any] = {}
    passages: dict[str, Any] = {}
    catalogue: dict[str, Any] = {}
    explorer: dict[str, Any] = {}
    for where in ("workspace", "critic", "planted"):
        plan = [entry for entry in THREADS if entry[4] == where]
        place = _planted_home(settings) if where == "planted" else settings
        ensure_docs_index(place)
        models = _scripted_models() if where == "critic" else None
        app = create_app(place, static=None, models=models)
        with TestClient(app) as client:
            found, timelines, retrieved = _record_threads(app, client, plan)
            views += found
            events.update(timelines)
            passages.update(retrieved)
            if where == "workspace":
                catalogue = _record_catalogue(client, found)
                explorer = _record_views(client)
                for query in SEARCHES:
                    for passage in _ok(client.get("/api/docs/search", params={"q": query})) or []:
                        passages.setdefault(passage["passage_id"], passage)
    order = {slug: n for n, (slug, *_rest) in enumerate(THREADS)}
    views.sort(key=lambda view: order[view["summary"]["thread_id"]])
    commit = (catalogue.get("info") or {}).get("engine_build")
    scrubbed = scrub_descriptions(catalogue, str(settings.home))
    threads = {
        "recorded": {
            "source": "avk-agents service (offline graph, real servers) on the demo workspace",
            "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "engine_build": commit,
            "edits": [
                "thread ids replaced by the slugs below",
                "capital-bases: the advisory critic's reply is scripted (no critic offline)",
                "compute-review: asked on a demo book with two basis changes on one date, "
                "whose chain has not run, so its compute card appears (stored chains "
                "deduplicate with no card)",
                RELEASE_NOTE,
                *([SCRUB_EDIT] if scrubbed else []),
            ],
        },
        "suggestions": [Q1, Q2, Q3],
        "threads": views,
        "events": {slug: events[slug] for slug, *_rest in THREADS},
    }
    catalogue = {"recorded": threads["recorded"], **catalogue}
    write("threads", threads)
    write("catalogue", catalogue)
    write("passages", sorted(passages.values(), key=lambda p: p["passage_id"]))
    write("views", explorer)
    check()


def write(name: str, data: Any) -> None:
    text = json.dumps(TypeAdapter(Any).dump_python(data, mode="json"), indent=2,
                      ensure_ascii=False) + "\n"  # fmt: skip
    (ROOT / f"{name}.json.gz").write_bytes(gzip.compress(text.encode(), 9, mtime=0))
    print(f"wrote {name}.json.gz ({len(text) // 1024} KiB)")


# Checking ---------------------------------------------------------------------------------------


def _load(name: str) -> Any:
    return json.loads(gzip.decompress((ROOT / f"{name}.json.gz").read_bytes()))


def _check_views(data: Any) -> None:
    from avk_agents.schemas.provenance import EvidenceItem, seal
    from avk_agents.service.explorer import BasesView, LaddersView, MovementView

    def check_evidence(value: Any) -> None:
        if isinstance(value, dict):
            if "evidence_id" in value and "provenance" in value:
                item = EvidenceItem.model_validate(value)
                if item.shape != "scalar" or seal(item).evidence_id != item.evidence_id:
                    raise ValueError(f"Invalid scalar evidence in views.json: {item.evidence_id}")
            else:
                for entry in value.values():
                    check_evidence(entry)
        elif isinstance(value, list):
            for entry in value:
                check_evidence(entry)

    for name, schema in (
        ("bases", BasesView),
        ("ladders", LaddersView),
        ("movement", MovementView),
    ):
        keys = set()
        for raw in data[name]:
            view = schema.model_validate(raw)
            key = (view.product, getattr(view, "run_a", None), getattr(view, "run_b", None))
            if key in keys:
                raise ValueError(f"duplicate {name} recording for {key}")
            keys.add(key)
            check_evidence(raw)


def check() -> None:
    from avk_agents.schemas.data import Waterfall
    from avk_agents.schemas.docs import Passage
    from avk_agents.schemas.provenance import EvidenceItem, RunRef, SavedRunRef
    from avk_agents.schemas.service import JobView, ServiceInfo, ThreadEvent, ThreadView
    from avk_agents.schemas.tools import ComparisonResult, RunDescription
    from avk_agents.schemas.tuning import TuningView

    problems: list[str] = []
    for path in sorted(ROOT.glob("*.json.gz")):
        if LOCAL_PATH.search(gzip.decompress(path.read_bytes()).decode()):
            problems.append(f"{path.name}: a local user path is recorded; scrub it")
    threads, catalogue, passages = _load("threads"), _load("catalogue"), _load("passages")
    views = [ThreadView.model_validate(view) for view in threads["threads"]]
    for slug, timeline in threads["events"].items():
        for event in timeline:
            ThreadEvent.model_validate(event)
            if event["thread_id"] != slug:
                problems.append(f"event of {event['thread_id']} under {slug}")
    statuses = {(v.summary.status, v.summary.verdict) for v in views}
    for needed in (("answered", "pass"), ("answered", "qualified")):
        if needed not in statuses:
            problems.append(f"no {needed} thread")
    if not any(v.summary.status == "insufficient_evidence" for v in views):
        problems.append("no insufficient_evidence thread")
    kinds = {card.kind for v in views for card in v.pending}
    for kind in ("approve_compute", "clarify_scope", "approve_override", "release_answer"):
        if kind not in kinds:
            problems.append(f"no pending {kind} card")
    for question in threads["suggestions"]:
        found = next((v for v in views if v.summary.question == question), None)
        if found is None or found.summary.status != "answered":
            problems.append(f"suggestion not answered first: {question}")
    for view in views:
        held = {item.evidence_id for item in view.evidence}
        if view.answer is not None:
            missing = set(view.answer.evidence_ids) - held
            if missing:
                problems.append(f"{view.summary.thread_id}: answer cites {sorted(missing)[:2]}")
            bridge = view.answer.extra.get("aoc_waterfall")
            if bridge is not None:
                problems += _telescopes(Waterfall.model_validate(bridge), view.summary.thread_id)
    ServiceInfo.model_validate(catalogue["info"])
    TypeAdapter(list[RunRef | SavedRunRef]).validate_python(catalogue["runs"])
    for description in catalogue["descriptions"]:
        RunDescription.model_validate(description)
    for item in catalogue["measure_values"]:
        EvidenceItem.model_validate(item)
    for waterfall in catalogue["waterfalls"]:
        problems += _telescopes(Waterfall.model_validate(waterfall), "catalogue")
    for comparison in catalogue["comparisons"]:
        for row in ComparisonResult.model_validate(comparison).rows:
            a, b, d = row.a.value, row.b.value, row.delta.value
            if a is None or b is None or d is None or abs((b - a) - d) > 1e-6 * max(1.0, abs(b)):
                problems.append(f"comparison {row.measure}: delta is not b - a")
    for name in ("runs", "descriptions", "measure_values", "waterfalls", "comparisons", "jobs"):
        if not catalogue[name]:
            problems.append(f"catalogue has no {name}")
    for job in catalogue["jobs"]:
        JobView.model_validate(job)
    for passage in passages:
        Passage.model_validate(passage)
    if (ROOT / "views.json.gz").is_file():
        _check_views(_load("views"))
    TuningView.model_validate(_load("tuning"))
    if problems:
        raise SystemExit("fixture problems:\n  " + "\n  ".join(problems))
    print(f"fixtures valid: {len(views)} threads, {len(catalogue['runs'])} runs, "
          f"{len(passages)} passages")  # fmt: skip


def _telescopes(waterfall: Any, where: str) -> list[str]:
    values = [step.value for step in waterfall.steps]
    if not waterfall.closes:
        return [f"{where}: {waterfall.measure} waterfall does not close"]
    if None in values or len(values) < 2:
        return [f"{where}: {waterfall.measure} waterfall has missing values"]
    gap = sum(values[:-1]) - values[-1]
    allowed = 1e-6 * max(abs(v) for v in values) + 1e-5
    return [] if abs(gap) <= allowed else [f"{where}: {waterfall.measure} gap {gap}"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--views-only", action="store_true")
    mode.add_argument(
        "--tuning-only", action="store_true", help="record tuning on the offline demo world"
    )
    parser.add_argument("--home", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.check:
        check()
    elif args.views_only:
        record_views(args.home)
    elif args.tuning_only:
        record_tuning()
    else:
        record(args.home)
        record_tuning()
    return 0


if __name__ == "__main__":
    sys.exit(main())
