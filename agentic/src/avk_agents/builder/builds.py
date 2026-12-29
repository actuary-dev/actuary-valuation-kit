"""The builds of one workspace: started, followed, revised, enabled and put aside.

Each build has a folder `<workspace>/builds/<id>/` with its state, its events and the starting
files it is compared with. The product itself is an ordinary package in `extensions/`."""

import contextlib
import difflib
import json
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

from avk_agents.builder import engine
from avk_agents.builder.described import Described
from avk_agents.builder.loop import Build, Limits, Loop, Model, State
from avk_agents.builder.sources import Sources
from avk_agents.plugs.ask import Make, Shaped, model_for
from avk_agents.plugs.files import replace_text
from avk_agents.plugs.plug import PlugError
from avk_agents.plugs.store import Job, Plugs
from avk_agents.plugs.talk import ModelError

LONGEST_BRIEF = 20_000  # characters
PATIENCE = 20.0  # seconds to wait for a running build to stop
NO_MODEL = (
    "No AI model is connected. Choose one on the AI page or with `avk plug add`. You can also make "
    "a product by hand: run "
    "`avk extend new my-product --from TERM` and follow docs/extending.md."
)


def writer(
    plugs: Plugs, make: Make = model_for, job: Job = "write", name: str | None = None
) -> Shaped:
    """The AI that writes products, or `ModelError` with what the person can do."""
    try:
        connection = plugs.connection(name, job=job)
    except PlugError as error:
        raise ModelError(str(error)) from error
    if connection is None:
        raise ModelError(plugs.missing(name, job=job) or NO_MODEL)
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
        sources: bool = True,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        plugs = Plugs(self.workspace / "assistant")
        self.model = model or (lambda: writer(plugs))
        self.seconds = seconds or (None if model else lambda: seconds_of(plugs))
        self.limits = limits or Limits()
        self.sources = Sources(self.workspace / "assistant") if sources else None
        self.folder = self.workspace / "builds"
        self._lock = threading.RLock()
        self._states: dict[str, State] = {}
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._running: tuple[threading.Thread, threading.Event] | None = None
        self._seen: dict[str, int] = {}  # when each state was written that is known here
        self._look()

    @property
    def running(self) -> str:
        """The build that this program runs now, or nothing."""
        thread = self._running[0] if self._running else None
        return thread.name.removeprefix("build-") if thread and thread.is_alive() else ""

    def _look(self) -> None:
        """Take in what is new in the folder: another program, such as the server for connected
        tools, may build here too."""
        with self._lock:
            own = self.running
            for path in self.folder.glob("*/state.json"):
                name = path.parent.name
                held = self._states.get(name)
                with contextlib.suppress(OSError):  # another program has just moved it
                    known = self._seen.get(name) == path.stat().st_mtime_ns
                    if own != name and (
                        not known or (held is not None and held.status == "running")
                    ):
                        self._read(path)

    def _hold(self, folder: Path) -> sqlite3.Connection | None:
        """The right to change a folder, which one program has at a time, or nothing. The system
        takes it back when the program ends, however it ends. Of all builds only one runs: it has
        the right to `builds/` and to its own folder."""
        folder.mkdir(parents=True, exist_ok=True)
        held = sqlite3.connect(folder / "running.lock", timeout=0, check_same_thread=False)
        try:
            held.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            held.close()
            return None
        return held

    def _read(self, path: Path) -> None:
        free = None
        try:
            state, events, cut, written = _on_disk(path)
            if cut or state.status == "running":
                free = self._hold(path.parent)
            if free:  # nobody builds it now: it ended meanwhile, or its program was closed
                state, events, cut, written = _on_disk(path)
                if cut:
                    whole = "".join(json.dumps(event) + "\n" for event in events)
                    replace_text(path.parent / "events.jsonl", whole)
            self._states[state.id], self._events[state.id] = state, events
            self._seen[state.id] = written
            if free and state.status == "running":
                (path.parent / "question.json").unlink(missing_ok=True)  # nobody waits for it
                state.status, state.stage = "stopped", "failed"
                state.detail = "AVK was closed during this build. Send it again to go on."
                self._save(state)
        except (OSError, ValueError, TypeError):
            return  # not a build of this version; its files stay as they are
        finally:
            if free:
                free.close()

    @contextlib.contextmanager
    def _alone(self, build_id: str) -> Iterator[State]:
        """A build that no program runs, and that none can start while the caller changes it."""
        with self._lock:
            self.state(build_id)
            held = self._hold(self.folder / build_id)
            if held is None:
                raise BuildError(
                    "The build stops after its current step. Try again then. If a tool that you "
                    "connected to AVK runs it, stop it there."
                )
            with contextlib.closing(held):
                yield self.state(build_id)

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

    def check_again(self, build_id: str) -> None:
        """Have the figures of a product worked out again, and change nothing else."""
        with self._lock:
            state = self.state(build_id)
            if state.status == "running":
                raise BuildError("This build is still running.")
            if state.stage == "discarded" or state.spec is None or state.basis:
                raise BuildError("This build has no product whose figures an AI works out again.")
            self._run(state, again=True)

    def _run(self, state: State, note: str = "", again: bool = False) -> None:
        model: Model | None = None
        seconds: Sequence[Model] = ()
        if not state.basis:
            try:
                model, seconds = self._authors()
            except ModelError as error:
                raise BuildError(error.told) from error
        if again and not seconds:
            raise BuildError(
                "AVK is set to have nobody work the figures out again. The person can change that "
                'under "Works the figures out again" in the AI settings.'
            )
        busy = BuildError("Another build is running. Wait until it ends.")
        if self._running is not None and self._running[0].is_alive():
            raise busy
        rights: list[sqlite3.Connection] = []
        with contextlib.ExitStack() as undo:
            for folder in (self.folder, self.folder / state.id):
                right = self._hold(folder)
                if right is None:
                    raise busy
                rights.append(right)
                undo.callback(right.close)
            seen = self._seen.get(state.id)
            if seen and seen != (self.folder / state.id / "state.json").stat().st_mtime_ns:
                raise BuildError("Another program has just changed this build. Look at it again.")
            if note:
                state.notes.append(note)
            state.status, state.report, state.checks = "running", "", []
            state.model = "" if model is None else model.label
            self._save(state)
            self._states[state.id] = state
            self._events.setdefault(state.id, [])
            self._work(state, model, seconds, rights, again)
            undo.pop_all()  # the work gives them back when it ends

    def _work(
        self,
        state: State,
        model: Model | None,
        seconds: Sequence[Model],
        rights: Sequence[sqlite3.Connection],
        again: bool,
    ) -> None:
        stop = threading.Event()

        def told(name: str, data: dict[str, Any]) -> None:
            self._tell(state, name, data)

        original = self.folder / state.id / "original"
        given = (self.workspace, original, told, stop, self.limits)
        build: Build
        if model is None:
            build = Described(state, *given)
        else:
            build = Loop(state, model, seconds, *given)
            build.sources, build.again = self.sources, again

        def work() -> None:
            try:
                build.run()
            finally:
                for right in rights:
                    right.close()

        thread = threading.Thread(target=work, name=f"build-{state.id}", daemon=True)
        self._running = (thread, stop)
        thread.start()

    def stop(self, build_id: str = "") -> None:
        """End the running build at its next step, for example when the app closes. With an id,
        only that one."""
        running = self._running
        if running is not None and running[0].name.endswith(build_id):
            running[1].set()

    def wait(self, seconds: float | None = None) -> None:
        if self._running is not None:
            self._running[0].join(seconds)

    def enable(self, build_id: str) -> None:
        """The person's own decision; a build never calls this."""
        with self._alone(build_id) as state:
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
        if self.state(build_id).status == "running":
            self.stop(build_id)
            self.wait(PATIENCE)
        with self._alone(build_id) as state:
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
        self._look()
        if build_id not in self._states:
            raise BuildError("There is no such build.", 404)
        return self._states[build_id]

    def ended(self, build_id: str) -> bool:
        """Whether a build has ended and told all its events."""
        return self.state(build_id).status != "running" and self.running != build_id

    def package(self, state: State) -> Path:
        return engine.package_folder(self.workspace, state.slug)

    def listed(self) -> list[dict[str, Any]]:
        self._look()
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
        return engine.label_of(package)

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
        with (self.folder / state.id / "events.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(event) + "\n")
        held.append(event)
        self._save(state)  # last: another program looks for what is new when this changes

    def _save(self, state: State) -> None:
        path = self.folder / state.id / "state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        (path.parent / "events.jsonl").touch()
        with self._lock:
            replace_text(path, json.dumps(asdict(state), indent=1))
            self._seen[state.id] = path.stat().st_mtime_ns


def _on_disk(path: Path) -> tuple[State, list[dict[str, Any]], str, int]:
    """A build as it was saved: its state, its events, a last line that was cut off, and when."""
    written = path.stat().st_mtime_ns
    state = State(**json.loads(path.read_text(encoding="utf-8")))
    whole, _, cut = (path.parent / "events.jsonl").read_text(encoding="utf-8").rpartition("\n")
    return state, [json.loads(line) for line in whole.splitlines()], cut, written
