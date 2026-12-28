"""The builds of one workspace: started, followed, revised, enabled and put aside.

Each build has a folder `<workspace>/builds/<id>/` with its state, its events and the starting
files it is compared with. The product itself is an ordinary package in `extensions/`."""

import difflib
import json
import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

from avk_agents.builder import engine, label
from avk_agents.builder.described import Described
from avk_agents.builder.loop import Build, Limits, Loop, Model, State
from avk_agents.plugs.ask import Make, Shaped, model_for
from avk_agents.plugs.plug import PlugError
from avk_agents.plugs.store import Job, Plugs
from avk_agents.plugs.talk import ModelError

LONGEST_BRIEF = 20_000  # characters
PATIENCE = 20.0  # seconds to wait for a running build to stop
NO_MODEL = (
    "No AI model is connected. Choose one on the AI page. You can also make a product by hand: run "
    "`avk extend new my-product --from TERM` and follow docs/extending.md."
)


def writer(
    plugs: Plugs, make: Make = model_for, job: Job = "write", name: str | None = None
) -> Shaped:
    """The AI that writes products, or `ModelError` with what the person can do."""
    try:
        connection = plugs.connection(name, job="write")
    except PlugError as error:
        raise ModelError(str(error)) from error
    if connection is None:
        raise ModelError(plugs.missing(name, job="write") or NO_MODEL)
    return Shaped(connection, make, job)


def seconds_of(plugs: Plugs, make: Make = model_for) -> list[Model]:
    """Who works the figures out again, as the person chose: nobody, the writer in a fresh
    conversation, or other AIs."""
    jobs = plugs.jobs()
    if jobs.second == "none":
        return []
    if jobs.second == "fresh":
        return [writer(plugs, make, "check")]
    found: list[Model] = []
    for name in jobs.check:
        try:
            found.append(writer(plugs, make, "check", name))
        except ModelError as error:
            held = plugs.held().get(name)
            found.append(Absent(held.name if held else name, error.told))
    return found


class Absent:
    """An AI that was chosen and cannot be asked now. The build goes on without its figures."""

    def __init__(self, label: str, why: str) -> None:
        self.label, self.why = label, why

    def ask(self, *_: Any) -> NoReturn:
        raise ModelError(self.why)


def _who(model: Model, seconds: Sequence[Model]) -> str:
    """Who does what in a build, for the person's yes."""
    names = [again.label for again in seconds]
    if not names:
        return f"{model.label} writes it, and nobody works the figures out again."
    if names == [model.label]:
        return f"{model.label} writes it, and works the figures out again in a fresh conversation."
    lacking = "".join(f" {a.label} cannot be asked now. {a.why}" for a in seconds
                      if isinstance(a, Absent))  # fmt: skip
    return f"{model.label} writes it. {' and '.join(names)} work the figures out again.{lacking}"


class BuildError(Exception):
    """The request cannot be done now. The message is for the person."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


class Builds:
    def __init__(
        self,
        workspace: Path,
        *,
        model: Callable[[], Model] | None = None,
        seconds: Callable[[], Sequence[Model]] | None = None,
        limits: Limits | None = None,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        plugs = Plugs(self.workspace / "assistant")
        self.model = model or (lambda: writer(plugs))
        self.seconds = seconds or (None if model else lambda: seconds_of(plugs))
        self.limits = limits or Limits()
        self.folder = self.workspace / "builds"
        self._lock = threading.RLock()
        self._states: dict[str, State] = {}
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._running: tuple[threading.Thread, threading.Event] | None = None
        for path in sorted(self.folder.glob("*/state.json")):
            self._read(path)

    def _read(self, path: Path) -> None:
        try:
            state = State(**json.loads(path.read_text(encoding="utf-8")))
            log = path.parent / "events.jsonl"
            whole, end, cut = log.read_text(encoding="utf-8").rpartition("\n")
            events = [json.loads(line) for line in whole.splitlines()]
            if cut:  # AVK was closed while it wrote this line; the next event starts a new one
                log.write_text(whole + end, encoding="utf-8")
            self._events[state.id] = events
        except (OSError, ValueError, TypeError):
            return  # not a build of this version; its files stay as they are
        self._states[state.id] = state
        if state.status == "running":
            state.status, state.stage = "stopped", "failed"
            state.detail = "AVK was closed during this build. Send it again to go on."
            self._save(state)

    def available(self) -> dict[str, Any]:
        """For the assistant's status: can a build start, and if not, what to do."""
        try:
            model, seconds = self._authors()
        except ModelError as error:
            return {"available": False, "reason": error.told}
        return {"available": True, "reason": None, "who": _who(model, seconds)}

    def _authors(self) -> tuple[Model, Sequence[Model]]:
        """Who writes, and who works the figures out again: the writer, if nothing else is said."""
        model = self.model()
        return model, [model] if self.seconds is None else self.seconds()

    # What a build does.

    def start(self, brief: str, thread_id: str | None = None) -> str:
        brief = brief.strip()
        if not brief:
            raise BuildError("Describe the product, feature or basis first.", 422)
        if len(brief) > LONGEST_BRIEF:
            raise BuildError(f"Use at most {LONGEST_BRIEF:,} characters.", 422)
        state = State(id=uuid.uuid4().hex[:12], brief=brief, thread_id=thread_id)
        with self._lock:
            self._run(state)
        return state.id

    def describe(
        self,
        base: str,
        name: str,
        brief: str,
        basis: str,
        thread_id: str | None = None,
        moves: Sequence[str] = (),
    ) -> str:
        """Build a reserving basis from its description. This needs no model. `moves` are the
        results that the person approved to move; any other that moves stops the build."""
        state = State(id=uuid.uuid4().hex[:12], brief=brief, thread_id=thread_id, basis=basis)
        state.spec = {"base": base, "name": name, "moves": [*moves]}
        state.detail = "Reading the settings"
        with self._lock:
            self._run(state)
        return state.id

    def revise(self, build_id: str, text: str) -> None:
        """Answer the questions of a build, ask for a change, or send it again."""
        with self._lock:
            state = self.state(build_id)
            if state.status == "running":
                raise BuildError("This build is still running.")
            if state.stage == "discarded":
                raise BuildError("This build was discarded. Start a new one.")
            if state.basis:
                raise BuildError(
                    "Ask for this basis again in the chat, with the change. It becomes a new "
                    "product, and you can discard this one."
                )
            if len(text) > LONGEST_BRIEF:
                raise BuildError(f"Use at most {LONGEST_BRIEF:,} characters.", 422)
            asked = "\n".join(f"- {item['question']}" for item in state.questions)
            note = text.strip() or ("Use the usual answers." if asked else "")
            self._run(state, f"Questions:\n{asked}\nAnswers:\n{note}" if asked else note)

    def _run(self, state: State, note: str = "") -> None:
        if self._running is not None and self._running[0].is_alive():
            raise BuildError("Another build is running. Wait until it ends.")
        model: Model | None = None
        seconds: Sequence[Model] = ()
        if not state.basis:
            try:
                model, seconds = self._authors()
            except ModelError as error:
                raise BuildError(error.told) from error
        if state.slug:
            engine.disable(self.package(state))  # its code is about to change
        if note:
            state.notes.append(note)
        state.status, state.report, state.checks = "running", "", []
        state.model = "" if model is None else model.label
        self._states[state.id] = state
        self._events.setdefault(state.id, [])
        self._save(state)
        stop = threading.Event()

        def told(name: str, data: dict[str, Any]) -> None:
            self._tell(state, name, data)

        original = self.folder / state.id / "original"
        given = (self.workspace, original, told, stop, self.limits)
        build: Build = (
            Described(state, *given) if model is None else Loop(state, model, seconds, *given)
        )
        thread = threading.Thread(target=build.run, name=f"build-{state.id}", daemon=True)
        self._running = (thread, stop)
        thread.start()

    def stop(self) -> None:
        """End the running build at its next step, for example when the app closes."""
        if self._running is not None:
            self._running[1].set()

    def wait(self, seconds: float | None = None) -> None:
        if self._running is not None:
            self._running[0].join(seconds)

    def enable(self, build_id: str) -> None:
        """The person's own decision; a build never calls this."""
        with self._lock:
            state = self.state(build_id)
            if state.status != "ready" or state.stage == "discarded":
                raise BuildError("Only a finished build can be used.")
            try:
                engine.approve(self.package(state))
            except engine.AvkError as error:
                raise BuildError(str(error)) from error

    def book(self, build_id: str) -> tuple[str, Path]:
        """The name and folder of an invented book that a run of the product can use at once."""
        state = self.state(build_id)
        folder = engine.write_book(self.package(state), self.workspace / "books")
        return f"{(state.spec or {}).get('name', state.slug)} example", folder

    def discard(self, build_id: str) -> None:
        """Stop a build or take its product out of use. The files move to the build's folder."""
        with self._lock:
            state = self.state(build_id)
            running = state.status == "running"
        if running:
            self.stop()
            self.wait(PATIENCE)
        with self._lock:
            if state.status == "running":
                raise BuildError("The build stops after its current step. Discard it then.")
            if state.stage == "discarded":
                return
            package = self.package(state) if state.slug else None
            if package is not None and package.is_dir():
                engine.put_aside(package, self.folder / state.id / "discarded")
            state.status, state.stage = "stopped", "discarded"
            state.detail = f"Taken out of use. Its files are in builds/{state.id}."
            data = {"stage": state.stage, "status": state.status, "detail": state.detail}
            self._tell(state, "stage", data)

    # What a build shows.

    def state(self, build_id: str) -> State:
        if build_id not in self._states:
            raise BuildError("There is no such build.", 404)
        return self._states[build_id]

    def ended(self, build_id: str) -> bool:
        """Whether a build has ended and told all its events."""
        running = self._running is not None and self._running[0]
        busy = running and running.name == f"build-{build_id}" and running.is_alive()
        return self.state(build_id).status != "running" and not busy

    def package(self, state: State) -> Path:
        return engine.package_folder(self.workspace, state.slug)

    def listed(self) -> list[dict[str, Any]]:
        states = sorted(self._states.values(), key=lambda s: s.created, reverse=True)
        return [self._head(state) for state in states]

    def _head(self, state: State) -> dict[str, Any]:
        return {
            "build_id": state.id,
            "thread_id": state.thread_id,
            "title": (state.spec or {}).get("name") or "",
            "brief": state.brief,
            "stage": state.stage,
            "status": state.status,
            "detail": state.detail,
            "enabled": bool(state.slug) and engine.is_enabled(self.package(state)),
            "label": self._label(state),
            "created": state.created,
            "updated_at": datetime.fromtimestamp(state.updated, UTC).isoformat(timespec="seconds"),
        }

    def _label(self, state: State) -> dict[str, Any] | None:
        """What was checked, by whom and when: shown wherever the product is."""
        if state.status != "ready":
            return None
        try:
            package = engine.read_package(self.package(state))
        except engine.AvkError:
            return None
        held = label.read(package.folder)
        if held is None:  # built before products had labels: the same AI always made both
            if not (engine.last_report(package) or {}).get("proven"):
                return None
            when = datetime.fromtimestamp(state.updated, UTC).isoformat(timespec="seconds")
            made, again = state.model or label.AVK, state.model or label.AVK_AGAIN
            held = label.Label(package.digest, when, made, (label.Second(again, "agrees"),))
        return held.shown(package.digest)

    def shown(self, build_id: str) -> dict[str, Any]:
        state = self.state(build_id)
        return {
            **self._head(state),
            "questions": state.questions,
            "files": [
                {"path": path, "added": added, "removed": removed}
                for path, added, removed, _ in self._compared(state)
            ],
            "checks": state.checks,
            "report_md": state.report,
            "cost_usd": round(state.spent, 2),
            "model": state.model,
        }

    def diff(self, build_id: str) -> str:
        """Every change from the untouched starting package, as one unified diff."""
        return "".join(text for *_, text in self._compared(self.state(build_id)))

    def _compared(self, state: State) -> list[tuple[str, int, int, str]]:
        """Path, lines added, lines removed and diff of each file that is not as it began."""
        if not state.slug:
            return []
        now, before = self.package(state), self.folder / state.id / "original"
        if state.stage == "discarded":
            now = self.folder / state.id / "discarded"
        found = []
        for path in sorted({*engine.editable(now), *engine.editable(before)}):
            old, new = (
                (folder / path).read_text(encoding="utf-8").splitlines(keepends=True)
                if (folder / path).is_file()
                else []
                for folder in (before, now)
            )
            lines = list(difflib.unified_diff(old, new, f"before/{path}", f"after/{path}"))
            if lines:
                body = [line if line.endswith("\n") else line + "\n" for line in lines]
                added = sum(line.startswith("+") for line in body[2:])
                removed = sum(line.startswith("-") for line in body[2:])
                found.append((path, added, removed, "".join(body)))
        return found

    def events(self, build_id: str, after: int = 0) -> list[dict[str, Any]]:
        """The events of a build after the given number, each {id, event, data}."""
        self.state(build_id)
        return self._events[build_id][after:]

    def _tell(self, state: State, name: str, data: dict[str, Any]) -> None:
        held = self._events[state.id]
        event = {"id": len(held) + 1, "event": name, "data": data}
        self._save(state)
        with (self.folder / state.id / "events.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(event) + "\n")
        held.append(event)

    def _save(self, state: State) -> None:
        path = self.folder / state.id / "state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        (path.parent / "events.jsonl").touch()
        new = path.with_suffix(".new")
        new.write_text(json.dumps(asdict(state), indent=1), encoding="utf-8")
        new.replace(path)
