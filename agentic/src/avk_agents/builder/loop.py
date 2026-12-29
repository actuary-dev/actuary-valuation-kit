"""From a brief to a package: specification, code, AVK's own checks, repair within limits, and a
report of the facts. Where the person wants it, others who never see the code work the figures out
again, and a label says what came of it."""

import contextlib
import difflib
import logging
import shutil
import threading
import time
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from avk_agents.builder import engine, prompts, sources
from avk_agents.builder.engine import Label, Outcome
from avk_agents.builder.engine import Second as Opinion
from avk_agents.builder.hand import HandError, work_out
from avk_agents.builder.shapes import Code, LookUp, Second, Shape, Spec
from avk_agents.builder.sources import Sources
from avk_agents.plugs.ask import Answer
from avk_agents.plugs.talk import ModelError

LOG = logging.getLogger(__name__)
REPORT = ".build/report.json"
SECOND_FILES = ("hand.csv", "hand.md", "independent.py")  # in checks/, by a second author
# How the engine begins to tell a fault that lies in these files.
Status = Literal["running", "waiting", "ready", "stopped"]
Told = Callable[[str, dict[str, Any]], None]  # event name and data


class Model(Protocol):
    """What a build needs of an AI: `plugs.ask.Shaped`, or a script in the tests."""

    label: str

    def ask[T: Shape](
        self,
        system: str,
        messages: list[dict[str, Any]],
        shape: type[T],
        dollars: float,
        stop: threading.Event,
        seconds: float,
    ) -> Answer[T]:
        """The answer to a conversation, for at most `dollars` and within `seconds`. `stop` takes
        the question back."""
        ...


@dataclass(frozen=True)
class Limits:
    dollars: float = 10.0  # estimated cost of the model's answers
    repairs: int = 8  # answers that correct a fault
    minutes: float = 45.0
    check_seconds: float = 600.0


@dataclass
class State:
    """What a build knows; kept as JSON between requests."""

    id: str
    brief: str
    thread_id: str | None = None
    status: Status = "running"
    stage: str = "specification"
    detail: str = "Reading the description"
    notes: list[str] = field(default_factory=list)  # answers and requests added later
    questions: list[dict[str, str]] = field(default_factory=list)
    asked: bool = False
    slug: str = ""
    spec: dict[str, Any] | None = None
    checks: list[dict[str, str]] = field(default_factory=list)
    log: list[str] = field(default_factory=list)  # what each author wrote or corrected
    model: str = ""
    spent: float = 0.0
    repairs: int = 0
    report: str = ""
    basis: str = ""  # the description of a reserving basis that needs no model
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)


class Stopped(Exception):
    """The build ends here, with the reason for the person."""


class Cancelled(Stopped):
    """The person ended it."""


class Build:
    """What every build does: it tells its steps, runs the checks and ends with a reason."""

    def __init__(
        self,
        state: State,
        workspace: Path,
        original: Path,
        told: Told,
        stop: threading.Event,
        limits: Limits,
    ) -> None:
        self.state, self.workspace, self.original = state, workspace, original
        self.told, self.stop, self.limits = told, stop, limits

    def stage(self, name: str, detail: str) -> None:
        self.state.stage, self.state.detail = name, detail
        self.state.updated = time.time()
        self.told("stage", {"stage": name, "status": self.state.status, "detail": detail})

    def end(self, status: Status, stage: str, detail: str) -> None:
        # The status last: who sees that a build has ended then also sees where and why.
        self.state.stage, self.state.detail = stage, detail
        self.state.status = status
        self.stage(stage, detail)

    def check(self, folder: Path, *, compare: bool) -> engine.Report:
        self.state.checks = []
        self.report = engine.Report("", "", compare)  # nothing is known until these checks end

        def told(item: dict[str, str]) -> None:
            self.state.checks.append(item)
            self.told("check", item)

        report = engine.check_package(
            folder, compare=compare, seconds=self.limits.check_seconds, told=told, stop=self.stop
        )
        if self.stop.is_set():
            raise Cancelled("You stopped this build.")
        self.report = report
        return report

    def run(self) -> None:
        try:
            self._run()
        except Cancelled as reason:
            self.end("stopped", "stopped", str(reason))
        except Stopped as reason:
            self.end("stopped", "failed", str(reason))
        except Exception as error:
            LOG.exception("Build %s ended with an error", self.state.id)
            told = f"The builder stopped with an error ({type(error).__name__}: {error})."
            self.end("stopped", "failed", told[:600])

    def _run(self) -> None:
        raise NotImplementedError


@dataclass
class Author:
    """Somebody who works the figures out from the specification and never sees the formulas."""

    model: Model
    talk: list[dict[str, Any]]
    files: dict[str, str] = field(default_factory=dict)  # what is written to checks/
    outcome: Outcome = "open"
    told: str = ""
    of: int = -1  # the version of the formulas that the outcome is about


class Loop(Build):
    """A build whose specification and formulas a model writes. `seconds` work the figures out
    again; without them the product has AVK's own checks only."""

    def __init__(self, state: State, model: Model, seconds: Sequence[Model], *given: Any) -> None:
        super().__init__(state, *given)
        self.model, self.seconds = model, seconds
        self.sources: Sources | None = None  # the person's own servers, where a build may read
        self.again = False  # the product stays as it is, and only the figures are worked out again
        self.version = 0  # of the formulas
        self.good: dict[str, bytes] = {}  # the last files that passed AVK's own checks
        self.before: tuple[Path, dict[str, bytes]] | None = None  # the product before a change
        self.installed: Author | None = None  # whose figures the product is compared with
        self.spent_before, self.repairs_before = state.spent, state.repairs
        self.ends = time.monotonic() + self.limits.minutes * 60

    def ask[T: Shape](
        self, system: str, talk: list[dict[str, Any]], shape: type[T], model: Model | None = None
    ) -> T:
        """The next answer of a conversation, which is only ever added to."""
        for attempt in (1, 2):
            if self.stop.is_set():
                raise Cancelled("You stopped this build.")
            seconds = self.ends - time.monotonic()
            if seconds <= 0:
                raise Stopped(f"The time limit of {self.limits.minutes:g} minutes is reached.")
            left = self.limits.dollars - (self.state.spent - self.spent_before)
            try:
                reply = (model or self.model).ask(system, talk, shape, left, self.stop, seconds)
            except ModelError as error:
                self.state.spent += error.cost
                if self.stop.is_set():
                    raise Cancelled("You stopped this build.") from error
                if attempt == 1 and error.again:
                    continue
                raise Stopped(error.told) from error
            self.state.spent += reply.cost
            talk.append({"role": "assistant", "content": reply.turn})
            return reply.answer
        raise AssertionError  # both attempts return or raise

    def repair(self, talk: list[dict[str, Any]], fault: str) -> None:
        """Put a fault to its author, if the limit on tries allows it."""
        if self.state.repairs - self.repairs_before >= self.limits.repairs:
            raise Stopped(
                f"The limit of {self.limits.repairs} corrections is reached. Last fault: {fault}"
            )
        self.state.repairs += 1
        talk.append({"role": "user", "content": fault})

    def _run(self) -> None:
        spec, folder = self.as_it_is() if self.again else self.specify()
        if spec is None or folder is None:
            return
        if engine.last_report(engine.read_package(folder)):
            self.before = folder, _files(folder)
        code_talk = [{"role": "user", "content": prompts.code_request(spec, folder)}]
        writer = self.model.label
        if self.again:
            before = engine.read_label(folder)
            self.look_over(spec, folder)
        else:
            self.write_code(spec, folder, code_talk)
        authors = self.second_checks(spec, folder, code_talk)
        report = self.report
        opinions = tuple(Opinion(a.model.label, a.outcome, a.told) for a in authors)
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        unchecked = engine.unchecked(report.checks)
        if self.again and before and before.writer and before.digest == report.digest:
            writer = before.writer  # another tool may have asked for the second calculation only
        label = Label(report.digest, now, writer, opinions, unchecked)
        label.write(folder)
        self.state.report = report_text(self.state, spec, folder, report, label)
        engine.disable(folder)  # until here the product before the change stayed in use
        headline = label.shown(report.digest)["headline"]
        self.end("ready", "ready", f"AVK's own checks pass. {headline}. Read the report, then use "
                 "the product if it is right.")  # fmt: skip
        self.told("ready", {"code": report.code, "proven": report.proven})

    def end(self, status: Status, stage: str, detail: str) -> None:
        """A change that does not get ready leaves the product as it was."""
        if status == "stopped" and self.before:
            folder, files = self.before
            _put_back(folder, files, _files(folder))
        super().end(status, stage, detail)

    def as_it_is(self) -> tuple[Spec, Path]:
        folder = engine.package_folder(self.workspace, self.state.slug)
        if self.state.spec is None or not folder.is_dir():
            raise Stopped("This build has no product yet. Ask for a change to go on with it.")
        return kept(self.state.spec), folder

    def look_over(self, spec: Spec, folder: Path) -> None:
        """AVK's own checks of a product that stays as it is, without the earlier figures."""
        self.stage("compile", "Checking the product as it is")
        self.put(folder, None)
        self.check(folder, compare=False)
        if fault := self.own_faults(spec):
            raise Stopped(f"The product does not pass AVK's own checks. Ask for a change:\n{fault}")
        self.version += 1
        self.keep(folder)

    def specify(self) -> tuple[Spec | None, Path | None]:
        state = self.state
        self.stage("specification", "Writing the specification")
        before = "" if state.spec is None else prompts.spec_text(kept(state.spec))
        first = prompts.spec_request(state.brief, state.notes, before, self.look_up(before))
        talk: list[dict[str, Any]] = [{"role": "user", "content": first}]
        while True:
            spec = self.ask(prompts.SPEC, talk, Spec)
            if spec.cannot.strip():
                raise Stopped(f"This cannot be built yet: {spec.cannot.strip()}")
            if spec.questions and not state.asked:
                state.asked = True
                state.questions = [q.model_dump() for q in spec.questions[:4]]
                state.report = questions_text(state)
                # The page offers "Ask for a change" on a build that has stopped: it takes answers.
                self.end("waiting", "stopped", "It has questions. Answer them to go on.")
                return None, None
            state.questions = []
            if fault := unknown(spec) or unsaid(spec):
                self.repair(talk, f"Correct this:\n{fault}")
                continue
            try:
                folder = self.start_package(spec)
            except (engine.AvkError, OSError, ValueError) as error:
                self.repair(talk, f"The package cannot be started: {error}. Correct this.")
                continue
            state.spec = spec.model_dump()
            return spec, folder

    def look_up(self, before: str) -> list[str]:
        """What the author wants to know from the person's own servers, and what they said."""
        found: list[str] = []
        if self.sources is None:
            return found
        tools = self.sources.tools()
        self.state.log += [f"Not read: {problem}" for problem in self.sources.problems]
        if not tools:
            return found
        request = prompts.spec_request(self.state.brief, self.state.notes, before)
        talk: list[dict[str, Any]] = [{"role": "user", "content": f"{request}\n\nTools:\n{tools}"}]
        for _ in range(sources.ROUNDS):
            calls = self.ask(prompts.LOOK_UP, talk, LookUp).calls[: sources.CALLS]
            if not calls:
                break
            names = ", ".join(dict.fromkeys(call.tool for call in calls))
            self.stage("specification", f"Looking up facts with {names}")
            self.state.log += [f"Looked up: {c.tool} {c.arguments}"[:300] for c in calls]
            told = self.sources.read(calls)
            found += told
            talk.append({"role": "user", "content": "\n\n".join(told)})
        self.stage("specification", "Writing the specification")
        return found

    def start_package(self, spec: Spec) -> Path:
        """A new package, or the one of this build when only its formulas change."""
        state = self.state
        if state.slug and state.spec is not None:
            folder = engine.package_folder(self.workspace, state.slug)
            held = kept(state.spec)
            if folder.is_dir():
                if (held.base, held.basis, held.columns) == (spec.base, spec.basis, spec.columns):
                    return folder
                engine.put_aside(folder, self.original.parent / f"before-{int(time.time())}")
        slug, number = state.slug or spec.folder, 1
        while engine.package_folder(self.workspace, slug).exists():
            number += 1
            slug = f"{spec.folder}-{number}"
        description = None
        if spec.basis.strip():
            description = self.original.parent / "basis.toml"
            description.parent.mkdir(parents=True, exist_ok=True)
            description.write_text(spec.basis, encoding="utf-8")
        folder = engine.new_package(
            self.workspace,
            slug,
            spec.base,
            name=spec.name,
            basis=description,
            columns=prompts.columns_of(spec),
            policies=6,
        )
        state.slug = slug
        shutil.rmtree(self.original, ignore_errors=True)
        shutil.copytree(folder, self.original)
        return folder

    def write_code(self, spec: Spec, folder: Path, talk: list[dict[str, Any]]) -> None:
        """Ask for the formulas until the package passes every check that needs no figures."""
        self.stage("code", "Writing the formulas")
        self.put(folder, None)  # figures of an earlier attempt say nothing about new formulas
        while True:
            fault = self.take_code(folder, self.ask(prompts.CODE, talk, Code))
            if not fault:
                self.stage("compile", "Checking and compiling the formulas")
                self.check(folder, compare=False)
                fault = self.own_faults(spec)
            if not fault:
                self.keep(folder)
                return
            self.repair(talk, f"The package does not pass yet:\n{fault}")
            self.stage("code", "Correcting the formulas")

    def take_code(self, folder: Path, code: Code) -> str:
        """Write the files; the text of what is wrong with them, or nothing."""
        files = {item.path: item.content for item in code.files}
        try:
            engine.write_files(folder, files)
        except (OSError, ValueError) as error:
            return str(error)
        engine.set_projection(folder, code.projection_years)
        self.version += 1
        self.state.log.append(f"Product: {code.note}")
        self.told("file", {"files": sorted(files), "note": code.note})
        return ""

    def own_faults(self, spec: Spec) -> str:
        """What AVK's own checks found, or nothing. A policy column that no formula reads yet is a
        fault here: the specification asks for it."""
        faults = engine.own_faults(self.report.checks)
        faults += [
            item
            for item in self.report.checks
            if item["name"] == engine.COLUMNS and item["status"] == "not checked"
        ]
        return lines_of(faults) or missing(spec, self.report)

    def keep(self, folder: Path) -> None:
        paths = [p for p in engine.editable(folder) if not p.startswith("checks/")]
        self.good = {path: (folder / path).read_bytes() for path in paths}

    def restore(self, folder: Path) -> None:
        """Back to the formulas that passed. They are a new version only if they had changed:
        otherwise two authors with unusable files would be compared in turn without an end."""
        good = self.good
        self.keep(folder)
        if self.good == good:
            return
        _put_back(folder, good, self.good)
        self.good = good
        self.version += 1

    # The second calculations

    def second_checks(
        self, spec: Spec, folder: Path, code_talk: list[dict[str, Any]]
    ) -> list[Author]:
        """Let each author work the figures out and compare them. This never holds the product
        back: what came of it goes on the label. New formulas are compared with every author's
        figures again."""
        request = prompts.second_request(spec, folder) if self.seconds else ""
        authors = [Author(m, [{"role": "user", "content": request}]) for m in self.seconds]
        while author := next((a for a in authors if a.of != self.version), None):
            try:
                self.compare(spec, folder, code_talk, author)
            except Exception as reason:  # a second author never ends a good build
                self.restore(folder)  # a last correction that was not checked, or made it worse
                self.broke_off(author, reason)
            author.of = self.version
        with contextlib.suppress(OSError):  # copies to look at
            for number, author in enumerate(authors, 1):
                for name, text in author.files.items():
                    _write(self.original.parent / "second" / str(number) / name, text)
        if authors:
            self.settle(spec, folder, authors)
        return authors

    def broke_off(self, author: Author, reason: Exception) -> None:
        """Note why an author did not finish. Only the person ends the build."""
        if isinstance(reason, Cancelled):
            raise reason
        if not isinstance(reason, Stopped):
            LOG.error("A second calculation of build %s broke off", self.state.id, exc_info=reason)
        if author.outcome == "open":
            known = isinstance(reason, Stopped)
            author.told = str(reason) if known else f"It broke off ({reason!r})."[:300]

    def settle(self, spec: Spec, folder: Path, authors: Sequence[Author]) -> None:
        """Leave the good formulas with figures they were compared with, or with none, and with
        AVK's own checks passed for exactly these files."""
        order = [a for name in ("differs", "agrees") for a in authors if a.outcome == name]
        for author in (*order[:1], None):
            looked = self.report.digest == engine.read_package(folder).digest
            if self.installed is not author or not looked:
                self.stage("comparison", "Checking the product once more")
                self.put(folder, author)
                try:
                    self.check(folder, compare=author is not None)
                except Exception as reason:
                    if author is None:
                        raise
                    self.broke_off(author, reason)
                    continue
                if author is not None:  # its figures may be newer than what was said of them
                    told = author.told
                    self.judge(author)
                    if author.told and told.startswith(author.told):
                        author.told = told  # the same, and what the two authors said about it
            if not self.own_faults(spec):
                return
        raise Stopped(f"The product does not pass AVK's own checks:\n{self.own_faults(spec)}")

    def take_second(self, folder: Path, spec: Spec, author: Author, second: Second) -> str:
        """Keep the author's files; the text of what is wrong with them, or nothing."""
        try:
            if second.hand is not None:
                tables = engine.example_tables(folder)
                figures, shown = work_out(second.hand, tables, spec.name)
                author.files |= {"hand.csv": figures, "hand.md": shown}
        except HandError as error:
            return f"The hand calculation cannot be worked out: {error}"
        if second.independent.strip():
            author.files["independent.py"] = second.independent
        if not author.files:
            return "There are no figures of yours yet. Give them in this answer."
        self.state.log.append(f"Second calculation: {second.note}")
        self.told("file", {"files": ["checks/"], "note": second.note})
        return ""

    def put(self, folder: Path, author: Author | None) -> None:
        """Make this author's files the ones that the product is compared with, or have none."""
        for name in SECOND_FILES:
            (folder / "checks" / name).unlink(missing_ok=True)
        for name, text in (author.files if author else {}).items():
            _write(folder / "checks" / name, text)
        self.installed = author

    def judge(self, author: Author) -> None:
        """Take over what the last comparison says about the figures of an author."""
        if found := engine.comparison(self.report.checks):
            author.outcome, author.told = found.outcome, found.told

    def compare(
        self, spec: Spec, folder: Path, code_talk: list[dict[str, Any]], author: Author
    ) -> None:
        """Compare two sets of figures until they agree. A difference goes to the author of the
        product first and then to the other author, in turn; each sees figures only, never the
        other's work."""

        def ask() -> Second:
            return self.ask(prompts.SECOND, author.talk, Second, author.model)

        author.outcome, author.told, fault = "open", "", ""  # nothing is known of these formulas
        if not author.files:
            self.stage("second_calculation", "Working out the figures a second time")
            fault = self.take_second(folder, spec, author, ask())
        product_next, stands = True, ""
        while True:
            theirs = bool(fault)  # the second calculation could not even be written down
            if not fault:
                self.stage("comparison", "Comparing the two sets of figures")
                self.put(folder, author)
                self.check(folder, compare=True)
                own, fault = self.own_faults(spec), lines_of(failed(self.report))
                if not own:
                    self.judge(author)
                    self.keep(folder)
                if not (fault := own or fault):
                    return
                theirs = author.outcome == "open" and not own
                product_next = product_next or bool(own)
            if theirs or not product_next:
                self.stage("second_calculation", "Checking the second calculation")
                told = "If the example changed, use it as it is now."
                self.repair(author.talk, f"The figures do not agree yet:\n{fault}\n{told}")
                second = ask()
                note, stood = second.note, second.stands and bool(author.files)
                fault = "" if stood else self.take_second(folder, spec, author, second)
                product_next = product_next if theirs else True
            else:
                self.stage("code", "The figures differ: checking the product")
                self.repair(code_talk, f"The product does not pass yet:\n{fault}")
                code = self.ask(prompts.CODE, code_talk, Code)
                note, stood = code.note, code.stands
                wrong = "" if stood else self.take_code(folder, code)
                if wrong:
                    code_talk.append({"role": "user", "content": wrong})
                product_next = bool(wrong)
                fault = ""
            if stood and stands:
                author.told += (
                    " They read the specification differently. "
                    f"One says: {stands} The other says: {note}"
                )
                raise Stopped(author.told)
            stands = note if stood else ""


def questions_text(state: State) -> str:
    lines = ["# Questions before this is built", "", "The answers change what the product does."]
    for number, item in enumerate(state.questions, 1):
        lines += ["", f"{number}. **{item['question']}** {item['why']} Usual: {item['usual']}"]
    lines += ["", "Press Ask for a change to answer. Write `usual` to take the usual answers."]
    return "\n".join(lines) + "\n"


def failed(report: engine.Report) -> list[dict[str, str]]:
    return [item for item in report.checks if item["status"] == "failed"]


def lines_of(checks: Sequence[Mapping[str, str]]) -> str:
    return "\n".join(f"- {item['name']}: {item['detail'][:1500]}" for item in checks)


def kept(spec: dict[str, Any]) -> Spec:
    """A saved specification. One from before policy columns could be declared has none."""
    return Spec.model_validate({"columns": []} | spec)


def unknown(spec: Spec) -> str:
    """Results that the specification takes for known and that the starting product does not have.
    Both authors would look for them. An added basis has results of its own, so it is left out."""
    known = [] if spec.basis.strip() else engine.results_of(spec.base)
    lines = []
    for name in [r.column for r in spec.results if known and not r.new and r.column not in known]:
        near = " or ".join(difflib.get_close_matches(name, known, 2))
        lines.append(
            f"- {spec.base} has no result {name}."
            + (f" Do you mean {near}?" if near else "")
            + " Mark it as new if the product adds it."
        )
    return "\n".join(lines)


def unsaid(spec: Spec) -> str:
    """An added basis that counts expenses and does not say how fast they rise. The engine then
    takes no rise, so the reserve would be too low and nobody would know."""
    try:
        parts = tomllib.loads(spec.basis)
    except tomllib.TOMLDecodeError:
        return ""  # starting the package says what is wrong with it
    expenses = parts.get("expenses", {})
    if parts.get("method") != "gross premium" or not isinstance(expenses, dict):
        return ""
    if expenses.get("include") is False or "inflation" in expenses:
        return ""
    return (
        "- `basis` does not say how fast expenses rise, and AVK would take no rise. The expenses "
        f"of {spec.base} itself rise by its input Inflation, 0.025 a year in the example. Write "
        "inflation under [expenses], 0 only if the person wants none, and say it in `assumptions`."
    )


def missing(spec: Spec, report: engine.Report) -> str:
    """A new result of the specification that the product leaves out."""
    absent = [r.column for r in spec.results if r.new and r.column not in report.added]
    return "\n".join(f"- The product writes no result {name}." for name in absent)


def _files(folder: Path) -> dict[str, bytes]:
    """A product as it is: its files, and the report of its last checks."""
    paths = [p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    names = {path.relative_to(folder).as_posix(): path for path in paths}
    kept = {n: p for n, p in names.items() if not n.startswith(".build/") or n == REPORT}
    return {name: path.read_bytes() for name, path in kept.items()}


def _put_back(folder: Path, held: Mapping[str, bytes], now: Mapping[str, bytes]) -> None:
    for name in now.keys() - held.keys():
        (folder / name).unlink()
    for name, data in held.items():
        if now.get(name) != data:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def check_lines(report: engine.Report) -> list[str]:
    return [f"- {item['status']}: {item['name']}. {item['detail']}" for item in report.checks]


def report_text(state: State, spec: Spec, folder: Path, report: engine.Report, label: Label) -> str:
    """The report, written from what happened and not by the model."""
    lines = [
        f"# {spec.name} ({report.code})",
        "",
        *(f"- {line}" for line in label.lines()),
        "",
        "Read the specification below: nobody but you can say that it is the product you meant.",
        "",
        "## Checks",
        "",
        *check_lines(report),
        "",
        "## How it was made",
        "",
        *(f"- {line}" for line in state.log),
        f"- Model: {state.model}. Corrections: {state.repairs}. "
        + (
            f"Estimated cost: {state.spent:.2f} US dollars."
            if state.spent
            else "The model's provider does not tell what it cost."
        ),
        "",
        "## Specification",
        "",
        prompts.spec_text(spec).replace("\n## ", "\n### ").removeprefix(f"# {spec.name}\n\n"),
        "## Not covered",
        "",
        "- The example policies and rates are invented. Test your own data and basis before use.",
        "- It runs only in the kinds of run that the checks name.",
    ]
    hand = folder / "checks" / "hand.md"
    if hand.is_file():
        lines += ["", hand.read_text(encoding="utf-8").replace("# ", "## ", 1)]
    return "\n".join(lines)
