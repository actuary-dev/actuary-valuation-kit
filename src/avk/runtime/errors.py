"""Public error taxonomy and the typed finding; stdlib only. Library code raises instead of
exiting.

A `Finding` is one diagnostic as data: which rule, how serious, where, how many rows, what was
accepted and what to do. Validators return findings, and an `AvkError` raised for them carries
them in `findings`, so a front end never has to parse the message text. See
`docs/diagnostics.md` for the field contract.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePath, PureWindowsPath
from typing import Any, Literal

Severity = Literal["error", "warning", "info"]
# Affected places a finding keeps; `count` always gives the full number.
SAMPLE_LIMIT = 5
WITHHELD = "withheld"


@dataclass(frozen=True)
class Occurrence:
    """One affected place. Policy numbers and values are shown only on request."""

    row: int | None = None  # data row from 1: the header is not counted
    policy_id: str | None = None  # as written in the source
    observed: str | None = None  # as written in the source; "" for a blank cell


@dataclass(frozen=True)
class Finding:
    """One diagnostic. `Finding(severity, message)` alone is valid; rules add the rest.

    A `template` may hold `{count}`, `{total}`, `{row}` (the first affected data row),
    `{needed}` and `{ids}` (the sampled policy numbers). The message is then rendered from the
    template, so it stays right when findings of several batches are merged or their rows are
    shifted."""

    severity: Severity
    message: str = ""
    code: str = "unclassified"  # stable rule name, for example `value.not_whole`
    table: str | None = None  # logical input table, for example `policies_term`
    file: str | None = None  # where that table was read from
    column: str | None = None
    accepted: str | None = None  # the accepted domain, in words
    action: str | None = None  # what to change
    count: int | None = None  # affected rows
    total: int | None = None  # rows examined
    sample: tuple[Occurrence, ...] = field(default=(), repr=False)
    product: str | None = None
    case: str | None = None
    # Rules of a later stage run only once every earlier stage has passed (`keep_first_stage`).
    stage: int = field(default=0, repr=False)
    template: str | None = field(default=None, repr=False, compare=False)
    # The least value that would satisfy every affected row: the largest over the batches.
    needed: int | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "sample", tuple(self.sample)[:SAMPLE_LIMIT])
        if self.template is not None:
            object.__setattr__(self, "message", self._render(reveal=True))

    def _render(self, *, reveal: bool) -> str:
        assert self.template is not None
        ids = [item.policy_id for item in self.sample if item.policy_id]
        more = ", ..." if (self.count or 0) > len(ids) else ""
        tokens = {
            "{count}": "" if self.count is None else str(self.count),
            "{total}": "" if self.total is None else str(self.total),
            "{row}": "" if self.row is None else str(self.row),
            "{needed}": "" if self.needed is None else str(self.needed),
            "{ids}": ", ".join(ids) + more if reveal else WITHHELD,
        }
        # One pass over the template: a policy number is never itself read as a token.
        return re.sub(r"\{(?:count|total|row|needed|ids)\}", lambda m: tokens[m[0]], self.template)

    @property
    def row(self) -> int | None:
        """The first affected data row."""
        return self.sample[0].row if self.sample else None

    @property
    def policy_id(self) -> str | None:
        return self.sample[0].policy_id if self.sample else None

    @property
    def observed(self) -> str | None:
        return self.sample[0].observed if self.sample else None

    def shifted(self, rows: int) -> "Finding":
        """The same finding for a batch that starts `rows` data rows into its source."""
        if not rows or not self.sample:
            return self
        moved = tuple(
            replace(item, row=None if item.row is None else item.row + rows) for item in self.sample
        )
        return replace(self, sample=moved)

    def to_dict(self, *, reveal: bool = False) -> dict[str, Any]:
        """JSON-ready fields. Unless `reveal`, policy numbers and observed values are withheld
        and the file is given by name only; rows, counts and domains always stay."""
        message = self.message
        if self.template is not None and not reveal:
            message = self._render(reveal=False)
        file = self.file
        if file is not None and not reveal:
            name = (
                PureWindowsPath(file).name if PureWindowsPath(file).drive else PurePath(file).name
            )
            if name != file:
                message = message.replace(file, name)
            file = name
        sample = [
            {
                "row": item.row,
                "policy_id": item.policy_id if reveal else None,
                "observed": item.observed if reveal else None,
            }
            for item in self.sample
        ]
        first = sample[0] if sample else {"row": None, "policy_id": None, "observed": None}
        return {
            "code": self.code,
            "severity": self.severity,
            "message": message,
            "product": self.product,
            "case": self.case,
            "table": self.table,
            "file": file,
            "column": self.column,
            **first,
            "accepted": self.accepted,
            "action": self.action,
            "count": self.count,
            "total": self.total,
            "sample": sample,
            "masked": not reveal,
        }


def _add(left: int | None, right: int | None) -> int | None:
    return right if left is None else left if right is None else left + right


def _most(left: int | None, right: int | None) -> int | None:
    return right if left is None else left if right is None else max(left, right)


def merge_findings(findings: Iterable[Finding]) -> list[Finding]:
    """One finding per rule and place: counts add up, the largest need counts and the
    sample keeps the first rows. Ordered
    by first affected row, then rule, and findings without a row last, so the result does not
    depend on how rows were batched."""
    merged: dict[tuple[Any, ...], Finding] = {}
    for item in findings:
        key = (
            item.severity,
            item.stage,
            item.code,
            item.product,
            item.case,
            item.table,
            item.file,
            item.column,
            item.template if item.template is not None else item.message,
        )
        seen = merged.get(key)
        if seen is None:
            merged[key] = item
            continue
        sample = sorted(
            (*seen.sample, *item.sample),
            key=lambda place: (
                place.row is not None,
                place.row or 0,
                place.policy_id is not None,
                place.policy_id or "",
                place.observed is not None,
                place.observed or "",
            ),
        )
        merged[key] = replace(
            seen,
            count=_add(seen.count, item.count),
            total=_add(seen.total, item.total),
            sample=tuple(sample),
            needed=_most(seen.needed, item.needed),
        )
    return [
        item
        for _, item in sorted(
            merged.items(),
            key=lambda entry: (
                entry[1].row is None,
                entry[1].row or 0,
                entry[1].code,
                entry[1].column or "",
                entry[1].stage,
                tuple((value is not None, str(value)) for value in entry[0]),
            ),
        )
    ]


def keep_first_stage(findings: Iterable[Finding]) -> list[Finding]:
    """The findings a whole-book check reports: when a stage has errors, no later stage runs."""
    items = list(findings)
    failed = min((item.stage for item in items if item.severity == "error"), default=None)
    return items if failed is None else [item for item in items if item.stage <= failed]


class AvkError(Exception):
    """Base class for errors reported to a Actuary Valuation Kit user. `findings` holds the
    typed diagnostics behind the message where the failing rule supplies them."""

    def __init__(self, *args: object, findings: Iterable[Finding] = ()) -> None:
        super().__init__(*args)
        self.findings: tuple[Finding, ...] = tuple(findings)


class ConfigError(AvkError):
    """A configuration is missing, unknown or invalid."""


class InputError(AvkError):
    """Input data is invalid; messages identify its table, row and column."""


class FormulaError(AvkError):
    """A formula is invalid; messages identify its component and source location."""


class KernelError(AvkError):
    """Kernel compilation or execution failed."""


class OutputError(AvkError):
    """Writing or publishing projection output failed."""


_GENERAL_CODES: tuple[tuple[type[BaseException], str], ...] = (
    (ConfigError, "config.invalid"),
    (InputError, "input.invalid"),
    (FormulaError, "formula.invalid"),
    (KernelError, "kernel.failed"),
    (OutputError, "output.failed"),
)


def findings_of(error: BaseException) -> tuple[Finding, ...]:
    """An error's findings, or one general finding holding its message."""
    if isinstance(error, AvkError) and error.findings:
        return error.findings
    code = next((code for kind, code in _GENERAL_CODES if isinstance(error, kind)), "error")
    return (Finding("error", str(error), code),)


def reader_failure(name: str, path: Path, error: BaseException, line: int | None = None) -> str:
    """Retain reader coordinates and type, never its data-bearing diagnostic text."""
    coordinate = ""
    for attr, label in (("lineno", "line"), ("line", "line"), ("row", "row")):
        value = getattr(error, attr, None)
        if isinstance(value, int):
            coordinate = f"; {label} {value}"
            break
    if not coordinate:
        mark = getattr(error, "problem_mark", None)
        value = getattr(mark, "line", None)
        if isinstance(value, int):
            coordinate = f"; line {value + 1}"
    if not coordinate:
        match = re.search(r"(?i)\b(?:at|on|in) (line|row)(?: number)?[: ]+(\d+)", str(error))
        if match:
            coordinate = f"; {match[1].lower()} {int(match[2])}"
        elif line is not None:
            coordinate = f"; line {line}"
    return f"{name}: cannot read {path}: {type(error).__name__}{coordinate}"
