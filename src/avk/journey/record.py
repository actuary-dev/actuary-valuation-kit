"""One line for each step that was timed or noted. Nothing leaves this computer.

The record holds the step, the times and the exit code. It never holds the command, a path or
a person. A line is only ever added, under a lock of the file itself.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, ValidationError

from avk.runs.operator.report import private_text
from avk.runtime.errors import InputError

type Step = Literal["import", "check", "run", "review", "pack"]

SCHEMA = "avk.journey/1"
STEPS: tuple[Step, ...] = ("import", "check", "run", "review", "pack")
KINDS = ("hands-on", "waiting")
_LOCKED_BYTE = 2**30  # far beyond the text, so a reader is never disturbed

type Clock = Callable[[], float]
type Now = Callable[[], datetime]


class _Line(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Header(_Line):
    schema_: Annotated[Literal["avk.journey/1"], Field(alias="schema")]
    name: str
    scope: str
    started: AwareDatetime


class Entry(_Line):
    """Time spent on one step: measured around a command, or entered by a person."""

    step: Step
    source: Literal["measured", "entered"]
    kind: Literal["command", "hands-on", "waiting"]
    seconds: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    at: AwareDatetime  # when the command began, or when the time was entered
    attempt: Annotated[StrictInt, Field(ge=1)] | None = None  # measured entries only
    exit_code: StrictInt | None = None


class Journey(BaseModel):
    """A record as it stands: what it is about, and its entries in the order they were added."""

    model_config = ConfigDict(frozen=True)
    name: str
    scope: str
    entries: tuple[Entry, ...]


def _utc() -> datetime:
    return datetime.now(UTC)


def _line(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, ensure_ascii=False) + "\n").encode("utf-8")


def _stated(text: str, what: str) -> str:
    text = " ".join(text.split())
    if not text:
        raise InputError(f"Give the record a {what}.")
    if private_text(text):
        raise InputError(f"The {what} would put a local path into the record.")
    return text


def start_journey(path: str | Path, name: str, scope: str, *, now: Now = _utc) -> Path:
    """Begin a record. Nothing is timed until you say so for each step."""
    path = Path(path)
    header = {
        "schema": SCHEMA,
        "name": _stated(name, "name"),
        "scope": _stated(scope, "scope"),
        "started": now().isoformat(timespec="seconds"),
    }
    try:
        with path.open("xb") as stream:
            stream.write(_line(header))
    except FileExistsError:
        raise InputError(f"{path.name} already exists. Choose a new name.") from None
    except OSError as error:
        raise InputError(f"{path.name} cannot be written here.") from error
    return path


def _parsed(name: str, content: bytes) -> Journey:
    number = 1
    try:
        text = content.decode("utf-8")
        if not text.endswith("\n"):
            number = text.count("\n") + 1
            raise ValueError("the last line is cut off")
        first, *rest = text.splitlines()
        header = _Header.model_validate_json(first)
        entries = []
        for number, line in enumerate(rest, 2):  # noqa: B007 - the message below names the line
            entries.append(Entry.model_validate_json(line))
    except (ValueError, ValidationError) as error:
        raise InputError(
            f"{name} is not a journey record, or line {number} is damaged. Nothing was changed. "
            "Use a copy, or start a new record."
        ) from error
    return Journey(name=header.name, scope=header.scope, entries=tuple(entries))


def load_journey(path: str | Path) -> Journey:
    path = Path(path)
    try:
        return _parsed(path.name, path.read_bytes())
    except OSError as error:
        raise InputError(f"{path.name} cannot be read. Start a record first.") from error


@contextmanager
def _locked(stream: IO[bytes], name: str, patience: float = 30.0) -> Iterator[None]:
    """Hold the file for one writer. The system lets go of it if this process ends."""
    if sys.platform == "win32":
        import msvcrt

        def hold(on: bool) -> None:
            stream.seek(_LOCKED_BYTE)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK if on else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        def hold(on: bool) -> None:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB if on else fcntl.LOCK_UN)

    end = time.monotonic() + patience
    while True:
        try:
            hold(True)
            break
        except OSError:
            if time.monotonic() > end:
                raise InputError(f"{name} is held by another program. Try again.") from None
            time.sleep(0.02)
    try:
        yield
    finally:
        hold(False)


def _add(path: Path, step: str, source: str, kind: str, seconds: float, at: datetime,
         exit_code: int | None = None) -> Entry:  # fmt: skip
    """Add one entry. The attempt is counted while no one else can write."""
    if step not in STEPS:
        raise InputError(f"{step} is not a step. Choose one of: {', '.join(STEPS)}.")
    try:
        stream = path.open("r+b", buffering=0)
    except OSError as error:
        raise InputError(f"{path.name} cannot be opened. Start a record first.") from error
    with stream, _locked(stream, path.name):
        stream.seek(0)
        known = _parsed(path.name, stream.read())
        attempt = None
        if source == "measured":
            attempt = 1 + sum(e.step == step and e.source == source for e in known.entries)
        value = {
            "step": step,
            "source": source,
            "kind": kind,
            "seconds": round(float(seconds), 3),
            "at": at.isoformat(timespec="seconds"),
            **({} if attempt is None else {"attempt": attempt, "exit_code": exit_code}),
        }
        entry = Entry.model_validate(value)
        stream.seek(0, os.SEEK_END)
        stream.write(_line(value))
        os.fsync(stream.fileno())
    return entry


def note_step(path: str | Path, step: str, minutes: float, kind: str, *, now: Now = _utc) -> Entry:
    """Add time that a person measured. It stays marked as entered."""
    if kind not in KINDS:
        raise InputError(f"{kind} is not a kind of time. Choose one of: {', '.join(KINDS)}.")
    if not 0 <= minutes < float("inf"):
        raise InputError("Give the minutes as a number that is not negative.")
    return _add(Path(path), step, "entered", kind, minutes * 60, now())


def time_step(
    path: str | Path,
    step: str,
    command: Sequence[str],
    *,
    clock: Clock = time.monotonic,
    now: Now = _utc,
) -> tuple[int, str | None]:
    """Run a command and add how long it took. Its output and exit code pass through.

    The second value says why no entry was added, if it could not be: the result of the
    command counts more than its time.
    """
    path = Path(path)
    if step not in STEPS:
        raise InputError(f"{step} is not a step. Choose one of: {', '.join(STEPS)}.")
    load_journey(path)  # a damaged record is refused before the command runs
    program = shutil.which(command[0]) if command else None
    if program is None:
        raise InputError("The command after -- was not found. Nothing was run or recorded.")
    at, begun = now(), clock()
    try:
        exit_code = subprocess.run([program, *command[1:]], check=False).returncode
    except KeyboardInterrupt:
        exit_code = 130
    seconds = clock() - begun
    try:
        _add(path, step, "measured", "command", seconds, at, exit_code)
    except (InputError, OSError) as error:
        return exit_code, f"The time was not recorded: {error}"
    return exit_code, None
