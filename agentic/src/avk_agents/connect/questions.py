"""The question that a build asks a connected tool, in the folder of that build.

A tool may start AVK's server once for each of its conversations. The one that builds asks, and
any of them reads the question and answers: so the question is a file, not something in memory."""

import contextlib
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from avk_agents.builder.shapes import Code, LookUp, Second, Spec
from avk_agents.plugs.files import read_table, replace_text

SHAPES: dict[str, type[BaseModel]] = {s.__name__: s for s in (Spec, LookUp, Code, Second)}


@dataclass(frozen=True)
class Question:
    """What a build waits for."""

    number: int  # so that a late call never reads or answers another question
    shape: type[BaseModel]
    whole: str  # everything the author needs, also in a new conversation
    new: str  # what this author has not seen yet


def _answer(folder: Path, number: int) -> Path:
    return folder / f"answer-{number}.json"


def ask(folder: Path, question: Question, stop: threading.Event, seconds: float) -> str:
    """The answer to a question, or nothing when the build is stopped or its time is over."""
    held = {**vars(question), "shape": question.shape.__name__}
    replace_text(folder / "question.json", json.dumps(held, ensure_ascii=False))
    ends = time.monotonic() + seconds
    try:
        while not stop.is_set() and time.monotonic() < ends:
            with contextlib.suppress(OSError, ValueError):  # not there yet, or half written
                text = _answer(folder, question.number).read_text(encoding="utf-8")
                json.loads(text)
                return text
            stop.wait(0.2)
        return ""
    finally:
        # On Windows a file stays while another server reads it. The question goes first, because
        # without its answer it would look open again.
        with contextlib.suppress(OSError):
            (folder / "question.json").unlink()
            for path in folder.glob("answer-*.json"):
                path.unlink()


def asked(folder: Path) -> Question | None:
    """The question of this build that nobody has answered yet."""
    held = read_table(folder / "question.json")
    shape = SHAPES.get(held.get("shape", ""))
    if shape is None or _answer(folder, held["number"]).exists():
        return None
    return Question(held["number"], shape, held["whole"], held["new"])


def answer(folder: Path, number: int, text: str) -> bool:
    """Give an answer. False if another conversation was first."""
    try:
        with _answer(folder, number).open("x", encoding="utf-8", newline="\n") as file:
            file.write(text)
    except FileExistsError:
        return False
    return True
