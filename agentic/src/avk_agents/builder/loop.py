"""From a brief to a proven package: specification, code, checks, a second calculation by an
author who never sees the code, comparison, repair within limits, and a report of the facts."""

import logging
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from avk_agents.builder import engine, prompts
from avk_agents.builder.hand import HandError, work_out
from avk_agents.builder.shapes import Code, Second, Shape, Spec
from avk_agents.plugs.ask import Answer
from avk_agents.plugs.talk import ModelError

LOG = logging.getLogger(__name__)
Status = Literal["running", "waiting", "ready", "stopped"]
Told = Callable[[str, dict[str, Any]], None]  # event name and data


class Model(Protocol):
    """What a build needs of an AI: `plugs.ask.Shaped`, or a script in the tests."""

    label: str

    def ask[T: Shape](
        self, system: str, messages: list[dict[str, Any]], shape: type[T], dollars: float
    ) -> Answer[T]:
        """The answer to a conversation, for at most `dollars`."""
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

        def told(item: dict[str, str]) -> None:
            self.state.checks.append(item)
            self.told("check", item)

        report = engine.check_package(
            folder, compare=compare, seconds=self.limits.check_seconds, told=told, stop=self.stop
        )
        if self.stop.is_set():
            raise Cancelled("You stopped this build.")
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


class Loop(Build):
    """A build whose specification, formulas and second calculation a model writes."""

    def __init__(self, state: State, model: Model, *given: Any) -> None:
        super().__init__(state, *given)
        self.model = model
        self.spent_before, self.repairs_before = state.spent, state.repairs
        self.ends = time.monotonic() + self.limits.minutes * 60

    def ask[T: Shape](self, system: str, talk: list[dict[str, Any]], shape: type[T]) -> T:
        """The next answer of a conversation, which is only ever added to."""
        for attempt in (1, 2):
            if self.stop.is_set():
                raise Cancelled("You stopped this build.")
            if time.monotonic() > self.ends:
                raise Stopped(f"The time limit of {self.limits.minutes:g} minutes is reached.")
            left = self.limits.dollars - (self.state.spent - self.spent_before)
            try:
                reply = self.model.ask(system, talk, shape, left)
            except ModelError as error:
                self.state.spent += error.cost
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
        spec, folder = self.specify()
        if spec is None or folder is None:
            return
        code_talk = [{"role": "user", "content": prompts.code_request(spec, folder)}]
        self.write_code(folder, code_talk)
        second_talk = [{"role": "user", "content": prompts.second_request(spec, folder)}]
        report = self.prove(spec, folder, code_talk, second_talk)
        self.state.report = report_text(self.state, spec, folder, report)
        detail = "Every check passes. Read the report, then enable the product if it is right."
        self.end("ready", "ready", detail)
        self.told("ready", {"code": report.code, "proven": report.proven})

    def specify(self) -> tuple[Spec | None, Path | None]:
        state = self.state
        self.stage("specification", "Writing the specification")
        before = "" if state.spec is None else prompts.spec_text(kept(state.spec))
        first = prompts.spec_request(state.brief, state.notes, before)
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
            try:
                folder = self.start_package(spec)
            except (engine.AvkError, OSError, ValueError) as error:
                self.repair(talk, f"The package cannot be started: {error}. Correct this.")
                continue
            state.spec = spec.model_dump()
            return spec, folder

    def start_package(self, spec: Spec) -> Path:
        """A new package, or the one of this build when only its formulas change."""
        state = self.state
        if state.slug and state.spec is not None:
            folder = engine.package_folder(self.workspace, state.slug)
            held = kept(state.spec)
            if folder.is_dir() and (
                (held.base, held.basis, held.columns) == (spec.base, spec.basis, spec.columns)
            ):
                return folder
            if folder.is_dir():
                past = f"before-{int(time.time())}"
                engine.put_aside(folder, self.original.parent / past)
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

    def write_code(self, folder: Path, talk: list[dict[str, Any]]) -> None:
        """Ask for the formulas until the package passes every check that needs no figures."""
        self.stage("code", "Writing the formulas")
        while True:
            fault = self.take_code(folder, self.ask(prompts.CODE, talk, Code))
            if not fault:
                self.stage("compile", "Checking and compiling the formulas")
                fault = faults(self.check(folder, compare=False))
            if not fault:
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
        self.state.log.append(f"Product: {code.note}")
        self.told("file", {"files": sorted(files), "note": code.note})
        return ""

    def take_second(self, folder: Path, spec: Spec, second: Second) -> str:
        try:
            if second.hand is not None:
                tables = engine.example_tables(folder)
                figures, shown = work_out(second.hand, tables, spec.name)
                _write(folder / "checks" / "hand.csv", figures)
                _write(folder / "checks" / "hand.md", shown)
        except HandError as error:
            return f"The hand calculation cannot be worked out: {error}"
        if second.independent.strip():
            _write(folder / "checks" / "independent.py", second.independent)
        self.state.log.append(f"Second calculation: {second.note}")
        self.told("file", {"files": ["checks/"], "note": second.note})
        return ""

    def prove(
        self,
        spec: Spec,
        folder: Path,
        code_talk: list[dict[str, Any]],
        second_talk: list[dict[str, Any]],
    ) -> engine.Report:
        """Compare two sets of figures. A difference goes to the author of the product first and
        then to the other author, in turn; each sees figures only, never the other's work."""
        self.stage("second_calculation", "Working out the figures a second time")
        fault = self.take_second(folder, spec, self.ask(prompts.SECOND, second_talk, Second))
        product_next, stands = True, ""
        while True:
            own = bool(fault)  # the second calculation could not even be written down
            if not fault:
                self.stage("comparison", "Comparing the two sets of figures")
                report = self.check(folder, compare=True)
                fault = faults(report) or missing(spec, report)
                if not fault:
                    return report
                own = second_is_wrong(report)
            if own or not product_next:
                self.stage("second_calculation", "Checking the second calculation")
                told = "If the example changed, use it as it is now."
                self.repair(second_talk, f"The figures are not proven yet:\n{fault}\n{told}")
                second = self.ask(prompts.SECOND, second_talk, Second)
                note, stood = second.note, second.stands
                fault = "" if stood else self.take_second(folder, spec, second)
                product_next = product_next if own else True
            else:
                self.stage("code", "The figures differ: checking the product")
                self.repair(code_talk, f"The figures are not proven yet:\n{fault}")
                code = self.ask(prompts.CODE, code_talk, Code)
                note, stood = code.note, code.stands
                wrong = "" if stood else self.take_code(folder, code)
                if wrong:
                    code_talk.append({"role": "user", "content": wrong})
                product_next = bool(wrong)
                fault = ""
            if stood and stands:
                raise Stopped(
                    "The two authors read the specification differently, so nothing is proven. "
                    f"One says: {stands} The other says: {note}"
                )
            stands = note if stood else ""


def questions_text(state: State) -> str:
    lines = ["# Questions before this is built", "", "The answers change what the product does."]
    for number, item in enumerate(state.questions, 1):
        lines += ["", f"{number}. **{item['question']}** {item['why']} Usual: {item['usual']}"]
    lines += ["", "Press Ask for a change to answer. Write `usual` to take the usual answers."]
    return "\n".join(lines) + "\n"


def failed(report: engine.Report) -> list[dict[str, str]]:
    return [item for item in report.checks if item["status"] == "failed"]


def faults(report: engine.Report) -> str:
    return "\n".join(f"- {item['name']}: {item['detail'][:1500]}" for item in failed(report))


def second_is_wrong(report: engine.Report) -> bool:
    """Whether the fault lies in the second author's files: the file cannot be used, or only the
    hand figures differ while the full second calculation agrees with the product."""
    broken = ("checks/independent.py", "calculate ", "The second calculation ")
    if any(item["detail"].startswith(broken) for item in failed(report)):
        return True
    agrees = any(i["name"] == engine.SECOND and i["status"] == "passed" for i in report.checks)
    return agrees and all("igure" in item["name"] for item in failed(report))


def kept(spec: dict[str, Any]) -> Spec:
    """A saved specification. One from before policy columns could be declared has none."""
    return Spec.model_validate({"columns": []} | spec)


def missing(spec: Spec, report: engine.Report) -> str:
    """A new result of the specification that the product leaves out."""
    absent = [r.column for r in spec.results if r.new and r.column not in report.added]
    return "\n".join(f"- The product writes no result {name}." for name in absent)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def check_lines(report: engine.Report) -> list[str]:
    return [f"- {item['status']}: {item['name']}. {item['detail']}" for item in report.checks]


def report_text(state: State, spec: Spec, folder: Path, report: engine.Report) -> str:
    """The report, written from what happened and not by the model."""
    lines = [
        f"# {spec.name} ({report.code})",
        "",
        "Every check passes." if report.proven else "Not proven.",
        "Two authors worked from the same specification and never saw each other's work. Read the "
        "specification below: nobody but you can say that it is the product you meant.",
        "",
        "## Checks",
        "",
    ]
    lines += check_lines(report)
    lines += ["", "## How it was made", ""]
    lines += [f"- {line}" for line in state.log]
    lines += [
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
        "",
        (folder / "checks" / "hand.md").read_text(encoding="utf-8").replace("# ", "## ", 1),
    ]
    return "\n".join(lines)
