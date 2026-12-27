"""The honesty check: a figure in the assistant's words must be one the person can see.

Text is released a sentence at a time. A sentence with a figure that is on no card, in no
proposal and not in the person's own words is left out.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from . import cards

SCALES = {
    "k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9,
    "lakh": 1e5, "lakhs": 1e5, "crore": 1e7, "crores": 1e7, "hundred": 1e2,
}  # fmt: skip
FIGURE = re.compile(
    r"(?<![\w.,])(?P<n>(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?)\s*"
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
# A larger number in words without a unit: "forty-two". Small ones, as in "two runs", are speech.
BARE = re.compile(
    r"\b(?P<words>(?:" + "|".join(SMALL[13:]) + r"|(?:" + "|".join(TENS) + r")(?:[ -](?:"
    + "|".join(SMALL[1:10]) + r"))?))\b(?![\s-]*(?:per ?cent|percent|hundred|thousand|million"
    r"|billion|lakh|crore))",
    re.IGNORECASE,
)  # fmt: skip
# Text whose digits are names, not figures.
NAMES = re.compile(r"\bIFRS \d{1,2}\b(?![.,]?\d)|^\s*\d{1,2}[.)]\s", re.MULTILINE)
# Digits written against letters: a name such as P12 or a run id, or a figure such as INR900.
GLUED = re.compile(r"(?<![\w.,])(?=[\w.-]*\d)(?:[^\W\d]|_)[\w-]*(?:[.,]\w+)*|\b\d{8}-\d{6}-\w{4}\b")
# A change in words, and the percentages that mean the same.
CHANGES = (
    (r"doubl(?:e|ed|es|ing)|twice|twofold", (100.0, 200.0, 2.0)),
    (r"tripl(?:e|ed|es|ing)|threefold", (200.0, 300.0, 3.0)),
    (r"halv(?:e|ed|es|ing)", (-50.0, 0.5)),
    (r"by half", (50.0,)),
    (r"two[ -]thirds", (66.7,)),
    (r"(?:a|one)[ -]third", (33.3,)),
    (r"three[ -]quarters", (75.0,)),
    (r"(?:a|one)[ -]quarter", (25.0,)),
)
WORDED_CHANGE = tuple((re.compile(rf"\b(?:{words})\b", re.I), held) for words, held in CHANGES)
# Words that give the figure beside them a sign, or leave it open.
SIGNS = (
    (
        r"down(?:wards?)?|falls?|fell|fallen|falling|drops?|dropped|dropping|declin(?:e|es|ed|ing)"
        r"|decreas(?:e|es|ed|ing)|reduc(?:e|es|ed|ing|tions?)|lower(?:s|ed|ing)?|less|fewer|below"
        r"|smaller|los(?:e|es|t|ing)|cuts?|cutting|shrinks?|shrank|lighter|off",
        -1,
    ),
    (
        r"up(?:wards?)?|ris(?:e|es|en|ing)|rose|increas(?:e|es|ed|ing)|gain(?:s|ed|ing)?"
        r"|gr(?:ow|ows|ew|own|owth)|higher|more|above|larger|bigger|heavier|raises?|raised|raising"
        r"|climb(?:s|ed)?|jump(?:s|ed)?|add(?:s|ed)|plus|positive",
        1,
    ),
    (r"differ(?:s|ed|ence)?|gap|apart|moved?|changed|shifted|costs?|better|worse", 0),
)
NAMED = ((r"loss(?:es)?|deficit|shortfall", -1), (r"profits?|surplus", 1))
CURRENCY = r"(?-i:[A-Z]{3})"
MONEY = rf"(?:{CURRENCY} ?|[^\w\s.,()-] ?)?"
LINK = (
    r"\W*\b(?:by|of|is|was|were|are|about|around|roughly|nearly|almost|approximately|some|over"
    rf"|under|only|just|a|an|the|another|further|{CURRENCY})\b"
)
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


def _last(text: str, words: Iterable[tuple[str, int]], rest: str) -> int | None:
    """The sign of the last of these words that has only `rest` after it."""
    found = [
        (match.start(), sign)
        for pattern, sign in words
        for match in re.finditer(rf"\b(?:{pattern})\b{rest}", text, re.IGNORECASE)
    ]
    return max(found)[1] if found else None


def way(text: str, start: int, end: int) -> int | None:
    """The sign that words give a figure: 1, -1, 0 for either way, None when no word does."""
    before = text[:start]
    if re.search(rf"(?:(?<![\w)%])[-\u2013]|\u2212 ?|\b(?:minus|negative) ){MONEY}$", before, re.I):
        return -1
    for pattern, sign in (*SIGNS, (r"loss|deficit|shortfall", -1), (r"profit|surplus", 1)):
        if re.match(rf"[ (]{{0,2}}(?:{pattern})\b", text[end:], re.IGNORECASE):
            return sign
    if earlier := list(FIGURE.finditer(before)):  # "fell by 7,000, or 14%", "7,000 lower (14%)"
        first = earlier[-1]
        if re.fullmatch(rf"(?: \w+)?,? ?(?:\(|or\b)(?:{LINK})*\W*", before[first.end() :], re.I):
            return way(text, first.start(), first.end())
    near = re.split(r"[;:]|,(?!\d)|\.\s", before)[-1]
    if re.search(rf"\bby(?:{LINK})*\W*$", near, re.IGNORECASE):
        return _last(near, SIGNS, "")  # "it reduced the profit by"
    return _last(near, SIGNS + NAMED, rf"(?:{LINK})*\W*$")


def numbers(text: str, *, said: bool = False) -> list[float]:
    """The figures in a sentence, unscaled, for what the person or the code wrote. A person's
    figure without a word for its sign counts both ways."""
    found = []
    for match in FIGURE.finditer(text):
        value = float(match["n"].replace(",", ""))
        sign = way(text, match.start(), match.end())
        for size in (value, value * SCALES.get((match["unit"] or "").lower(), 1.0)):
            both = sign == 0 or (sign is None and said)
            found += [size, -size] if both else [size * (sign or 1)]
    return found


class Shown:
    """Everything a person can see figures in: cards, proposals and their own messages. The
    digits in `labels`, which people gave their runs, do not count."""

    def __init__(self, labels: Iterable[str] = ()) -> None:
        self.values: set[float] = set()
        self.texts: list[str] = []
        held = sorted({one for one in labels if re.search(r"\d", one)}, key=len, reverse=True)
        self._in_text, self._in_speech = None, None
        if held:
            whole = "|".join(map(re.escape, held))
            worded = "|".join(re.escape(one) for one in held if re.search(r"[^\W\d_]", one))
            quoted = rf"[\"“'‘*`]+(?:{whole})[\"”'’*`.,]+"
            free = rf"|(?<!\w)(?:{worded})(?!\w)" if worded else ""
            self._in_text = re.compile(rf"{quoted}|\A(?:{whole})\Z{free}")
            after = rf"|(?<=\brun )(?:{worded})(?!\w)" if worded else ""
            self._in_speech = re.compile(quoted + after)

    def add(self, *items: Any) -> None:
        for item in items:
            self.values.update(cards.figures(item))
            self._read(item)

    def add_said(self, text: str) -> None:
        """What the person wrote counts as they wrote it."""
        self.texts.append(text)
        self.values.update(numbers(text, said=True))

    def _read(self, item: Any) -> None:
        if isinstance(item, str):
            self.texts.append(item)
            self.values.update(numbers(self._in_text.sub(" ", item) if self._in_text else item))
        elif isinstance(item, dict):
            for key, part in item.items():
                if key != "sources":
                    self._read(part)
        elif isinstance(item, list | tuple):
            for part in item:
                self._read(part)

    def holds(self, value: float, step: float, sign: int | None, *, percent: bool) -> bool:
        """Whether some value shown rounds to this one; `step` is the last digit's size."""
        room = step / 2 * (1 + 1e-9)
        return any(
            abs(seen * scale - one) <= room
            for one in ((value, -value) if sign == 0 else (value * (sign or 1),))
            for scale in ((1, 100) if percent else (1,))
            for seen in self.values
        )

    def _named(self, token: str) -> bool:
        whole = re.compile(rf"(?<![\w-]){re.escape(token)}(?![\w-])")
        return any(whole.search(text) for text in self.texts)

    def supports(self, sentence: str) -> bool:
        if any(letter.isnumeric() and not letter.isdecimal() for letter in sentence):
            return False  # a figure in a sign such as one half or a circled number
        for date in DATE.findall(sentence):
            if not any(date in text for text in self.texts):
                return False
        if self._in_speech:
            sentence = self._in_speech.sub(" ", sentence)
        rest = NAMES.sub(" ", DATE.sub(" ", sentence))
        # A name must be on screen as it is written. Any other one is read as the figure in it.
        rest = GLUED.sub(
            lambda m: " " if self._named(m[0]) else re.sub(r"^\D+", " ", m[0].strip("_")), rest
        )
        for pattern, held in WORDED_CHANGE:
            if (found := pattern.search(rest)) and not any(
                self.holds(abs(value), abs(value) / 10, sign, percent=True)
                for value in held
                for sign in ({-1 if value < 0 else way(rest, found.start(), found.end())})
            ):
                return False
        for match in WORDED.finditer(rest):
            said = _spoken(match["words"])
            unit = match["unit"].lower()
            scale = SCALES.get(unit, 1.0)
            step = 1.0
            if said is not None and LOOSE.search(rest[: match.start()]):
                step = _rounded(said)
            sign = way(rest, match.start(), match.end())
            if said is None or not self.holds(
                said * scale, step * scale, sign, percent="cent" in unit
            ):
                return False
        for match in BARE.finditer(rest):
            said = _spoken(match["words"])
            sign = way(rest, match.start(), match.end())
            if said is None or not self.holds(said, 1.0, sign, percent=False):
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
            sign = way(rest, match.start(), match.end())
            if not self.holds(value * scale, step * scale, sign, percent=percent):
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
