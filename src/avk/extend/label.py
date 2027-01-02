"""The label of a product: what was checked, by whom and when. Every check brings it up to date, and
it stays with the product, so that everybody who meets it can decide how far to trust it."""

import json
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from avk.extend.child import FAILED, FIGURES, HAND, NOT_CHECKED, PASSED, SECOND
from avk.extend.guard import BUILD
from avk.extend.packages import Package

FILE = "label.json"
OPINIONS = (HAND, SECOND, FIGURES, "What changed from ")  # they need figures of somebody else
Checks = Iterable[Mapping[str, str]]
Outcome = Literal["agrees", "differs", "open"]
HEADLINES = {  # the worst first
    "differs": ("A second calculation differs", "warn"),
    "open": ("The second calculation is not finished", "warn"),
    "agrees": ("A second calculation agrees", "ok"),
}


@dataclass(frozen=True)
class Second:
    """One separate calculation of the figures, by an author who never saw the formulas."""

    by: str  # empty for the files in checks/, whose author AVK does not know
    outcome: Outcome
    told: str = ""  # where it differs, or why it is not finished


@dataclass(frozen=True)
class Label:
    digest: str  # of the code that was checked
    when: str
    writer: str = ""  # empty when AVK does not know
    second: tuple[Second, ...] = ()
    unchecked: tuple[str, ...] = ()  # what AVK's own checks could not say
    faults: tuple[str, ...] = ()  # what they found

    def write(self, folder: Path) -> None:
        text = json.dumps(asdict(self), indent=2) + "\n"
        (folder / FILE).write_text(text, encoding="utf-8", newline="\n")

    def lines(self) -> list[str]:
        """The label in sentences."""
        day = datetime.fromisoformat(self.when)
        result = "found a fault" if self.faults else "passed"
        said = [
            f"AVK's own checks {result} on {day.day} {day:%B %Y}.",
            *self.faults,
            *(f"AVK could not check this. {item}" for item in self.unchecked),
        ]
        if self.writer:
            said.append(f"The formulas were written by {self.writer}.")
        if not self.second:
            said.append("Nobody has worked out the figures a second time.")
        return said + [self._told(item) for item in self.second]

    def _told(self, item: Second) -> str:
        if not item.by:
            words = {"agrees": "agree with the product", "differs": "differ from the product"}
            result = words.get(item.outcome, "could not be compared")
            return f"The figures in checks/ {result}. {item.told}".strip()
        same = item.by == self.writer
        who = "The same AI, in a fresh conversation," if same else _capital(item.by)
        if item.outcome == "open":
            return f"{who} did not finish working the figures out again. {item.told}"
        agree = "agree" if item.outcome == "agrees" else f"do not agree. {item.told}"
        told = f"{who} worked the figures out again without seeing the formulas. They {agree}"
        return told.rstrip(".") + "."

    def shown(self, digest: str) -> dict[str, Any]:
        """For a screen: a headline, its tone and the sentences. `digest` is of today's code."""
        outcomes = {item.outcome for item in self.second}
        worst = next((name for name in HEADLINES if name in outcomes), "")
        headline, tone = HEADLINES.get(worst, ("No second calculation", "neutral"))
        lines = self.lines()
        if self.faults:
            headline, tone = "AVK's own checks found a fault", "warn"
        if digest != self.digest:
            headline, tone = "Changed since it was checked", "warn"
            lines.append("The formulas were changed after these checks. Check the product again.")
        return {"headline": headline, "tone": tone, "lines": lines}


def read(folder: Path) -> Label | None:
    try:
        held = json.loads((folder / FILE).read_text(encoding="utf-8"))
        lists = {name: tuple(held.get(name, ())) for name in ("unchecked", "faults")}
        return Label(**held | lists | {"second": tuple(Second(**s) for s in held["second"])})
    except (OSError, ValueError, TypeError, KeyError):
        return None


def last_report(package: Package) -> dict[str, Any] | None:
    """The latest report, if it is about the code the package has now."""
    try:
        text = (package.folder / BUILD / "report.json").read_text(encoding="utf-8")
        content = json.loads(text)
    except (OSError, ValueError):
        return None
    same = isinstance(content, dict) and content.get("digest") == package.digest
    return content if same else None


def of(package: Package) -> dict[str, Any] | None:
    """The label of a package as `Label.shown` gives it, or nothing when it was never checked."""
    held = read(package.folder)
    if held is None and (report := last_report(package)):  # of a version without labels
        held = after_checks(package, report.get("checks", ()))
    return held.shown(package.digest) if held else None


def after_checks(package: Package, checks: Checks) -> Label:
    """The label after these checks. It keeps who wrote the formulas and, while the code is the
    same, what others found."""
    checks, held = list(checks), read(package.folder)
    second = held.second if held and held.digest == package.digest else ()
    if new := comparison(checks):
        second = (*(item for item in second if item.by), new)
    return Label(
        package.digest,
        datetime.now().astimezone().isoformat(timespec="seconds"),
        held.writer if held else "",
        second,
        unchecked(checks),
        tuple(f"{item['name']}: {item['detail']}" for item in own_faults(checks)),
    )


def comparison(checks: Checks) -> Second | None:
    """What the figures in checks/ say of the product; nothing, when nothing was to compare. It
    differs only if a figure that can be used differs. Hand figures that contradict a complete
    second calculation which agrees say nothing of the product either."""
    looked = [item for item in checks if item["name"].startswith(OPINIONS)]
    wrong = [item for item in looked if item["status"] == FAILED]
    agrees = {item["name"] for item in looked if item["status"] == PASSED} & {SECOND, FIGURES}
    real = [
        i for i in wrong if "fault" not in i and not (i["name"] == FIGURES and SECOND in agrees)
    ]
    if not looked:
        return None
    if wrong:
        told = (real or wrong)[0]["detail"][:300]
        return Second("", "differs" if real else "open", told)
    return Second("", "agrees") if agrees else Second("", "open", "Nothing was compared.")


def own_faults(checks: Checks) -> list[Mapping[str, str]]:
    """What AVK's own checks found. A second calculation that differs is not among them."""
    return [i for i in checks if i["status"] == FAILED and not i["name"].startswith(OPINIONS)]


def unchecked(checks: Checks) -> tuple[str, ...]:
    """AVK's own checks that said nothing either way."""
    return tuple(
        f"{item['name']}: {item['detail']}"
        for item in checks
        if item["status"] == NOT_CHECKED and not item["name"].startswith(OPINIONS)
    )


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]
