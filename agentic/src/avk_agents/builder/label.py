"""The label of a product: what was checked, by whom and when. It is written from what happened and
stays with the product, so that everybody who meets it can decide how far to trust it."""

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

FILE = "label.json"
AVK, AVK_AGAIN = "AVK, from your settings", "other code that comes with AVK"
Outcome = Literal["agrees", "differs", "open"]
HEADLINES = {  # the worst first
    "differs": ("A second calculation differs", "warn"),
    "open": ("The second calculation is not finished", "warn"),
    "agrees": ("A second calculation agrees", "ok"),
}


@dataclass(frozen=True)
class Second:
    """One separate calculation of the figures, by an author who never saw the formulas."""

    by: str
    outcome: Outcome
    told: str = ""  # where it differs, or why it is not finished


@dataclass(frozen=True)
class Label:
    digest: str  # of the code that was checked
    when: str
    writer: str
    second: tuple[Second, ...] = ()
    unchecked: tuple[str, ...] = ()  # what AVK's own checks could not say

    def write(self, folder: Path) -> None:
        text = json.dumps(asdict(self), indent=2) + "\n"
        (folder / FILE).write_text(text, encoding="utf-8", newline="\n")

    def lines(self) -> list[str]:
        """The label in sentences."""
        day = datetime.fromisoformat(self.when)
        said = [
            f"AVK's own checks passed on {day.day} {day:%B %Y}.",
            *(f"AVK could not check this. {item}" for item in self.unchecked),
            f"The formulas were written by {self.writer}.",
        ]
        if not self.second:
            said.append("Nobody has worked out the figures a second time.")
        for item in self.second:
            same = item.by == self.writer
            who = "The same AI, in a fresh conversation," if same else _capital(item.by)
            if item.outcome == "open":
                said.append(f"{who} did not finish working the figures out again. {item.told}")
                continue
            agree = "agree" if item.outcome == "agrees" else f"do not agree. {item.told}"
            said.append(
                f"{who} worked the figures out again without seeing the formulas. They "
                f"{agree.rstrip('.')}."
            )
        return said

    def shown(self, digest: str) -> dict[str, Any]:
        """For a screen: a headline, its tone and the sentences. `digest` is of today's code."""
        outcomes = {item.outcome for item in self.second}
        worst = next((name for name in HEADLINES if name in outcomes), "")
        headline, tone = HEADLINES.get(worst, ("No second calculation", "neutral"))
        lines = self.lines()
        if digest != self.digest:
            headline, tone = "Changed since it was checked", "warn"
            lines.append("The formulas were changed after these checks. Check the product again.")
        return {"headline": headline, "tone": tone, "lines": lines}


def read(folder: Path) -> Label | None:
    try:
        held = json.loads((folder / FILE).read_text(encoding="utf-8"))
        second = tuple(Second(**item) for item in held["second"])
        return Label(**held | {"second": second, "unchecked": tuple(held.get("unchecked", ()))})
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]
