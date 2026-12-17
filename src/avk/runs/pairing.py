"""What two completed runs share, and the differences a reviewer must accept first.

A comparison of run B with run A reads as one movement only when the runs agree on what
they measure. Matching file names, products or scenario IDs cannot establish that. This
module reads two run records (`run_record.json`) and reports, aspect by aspect, whether the
runs agree: run type, valuation date, horizon, engine version, compiled formulas, input
contents, economic paths and currency. It decides nothing: a difference marked `review`
must be accepted by the reviewer before the movement is attributed, and `info` marks a
difference that is expected between periods.

Only file names, digests, counts and identifiers already in both records are reported;
never a full path or policy data.
"""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import PureWindowsPath
from typing import Any

SAME = "same"
DIFFERS = "differs"
UNKNOWN = "unknown"

REVIEW = "review"
INFO = "info"


@dataclass(frozen=True)
class PairCheck:
    """One aspect of a run pair: whether A and B agree on it, and what that means."""

    aspect: str
    status: str  # same, differs or unknown
    effect: str  # "" when the runs agree; else review or info
    a: str | None
    b: str | None
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _text(value: object) -> str | None:
    return None if value is None or value == "" else str(value)


def _setting(record: Mapping[str, Any], key: str) -> str | None:
    settings = record.get("settings")
    return _text(settings.get(key)) if isinstance(settings, Mapping) else None


def _scalar(aspect: str, a: str | None, b: str | None, effect: str, meaning: str) -> PairCheck:
    if a is None or b is None:
        return PairCheck(aspect, UNKNOWN, REVIEW, a, b, "Not recorded for both runs.")
    if a == b:
        return PairCheck(aspect, SAME, "", a, b, "")
    return PairCheck(aspect, DIFFERS, effect, a, b, meaning)


def _name(path: str) -> str:
    # Run records written on Windows hold backslash paths; read either separator.
    return PureWindowsPath(path).name


def _digests(record: Mapping[str, Any]) -> dict[str, set[str]]:
    """File name to the digests of the inputs with that name."""
    found: dict[str, set[str]] = {}
    inputs = record.get("inputs")
    if not isinstance(inputs, Mapping):
        return found
    for key, entry in inputs.items():
        if not isinstance(entry, Mapping) or not isinstance(entry.get("sha256"), str):
            continue
        found.setdefault(_name(str(entry.get("path") or key)), set()).add(entry["sha256"])
    return found


def _inputs(a: Mapping[str, Any], b: Mapping[str, Any]) -> PairCheck:
    left, right = _digests(a), _digests(b)
    if not left or not right:
        return PairCheck("Input contents", UNKNOWN, REVIEW, None, None, "Not recorded.")
    changed = sorted(n for n in left.keys() & right.keys() if left[n] != right[n])
    only_a = sorted(left.keys() - right.keys())
    only_b = sorted(right.keys() - left.keys())
    same = len(left.keys() & right.keys()) - len(changed)
    if not (changed or only_a or only_b):
        return PairCheck("Input contents", SAME, "", f"{same} files", f"{same} files", "")
    parts = []
    if changed:
        parts.append("changed: " + ", ".join(changed))
    if only_a:
        parts.append("only in A: " + ", ".join(only_a))
    if only_b:
        parts.append("only in B: " + ", ".join(only_b))
    return PairCheck(
        "Input contents",
        DIFFERS,
        REVIEW,
        f"{len(left)} files",
        f"{len(right)} files",
        f"{same} identical; " + "; ".join(parts) + ". The movement includes these input changes.",
    )


def _paths(record: Mapping[str, Any], product: str) -> Mapping[str, Any] | None:
    sets = record.get("scenario_sets")
    found = sets.get(product) if isinstance(sets, Mapping) else None
    return found if isinstance(found, Mapping) else None


def _economic(a: Mapping[str, Any], b: Mapping[str, Any], product: str) -> PairCheck:
    aspect = f"Economic paths · {product}"
    left, right = _paths(a, product), _paths(b, product)
    if left is None and right is None:
        return PairCheck(aspect, SAME, "", "one path", "one path", "")
    if left is None or right is None:
        return PairCheck(
            aspect,
            DIFFERS,
            REVIEW,
            "recorded set" if left is not None else "not recorded",
            "recorded set" if right is not None else "not recorded",
            "Only one run records its scenario set. A matching path ID does not show that "
            "the paths are the same.",
        )
    ids_a, ids_b = list(left.get("ids") or []), list(right.get("ids") or [])
    describe = (
        f"{left.get('measure')}, {len(ids_a)} paths",
        f"{right.get('measure')}, {len(ids_b)} paths",
    )
    problems = []
    if left.get("measure") != right.get("measure"):
        problems.append("different probability measures")
    if set(ids_a) != set(ids_b):
        problems.append(
            f"path IDs differ ({len(set(ids_a) - set(ids_b))} only in A, "
            f"{len(set(ids_b) - set(ids_a))} only in B)"
        )
    elif dict(zip(ids_a, left.get("weights") or [], strict=False)) != dict(
        zip(ids_b, right.get("weights") or [], strict=False)
    ):
        problems.append("the same path IDs carry different probabilities")
    if not problems:
        return PairCheck(aspect, SAME, "", *describe, "")
    joined = "; ".join(problems)
    detail = (
        joined[0].upper()
        + joined[1:]
        + (". Path values and weighted means are not comparable as one movement.")
    )
    return PairCheck(aspect, DIFFERS, REVIEW, *describe, detail)


def _kernels(record: Mapping[str, Any]) -> Mapping[str, Any]:
    found = record.get("kernel_identities")
    return found if isinstance(found, Mapping) else {}


def pair_checks(
    a: Mapping[str, Any], b: Mapping[str, Any], products: Sequence[str] = ()
) -> list[PairCheck]:
    """The aspects on which completed runs A and B agree or differ, for `products` (by
    default every product either run records a kernel for)."""
    kernels_a, kernels_b = (_kernels(record) for record in (a, b))
    codes = list(products) or sorted(set(kernels_a) | set(kernels_b))
    checks = [
        _scalar(
            "Run type",
            _setting(a, "Run_Type"),
            _setting(b, "Run_Type"),
            REVIEW,
            "Different run types write different measures under the same names.",
        ),
        _scalar(
            "Valuation date",
            _setting(a, "Valuation_Date"),
            _setting(b, "Valuation_Date"),
            INFO,
            "A period-on-period comparison: ageing, entrants and exits are part of it.",
        ),
        _scalar(
            "Projection horizon",
            _setting(a, "Projection_Term"),
            _setting(b, "Projection_Term"),
            REVIEW,
            "Present values cover different horizons.",
        ),
        _scalar(
            "AVK version",
            _text(a.get("engine_version")),
            _text(b.get("engine_version")),
            REVIEW,
            "The engine changed between the runs. Check the change log for model changes.",
        ),
    ]
    for code in codes:
        identity_a, identity_b = _text(kernels_a.get(code)), _text(kernels_b.get(code))
        check = _scalar(
            f"Compiled formulas · {code}",
            identity_a[:12] if identity_a else None,
            identity_b[:12] if identity_b else None,
            REVIEW,
            "The compiled product differs: formulas, composition or device changed. The "
            "movement includes a model change.",
        )
        checks.append(check)
    checks.append(_inputs(a, b))
    checks.extend(_economic(a, b, code) for code in codes)
    checks.append(
        PairCheck(
            "Currency",
            UNKNOWN,
            REVIEW,
            None,
            None,
            "Run records do not hold the currency. Confirm that both books are valued in "
            "the same currency.",
        )
    )
    return checks
