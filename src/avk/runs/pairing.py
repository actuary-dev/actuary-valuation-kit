"""What two completed runs share, and the differences a reviewer must accept first.

A comparison of run B with run A reads as one movement only when the runs agree on what
they measure. Matching file names, products or scenario IDs cannot establish that. This
module reads two run records (`run_record.json`) and reports, aspect by aspect, whether the
runs agree: run type, valuation date, horizon, engine version, compiled formulas, input
contents, economic paths and currency. It decides nothing: a difference marked `review`
must be accepted by the reviewer before the movement is attributed, and `info` marks a
difference that is expected between periods. A currency mismatch blocks subtraction.

Only file names, digests, counts and identifiers already in both records are reported;
never a full path or policy data.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import PureWindowsPath
from typing import Any

from avk.outputs.labels import MONEY
from avk.products.registry import ProductRegistry
from avk.runtime.errors import ConfigError

SAME = "same"
DIFFERS = "differs"
UNKNOWN = "unknown"

REVIEW = "review"
INFO = "info"
BLOCK = "block"


@dataclass(frozen=True)
class PairCheck:
    """One aspect of a run pair: whether A and B agree on it, and what that means."""

    aspect: str
    status: str  # same, differs or unknown
    effect: str  # "" when the runs agree; else review, info or block
    a: str | None
    b: str | None
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _text(value: object) -> str | None:
    return None if value is None or value == "" else str(value)


def _setting(record: Mapping[str, Any], key: str) -> str | None:
    settings = record.get("settings") or _scope(record).get("settings")
    if isinstance(settings, Mapping) and key in settings:
        return _text(settings[key])
    return _text(_scope(record).get(key.lower()))


def _scalar(aspect: str, a: str | None, b: str | None, effect: str, meaning: str) -> PairCheck:
    if a is None or b is None:
        return PairCheck(aspect, UNKNOWN, REVIEW, a, b, "Not recorded for both runs.")
    if a == b:
        return PairCheck(aspect, SAME, "", a, b, "")
    return PairCheck(aspect, DIFFERS, effect, a, b, meaning)


def _name(path: str) -> str:
    # Run records written on Windows hold backslash paths; read either separator.
    return PureWindowsPath(path).name


def _digests(record: Mapping[str, Any], run_file: object) -> dict[str, set[str]]:
    """File name to the digests of the inputs with that name, leaving out the run file."""
    found: dict[str, set[str]] = {}
    inputs = record.get("inputs")
    if not isinstance(inputs, Mapping):
        return found
    for key, entry in inputs.items():
        if not isinstance(entry, Mapping) or not isinstance(entry.get("sha256"), str):
            continue
        if run_file is not None and key == run_file:
            continue
        found.setdefault(_name(str(entry.get("path") or key)), set()).add(entry["sha256"])
    return found


def _inputs(a: Mapping[str, Any], b: Mapping[str, Any]) -> PairCheck:
    # "Cases and settings" compares what the run files say. Their bytes also hold the output
    # folder and the pinned digest, so they would differ between a run and its rerun.
    files = [record.get("run_file") for record in (a, b)]
    left, right = (
        _digests(record, file if all(files) else None)
        for record, file in zip((a, b), files, strict=True)
    )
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


def _scope(record: Mapping[str, Any]) -> Mapping[str, Any]:
    scope = record.get("scope")
    return scope if isinstance(scope, Mapping) else {}


def _identity(record: Mapping[str, Any]) -> str | None:
    return _text(record.get("scope_digest") or _scope(record).get("digest"))


def pair_digest(a: Mapping[str, Any], b: Mapping[str, Any]) -> str | None:
    """Identify the ordered pair of recorded scopes, when both are known."""
    left, right = _identity(a), _identity(b)
    if not left or not right:
        return None
    text = json.dumps([left, right], separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _run_scope(a: Mapping[str, Any], b: Mapping[str, Any]) -> PairCheck:
    left, right = _identity(a), _identity(b)
    if not left or not right:
        return PairCheck("Run scope", UNKNOWN, INFO, left, right, "Scope missing from a record.")
    if left == right:
        return PairCheck(
            "Run scope", SAME, "", left, right, "The two runs value exactly the same specification."
        )
    return PairCheck("Run scope", DIFFERS, INFO, left, right, "The specifications differ.")


def _case_inputs(record: Mapping[str, Any]) -> Mapping[str, Any]:
    found = _scope(record).get("case_inputs")
    return found if isinstance(found, Mapping) else {}


def currency_of(record: Mapping[str, Any], product: str, case: str = "Base") -> str | None:
    """The recorded currency of a product's amounts in a case; a case without its own has the
    currency of the base run."""
    scope = _scope(record)
    own = (_case_inputs(record).get(case) or {}).get("currencies") or {}
    if product in own:
        return _text(own[product])
    overall = record.get("currency", scope.get("currency"))
    return _text((scope.get("currencies") or {}).get(product) or overall)


def pair_currency(a: str | None, b: str | None, names: tuple[str, str]) -> str | None:
    """The currency of two amounts shown side by side, or each with the name of its side."""
    return a if a == b else f"{a or MONEY} ({names[0]}), {b or MONEY} ({names[1]})"


def _amounts(record: Mapping[str, Any], products: Sequence[str]) -> dict[str, str | None]:
    """The currency of each product's amounts, in the base run and in each case."""
    cases = [name for name in _scope(record).get("cases", ()) if name != "Base"]
    found = {}
    for code in products or [""]:
        found[code] = currency_of(record, code)
        for name in dict.fromkeys((*cases, *_case_inputs(record))):
            label = f"{code} in case {name}" if code else f"case {name}"
            found[label] = currency_of(record, code, name)
    return found


def _label(amounts: Mapping[str, str | None]) -> str | None:
    values = set(amounts.values())
    if len(values) == 1:
        return values.pop()
    return ", ".join(f"{value or 'not recorded'} ({part})" for part, value in amounts.items())


def recorded_currency(record: Mapping[str, Any], products: Sequence[str]) -> str | None:
    """The currency of the run's amounts, or each one with its product and case."""
    return _label(_amounts(record, products))


def _currency(a: Mapping[str, Any], b: Mapping[str, Any], products: Sequence[str]) -> PairCheck:
    left, right = (_amounts(record, products) for record in (a, b))
    labels = (_label(left), _label(right))
    common = [part for part in left if part in right]
    differs = [p for p in common if left[p] and right[p] and left[p] != right[p]]
    if differs:
        parts = ": " + ", ".join(differs) if any(differs) else ""
        return PairCheck(
            "Currency",
            DIFFERS,
            BLOCK,
            *labels,
            f"Amounts in different currencies cannot be subtracted{parts}.",
        )
    if not all(left[part] and right[part] for part in common):
        return PairCheck(
            "Currency",
            UNKNOWN,
            REVIEW,
            *labels,
            "Set Currency when the policy data has none, or rerun an older run to record it.",
        )
    return PairCheck("Currency", SAME, "", *labels, "")


def _population(record: Mapping[str, Any], product: str, table: str) -> tuple[int, str] | None:
    scope = _scope(record)
    count = scope.get("policies", {}).get(product)
    digest = scope.get("inputs", {}).get(table, {}).get("sha256")
    if isinstance(count, int) and isinstance(digest, str):
        return count, digest
    return None


def _case_populations(
    record: Mapping[str, Any], product: str, table: str
) -> dict[str, tuple[int | None, str]]:
    """The cases that value their own policies for `product`: the count and table digest."""
    return {
        name: (case.get("policies", {}).get(product), case["inputs"][table]["sha256"])
        for name, case in _case_inputs(record).items()
        if table in case.get("inputs", {})
    }


def _policies(a: Mapping[str, Any], b: Mapping[str, Any], product: str, table: str) -> PairCheck:
    aspect = f"Policies · {product}"
    left, right = (_population(r, product, table) for r in (a, b))

    def label(value: tuple[int, str] | None) -> str | None:
        return f"{value[0]} policies, {value[1][:12]}" if value else None

    labels = (label(left), label(right))
    if left is None or right is None:
        return PairCheck(aspect, UNKNOWN, REVIEW, *labels, "Policy count or digest missing.")
    own = [_case_populations(r, product, table) for r in (a, b)]
    cases = sorted(n for n in own[0].keys() | own[1].keys() if own[0].get(n) != own[1].get(n))
    if left == right and not cases:
        return PairCheck(aspect, SAME, "", *labels, "")
    if left == right:
        detail = f"The policies valued differ in {', '.join(cases)}."
        return PairCheck(aspect, DIFFERS, REVIEW, *labels, detail)
    dates = [_setting(r, "Valuation_Date") for r in (a, b)]
    if all(dates) and dates[0] != dates[1]:
        return PairCheck(aspect, DIFFERS, INFO, *labels, "Expect entrants and exits across dates.")
    return PairCheck(aspect, DIFFERS, REVIEW, *labels, "The policy count or table changed.")


def _settings(settings: Any) -> dict[str, Any] | None:
    if not isinstance(settings, Mapping):
        return None
    skip = {
        "Run_Type",
        "Valuation_Date",
        "Projection_Term",
        "Currency",
        "Batch_Size",
        "Output_path",
        "root_folder",
        "Scope_Digest",
    }
    values = {k: v for k, v in settings.items() if k not in skip and v is not None}
    if isinstance(values.get("Inputs"), Mapping):
        scenarios = values.pop("Inputs").get("Scenarios")
        if scenarios:
            values["Inputs"] = scenarios
    technical = values.get("Technical_Provisions")
    if isinstance(technical, Mapping):
        values["Technical_Provisions"] = {k: v for k, v in technical.items() if k != "Currency"}
    return values


def _cases(a: Mapping[str, Any], b: Mapping[str, Any]) -> PairCheck:
    aspect = "Cases and settings"
    # A scope holds digests where older settings hold file names. Use the same
    # representation on both sides when a record predates scopes.
    first, second = _scope(a).get("settings"), _scope(b).get("settings")
    if first is None or second is None:
        first, second = a.get("settings", first), b.get("settings", second)
    left, right = _settings(first), _settings(second)
    if left is None or right is None:
        return PairCheck(aspect, UNKNOWN, REVIEW, None, None, "Settings missing from a record.")
    keys = sorted(k for k in left.keys() | right.keys() if left.get(k) != right.get(k))
    if not keys:
        return PairCheck(aspect, SAME, "", None, None, "")
    return PairCheck(
        aspect, DIFFERS, REVIEW, None, None, "Changed settings: " + ", ".join(keys) + "."
    )


def pair_checks(
    a: Mapping[str, Any], b: Mapping[str, Any], products: Sequence[str] = ()
) -> list[PairCheck]:
    """The aspects on which completed runs A and B agree or differ, for `products` (by
    default every product either run records a kernel for)."""
    kernels_a, kernels_b = (_kernels(record) for record in (a, b))
    codes = list(products) or sorted(
        set(kernels_a)
        | set(kernels_b)
        | set(_scope(a).get("policies", {}))
        | set(_scope(b).get("policies", {}))
    )
    checks = [
        _run_scope(a, b),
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
    checks.append(_currency(a, b, codes))
    registry = ProductRegistry.default()
    for code in codes:
        try:
            table = registry.for_code(code).policy_table
        except ConfigError:
            table = ""
        checks.append(_policies(a, b, code, table))
    checks.append(_cases(a, b))
    return checks
