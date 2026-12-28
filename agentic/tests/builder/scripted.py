"""A model that answers from a list, so that the loop is tested without a provider."""

from typing import Any

from avk_agents.builder.shapes import Code, File, Hand, Second, Shape, Spec
from avk_agents.plugs.ask import Answer
from avk_agents.plugs.talk import ModelError


class Scripted:
    label = "scripted"

    def __init__(self, *answers: Shape | ModelError, cost: float = 0.5) -> None:
        self.answers, self.cost = list(answers), cost
        self.asked: list[tuple[str, list[dict[str, Any]]]] = []

    def ask(
        self, system: str, messages: list[dict[str, Any]], shape: Any, dollars: float, stop: Any
    ) -> Any:
        self.asked.append((system, list(messages)))
        if dollars < self.cost:
            raise ModelError("The money limit of this build is reached.")
        answer = self.answers.pop(0)
        if isinstance(answer, ModelError):
            raise answer
        assert isinstance(answer, shape)
        return Answer(answer, answer.model_dump_json(), self.cost)


def spec(**changed: Any) -> Spec:
    held: dict[str, Any] = {
        "questions": [],
        "cannot": "",
        "name": "Decreasing term",
        "folder": "decreasing-term",
        "base": "TERM",
        "text": "The cover falls by an equal amount at each anniversary.",
        "assumptions": ["The premium stays level."],
        "results": [
            {"column": "CASHFLOWS_COVER_IN_FORCE_BE", "meaning": "Cover in force", "new": True}
        ],
        "basis": "",
        "columns": [],
    }
    return Spec.model_validate(held | changed)


def code(files: dict[str, str] | None = None, **changed: Any) -> Code:
    listed = [File(path=path, content=text) for path, text in (files or {}).items()]
    held = {"stands": False, "note": "Written.", "projection_years": 11, "files": listed}
    return Code.model_validate(held | changed)


def second(independent: str = "", hand: Hand | None = None, **changed: Any) -> Second:
    held = {"stands": False, "note": "Worked out.", "independent": independent, "hand": hand}
    return Second.model_validate(held | changed)
