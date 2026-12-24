"""The honesty check: a figure in the assistant's words must be one the person can see.

Text is released a sentence at a time. A sentence with a figure that is on no card, in no
proposal and not in the person's own words is left out.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from .cards import figures

SCALES = {
    "k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9,
    "lakh": 1e5, "lakhs": 1e5, "crore": 1e7, "crores": 1e7, "hundred": 1e2,
}  # fmt: skip
FIGURE = re.compile(
    r"(?<![\w.,])(?P<n>\d[\d,]*(?:\.\d+)?|\.\d+)\s*"
    r"(?P<unit>%|(?:per ?cent|percentage points?|pct|points?|thousand|million|billion|lakhs?"
    r"|crores?|hundred|bn|mn|k|m)\b)?",
    re.IGNORECASE,
)
SMALL = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
WORDS = {word: float(n) for n, word in enumerate(SMALL)}
WORDS |= {word: 10.0 * n for n, word in enumerate(TENS, 2)}
WORDS |= {"half": 0.5, "quarter": 0.25, "a": 1.0, "an": 1.0}
WORDED = re.compile(
    r"\b(?P<words>(?:(?:" + "|".join(WORDS) + r"|hundred|and|of|point)[\s-]+)+)"
    r"(?P<unit>per ?cent|percentage points?|hundred|thousand|million|billion|lakhs?|crores?)\b",
    re.IGNORECASE,
)
# Text whose digits are names, not figures.
NAMES = re.compile(r"\bIFRS \d+|\b\d{8}-\d{6}-[0-9a-f]{4}\b|^\s*\d{1,2}[.)]\s", re.MULTILINE)
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
LOOSE = re.compile(
    r"\b(about|around|roughly|nearly|almost|approximately|some|over|under)\s*$", re.I
)
END = re.compile(r"(?<=[.!?])[\"')*]*\s+|\n+")
# A run said to have happened. In a turn that follows no approval, nothing did.
CLAIM = re.compile(
    r"\b(?:I|we)(?: have|'ve|’ve)?(?: now| just| already| also)* "
    r"(?:ran|run|re-?ran|re-?run|started|launched|executed|applied|approved|changed|updated|saved"
    r"|sent|deleted|posted)\b(?! (?:a|the|this|your) (?:comparison|check|look|search|trace))"
    r"|\b(?:runs?|valuations?|sensitivit\w+|shocks?|changes?|it|they)\b(?:'s|’s| is| are| has been"
    r"| have been| has| have| was| were)(?: now| just)+ "
    r"(?:running|started|finished|completed?|done|applied|executed|run|saved|sent)\b",
    re.IGNORECASE,
)
NOT_DONE = (
    "Nothing was run, changed or sent just now. That happens only when you approve a proposal."
)
LEFT_OUT = "I left out a figure that is not in the results shown here."


def _spoken(text: str) -> float | None:
    total = 0.0
    for word in re.split(r"[\s-]+", text.lower().strip()):
        if word in ("and", "of", ""):
            continue
        if word == "point":
            return None
        if word == "hundred":
            total = (total or 1.0) * 100
        elif word in ("a", "an") and total:
            continue
        else:
            total += WORDS[word]
    return total


def _rounded(value: float) -> float:
    """The size of the last digit that is not a zero: 100 for 900."""
    step = 1.0
    while value and value % (step * 10) == 0:
        step *= 10
    return step


def numbers(text: str) -> list[float]:
    """The figures in a sentence, unscaled, for what the person or the code wrote."""
    found = []
    for match in FIGURE.finditer(text):
        value = float(match["n"].replace(",", ""))
        found += [value, value * SCALES.get((match["unit"] or "").lower(), 1.0)]
    return found


class Shown:
    """Everything a person can see figures in: cards, proposals and their own messages."""

    def __init__(self) -> None:
        self.values: set[float] = set()
        self.texts: list[str] = []

    def add(self, *items: Any) -> None:
        for item in items:
            self.values.update(abs(value) for value in figures(item))
            self._read(item)

    def _read(self, item: Any) -> None:
        if isinstance(item, str):
            self.texts.append(item)
            self.values.update(numbers(item))
        elif isinstance(item, dict):
            for key, part in item.items():
                if key != "sources":
                    self._read(part)
        elif isinstance(item, list | tuple):
            for part in item:
                self._read(part)

    def holds(self, value: float, step: float, *, percent: bool) -> bool:
        """Whether some value shown rounds to this one; `step` is the last digit's size."""
        room = step / 2 * (1 + 1e-9)
        return any(
            abs(seen - value) <= room or (percent and abs(seen * 100 - value) <= room)
            for seen in self.values
        )

    def supports(self, sentence: str) -> bool:
        for date in DATE.findall(sentence):
            if not any(date in text for text in self.texts):
                return False
        rest = NAMES.sub(" ", DATE.sub(" ", sentence))
        for match in WORDED.finditer(rest):
            said = _spoken(match["words"])
            unit = match["unit"].lower()
            scale = SCALES.get(unit, 1.0)
            step = 1.0
            if said is not None and LOOSE.search(rest[: match.start()]):
                step = _rounded(said)
            if said is None or not self.holds(said * scale, step * scale, percent="cent" in unit):
                return False
        for match in FIGURE.finditer(rest):
            digits = match["n"].replace(",", "")
            unit = (match["unit"] or "").lower()
            scale = SCALES.get(unit, 1.0)
            step = 10.0 ** -len(digits.partition(".")[2])
            value = float(digits)
            if LOOSE.search(rest[: match.start()]) and "." not in digits:
                step = _rounded(value)
            percent = unit.startswith(("%", "per", "pct", "point"))
            if not self.holds(value * scale, step * scale, percent=percent):
                return False
        return True


class Prose:
    """Text on its way to the person."""

    def __init__(self, shown: Shown, *, approved: bool = False) -> None:
        self.shown, self._held, self.left_out = shown, "", 0
        self.approved, self.claimed = approved, 0  # whether this turn follows an approval

    def _keep(self, sentences: Iterable[str]) -> str:
        kept = []
        for sentence in sentences:
            if not self.approved and CLAIM.search(sentence):
                self.claimed += 1
            elif self.shown.supports(sentence):
                kept.append(sentence)
            else:
                self.left_out += 1
        return "".join(kept)

    def feed(self, piece: str) -> str:
        self._held += piece
        done, start = [], 0
        for match in END.finditer(self._held):
            if match.end() == len(self._held) and "\n" not in match[0]:
                break  # more of the gap may follow
            done.append(self._held[start : match.end()])
            start = match.end()
        self._held = self._held[start:]
        return self._keep(done)

    def end(self) -> str:
        rest, self._held = self._held, ""
        text = self._keep([rest]) if rest else ""
        if self.left_out:
            text = f"{text.rstrip()}\n\n{LEFT_OUT}"
            self.left_out = 0
        if self.claimed:
            text = f"{text.rstrip()}\n\n{NOT_DONE}"
            self.claimed = 0
        return text
