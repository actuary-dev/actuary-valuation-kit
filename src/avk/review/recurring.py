"""What is new since an earlier pack, and the corrections a reviewer asked for.

A recurring close should cost a reviewer only its exceptions. `compare_review_packs` says
what changed since the pack they last read. Requests for a correction are kept in a log
beside the packs, because a pack never changes once written. Neither records an approval.
"""

import csv
import io
import json
import math
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from avk.outputs.names import column_name
from avk.review import verify_pack
from avk.review.controls import TIES
from avk.review.figures import other_currency
from avk.review.findings import INFO, Finding
from avk.runtime.errors import InputError
from avk.runtime.progress import replace_file

LOG_SCHEMA = "avk.review-log/1"


@dataclass(frozen=True)
class InputChange:
    """An input whose content is not the same in both packs."""

    name: str
    role: str
    change: str  # changed, added or removed
    prior_sha256: str
    sha256: str


@dataclass(frozen=True)
class ResultChange:
    """A headline figure in both packs. A value is None when the run left it undefined."""

    product: str
    case: str
    measure: str
    units: str
    prior: float | None
    value: float | None
    change: float | None
    relative: float | None


@dataclass(frozen=True)
class PackChanges:
    """A pack read against an earlier one: exceptions first, then what is as before."""

    prior_title: str
    prior_digest: str
    title: str
    digest: str
    new_points: tuple[Finding, ...]
    changed_points: tuple[Finding, ...]
    repeated_points: tuple[Finding, ...]
    resolved_points: tuple[Finding, ...]
    failing_controls: tuple[str, ...]
    inputs: tuple[InputChange, ...]
    unchanged_inputs: int
    column_matching: str
    results: tuple[ResultChange, ...]
    results_only_in_one: tuple[str, ...]

    @property
    def exceptions(self) -> int:
        """Points and controls a reviewer of the earlier pack has not seen in this form."""
        return len(self.new_points) + len(self.changed_points) + len(self.failing_controls)


class _Pack:
    """A verified pack, from its folder or its zip file."""

    def __init__(self, path: str | Path) -> None:
        path = Path(path)
        digest, _, problems = verify_pack.check(path)
        if digest is None or problems:
            raise InputError(f"{path.name} is not as recorded: " + "; ".join(problems[:5]))
        self.digest = digest
        self._files = verify_pack.Folder(path) if path.is_dir() else verify_pack.Archive(path)

    def json(self, name: str) -> Any:
        if name not in self._files.names:
            return None
        with self._files.open(name) as stream:
            return json.loads(stream.read().decode("utf-8"))

    def rows(self, name: str) -> list[dict[str, str]]:
        with self._files.open(name) as stream:
            return list(csv.DictReader(io.StringIO(stream.read().decode("utf-8"))))

    @property
    def title(self) -> str:
        return str(self.json("review-pack.json")["title"])

    @property
    def points(self) -> list[Finding]:
        return [Finding(**item) for item in self.json("findings.json") if item["severity"] != INFO]


def _points(
    prior: Iterable[Finding], new: Iterable[Finding]
) -> tuple[list[Finding], list[Finding], list[Finding], list[Finding]]:
    """New, changed, repeated and resolved points. The same rule in the same place with other
    figures is a changed point: the reviewer has not seen those figures."""
    seen = Counter(prior)
    repeated, rest = [], []
    for point in new:
        if seen[point]:
            seen[point] -= 1
            repeated.append(point)
        else:
            rest.append(point)
    left = list(seen.elements())
    changed, fresh = [], []
    for point in rest:
        match = next((p for p in left if (p.rule, p.where) == (point.rule, point.where)), None)
        if match is None:
            fresh.append(point)
        else:
            left.remove(match)
            changed.append(point)
    return fresh, changed, repeated, left


def _inputs(prior: _Pack, new: _Pack) -> tuple[list[InputChange], int]:
    def held(pack: _Pack) -> dict[str, dict[str, str]]:
        # A row without a digest is an input of the pack's own reference run only.
        return {row["name"]: row for row in pack.rows("inputs.csv") if row["sha256"]}

    old, now = held(prior), held(new)
    changes = []
    for name in dict.fromkeys((*now, *old)):
        before = old[name]["sha256"] if name in old else ""
        after = now[name]["sha256"] if name in now else ""
        if before != after:
            change = "added" if not before else "removed" if not after else "changed"
            role = (now.get(name) or old[name])["role"]
            changes.append(InputChange(name, role, change, before, after))
    same = sum(name in old and old[name]["sha256"] == now[name]["sha256"] for name in now)
    return changes, same


def _measure(name: str) -> str:
    """A measure under its current name: earlier packs wrote some of its letters small."""
    head, space, column = name.rpartition(" ")
    return f"{head}{space}{column_name(column)}"


def _results(prior: _Pack, new: _Pack) -> tuple[list[ResultChange], list[str]]:
    def headline(pack: _Pack) -> dict[tuple[str, str, str], dict[str, str]]:
        return {
            (row["product"], row["case"], _measure(row["measure"])): row
            for row in pack.rows("results.csv")
            if row["headline"] == "True"
        }

    old, now = headline(prior), headline(new)
    rows, single = [], []
    for key in dict.fromkeys((*now, *old)):
        if key not in old or key not in now:
            single.append(
                f"{' '.join(key)} (only in the {'new' if key in now else 'earlier'} pack)"
            )
            continue
        before, after = (float(r["value"]) if r["value"] else None for r in (old[key], now[key]))
        change = relative = None
        units = now[key]["units"]
        if other_currency(old[key]["units"], units):
            units = f"{units}, {old[key]['units']} in the earlier pack"
        elif before is not None and after is not None:
            change = after - before
            relative = change / abs(before) if before else None
        rows.append(ResultChange(*key, units, before, after, change, relative))
    return rows, single


def _matching(prior: _Pack, new: _Pack) -> str:
    """Whether both imports read their extract by the same column matching."""
    records = [pack.json("import.json") for pack in (prior, new)]
    if not all(records):
        return "" if not any(records) else "Only one of the packs holds a policy import."
    old, now = (record.get("mapping") or {} for record in records)
    label = "{name}, version {version}".format
    names = [label(name=m.get("name"), version=m.get("version")) for m in (old, now)]
    if old.get("digest") and old.get("digest") == now.get("digest"):
        return f"Same column matching: {names[1]}."
    return f"The column matching changed: {names[0]}, now {names[1]}."


def compare_review_packs(prior: str | Path, new: str | Path) -> PackChanges:
    """What a reviewer who read `prior` still has to look at in `new`. Both are verified."""
    old, now = _Pack(prior), _Pack(new)
    fresh, changed, repeated, resolved = _points(old.points, now.points)
    inputs, same = _inputs(old, now)
    results, single = _results(old, now)
    return PackChanges(
        old.title,
        old.digest,
        now.title,
        now.digest,
        tuple(fresh),
        tuple(changed),
        tuple(repeated),
        tuple(resolved),
        tuple(c["name"] for c in now.json("controls.json") if c["status"] != TIES),
        tuple(inputs),
        same,
        _matching(old, now),
        tuple(results),
        tuple(single),
    )


# Corrections ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Correction:
    """A request to correct a pack. Answered means replied to; it does not mean accepted."""

    id: str
    pack_digest: str
    decision: str | None
    text: str
    by: str  # as stated: a log on a shared folder does not prove who wrote in it
    at: str
    answer: str | None = None
    answered_by: str | None = None
    answered_at: str | None = None
    corrected_digest: str | None = None  # the pack that replaces the first, if any

    @property
    def waiting(self) -> bool:
        return self.answer is None


def read_corrections(log: str | Path) -> tuple[Correction, ...]:
    """Every request in a log, oldest first; none when the log does not exist yet."""
    path = Path(log)
    if not path.exists():
        return ()
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if record["schema"] != LOG_SCHEMA:
            raise ValueError("another schema")
        return tuple(Correction(**item) for item in record["corrections"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise InputError(f"{path.name} cannot be read as a review log.") from error


def _save(log: Path, corrections: Iterable[Correction]) -> None:
    log.parent.mkdir(parents=True, exist_ok=True)
    record = {"schema": LOG_SCHEMA, "corrections": [asdict(item) for item in corrections]}
    temporary = log.with_name(log.name + ".tmp")
    temporary.write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    replace_file(temporary, log)


def _stated(value: str, what: str) -> str:
    if not value.strip():
        raise InputError(f"Enter {what}.")
    return value.strip()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def request_correction(
    pack: str | Path, log: str | Path, *, by: str, text: str, decision: str | None = None
) -> Correction:
    """Record that a reviewer wants something in `pack` corrected or explained."""
    held = _Pack(pack)
    if decision is not None and decision not in {d["id"] for d in held.json("decisions.json")}:
        raise InputError(f"The pack has no decision {decision}.")
    existing = read_corrections(log)
    made = Correction(
        id=f"C{len(existing) + 1:02}",
        pack_digest=held.digest,
        decision=decision,
        text=_stated(text, "what should be corrected"),
        by=_stated(by, "the name of the person asking"),
        at=_now(),
    )
    _save(Path(log), (*existing, made))
    return made


def answer_correction(
    log: str | Path, request: str, *, by: str, text: str, corrected: str | Path | None = None
) -> Correction:
    """Reply to a request, naming the corrected pack when there is one. The first reply stays:
    a further point is a new request."""
    existing = list(read_corrections(log))
    index = next((i for i, item in enumerate(existing) if item.id == request), None)
    if index is None:
        raise InputError(f"The log has no request {request}.")
    if not existing[index].waiting:
        raise InputError(f"Request {request} already has an answer. Make a new request.")
    digest = None if corrected is None else _Pack(corrected).digest
    if digest == existing[index].pack_digest:
        raise InputError("The corrected pack is the pack the request is about.")
    existing[index] = replace(
        existing[index],
        answer=_stated(text, "an answer"),
        answered_by=_stated(by, "the name of the person answering"),
        answered_at=_now(),
        corrected_digest=digest,
    )
    _save(Path(log), existing)
    return existing[index]


def largest_changes(changes: PackChanges, count: int = 5) -> list[ResultChange]:
    """The headline figures that moved most, relative to their earlier size."""
    moved = [row for row in changes.results if row.change]
    return sorted(moved, key=lambda r: -abs(r.relative if r.relative is not None else math.inf))[
        :count
    ]
