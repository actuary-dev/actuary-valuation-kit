"""Check how a product behaves on a run file, and compare it with independent figures.

The checks need no knowledge of the product: they hold for every product the engine can
value. They project in memory and write nothing.
"""

import difflib
import json
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numba
import numpy as np
import numpy.typing as npt

from avk.analysis.contributions import Measure, product_measures
from avk.analysis.projection import ProductCase, every_case
from avk.conformance.figures import Figure, load_figures
from avk.model.data import ModelPoints
from avk.model.executor import OutputRequest
from avk.modeldiff.model import describe
from avk.outputs.names import column_name
from avk.runs.config import RunConfig
from avk.runs.scope import resolve_scope
from avk.runtime.errors import ConfigError, InputError

SCHEMA = "avk.conformance/1"
PURPOSE = "The product check"
PASSED, FAILED, NOT_CHECKED = "passed", "failed", "not checked"
DEFINED = "Every value that a formula or a total uses is defined"
BATCHES = "Batches and threads do not change a result"
ORDER = "The order of the policies does not change a policy"
FIGURES = "The independent figures agree"
SMALL_BATCH = 7
GRID_BYTES = 128 * 2**20  # every column of the policies projected together
NAMED = 5  # examples named in a finding

Array = npt.NDArray[np.float64]


@dataclass(frozen=True)
class Finding:
    """The outcome of one check of one product, for the base or one case."""

    product: str
    case: str
    check: str
    outcome: str
    detail: str


@dataclass(frozen=True)
class Conformance:
    """All findings, with the kernel each product was checked with.

    `scope` identifies the inputs, settings and engine, as `scope_digest` does in a run record.
    """

    scope: str
    kernels: dict[str, str]
    policies: dict[str, tuple[int, int]]  # checked policy by policy, and in the book
    findings: tuple[Finding, ...]

    @property
    def ok(self) -> bool:
        """No check failed. Whether figures were compared is `compared`."""
        return not any(item.outcome == FAILED for item in self.findings)

    @property
    def compared(self) -> bool:
        """Every product was compared with at least one independent figure."""
        found = {item.product for item in self.findings if item.check == FIGURES}
        left_out = {item.product for item in self.findings if item.outcome == NOT_CHECKED}
        return found == set(self.kernels) and not left_out

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "ok": self.ok,
            "compared_with_figures": self.compared,
            "scope": self.scope,
            "products": [
                {"product": code, "kernel": kernel, "policies": done, "policies_in_book": book}
                for code, kernel in self.kernels.items()
                for done, book in [self.policies[code]]
            ],
            "findings": [asdict(item) for item in self.findings],
        }

    def json(self) -> str:
        return json.dumps(self.as_dict(), indent=2, ensure_ascii=False) + "\n"

    def report(self) -> str:
        if not self.ok:
            lines = ["Failed. See the checks marked `failed`."]
        elif self.compared:
            lines = ["Passed, and compared with independent figures."]
        else:
            lines = ["Passed. Not every product was compared with independent figures."]
        for code, kernel in self.kernels.items():
            done, book = self.policies[code]
            lines += ["", f"{code}: {done} of {book} policies checked one by one, kernel {kernel}"]
            for item in self.findings:
                if item.product == code:
                    lines.append(f"  {item.outcome:<11}  {item.case}: {item.check}. {item.detail}")
        return "\n".join(lines) + "\n"


def check_product(
    config: str | Path | RunConfig,
    *,
    figures: str | Path | Sequence[Figure] | None = None,
    policies: int = 200,
    root: str | Path | None = None,
) -> Conformance:
    """Check every product of a single-path Valuation run file, for the base and each case.

    The first `policies` policies are looked at one by one; `figures` are compared over the
    whole book. The checks are bitwise, except the figures, which state their own tolerance.
    """
    if policies < 1:
        raise ConfigError(f"{PURPOSE} needs at least one policy")
    given = load_figures(figures) if isinstance(figures, str | Path) else tuple(figures or ())
    products = every_case(config, root=root, purpose=PURPOSE)
    scope = resolve_scope(config, root=root).digest
    base = {code: sides[0] for code, sides in products.items()}
    wanted = _assign(given, [side for sides in products.values() for side in sides])
    findings: list[Finding] = []
    for code, sides in products.items():
        for side in sides:
            sample = _first(side, policies)
            findings += _behaviour(sample)
            if wanted[code, side.case]:
                findings.append(_figures(side, wanted[code, side.case]))
        if not any(rows for (product, _), rows in wanted.items() if product == code):
            told = "No independent figures were given for this product."
            findings.append(Finding(code, sides[0].case, FIGURES, NOT_CHECKED, told))
    return Conformance(
        scope,
        {code: side.kernel.identity for code, side in base.items()},
        {code: (min(policies, side.policies), side.policies) for code, side in base.items()},
        tuple(findings),
    )


def _first(side: ProductCase, count: int) -> ProductCase:
    return _with_rows(side, slice(0, min(count, side.policies)))


def _with_rows(side: ProductCase, rows: slice) -> ProductCase:
    """The same prepared policies, fewer of them or in another order."""
    points = ModelPoints(side.points.frame[rows], side.points.fields)
    return replace(side, report=replace(side.report, points=points))


def _totals(side: ProductCase) -> dict[str, str]:
    """The kernel columns that a result file adds up, with the output that shows each."""
    schema = side.factory.valuation_output_schema(side.config.run_type, side.points.frame)
    outputs = {name: (column, basis) for name, column, basis in schema.entries}
    found: dict[str, str] = {}
    for item in product_measures(side, list(outputs)):
        for label in item.labels:
            found.setdefault(label, item.name)
    return found


def _behaviour(side: ProductCase) -> Iterator[Finding]:
    """The checks of one side that need no figures: undefined values, batches, order."""
    names = _totals(side)
    totals = tuple(names)
    used = _used(side, totals)
    request = OutputRequest(aggregate=totals, diagnostics=True)
    columns = side.kernel.columns
    undefined = dict.fromkeys(columns, 0)
    example: dict[str, tuple[int, str]] = {}
    changed: dict[str, dict[str, None]] = {BATCHES: {}, ORDER: {}}
    # Added up as a run does, because the order of the additions decides what overflows.
    sums = np.zeros((1, len(totals), side.months))
    for start, stop in side.ranges():
        side.project(start, stop, OutputRequest(aggregate=totals), aggregate=sums)
    size = max(1, GRID_BYTES // (len(columns) * side.months * 8))
    for start in range(0, side.policies, size):
        part = _with_rows(side, slice(start, start + size))
        numbers = part.numbers(0, part.policies)
        found = part.project(0, part.policies, request)
        assert found.grids is not None
        values = found.grids[0]
        for label, grid in zip(found.grid_columns, values, strict=True):
            wrong = ~np.isfinite(grid)
            rows = np.flatnonzero(wrong.any(axis=1))
            if len(rows) == 0:
                continue
            undefined[label] += len(rows)
            step = int(np.argmax(wrong.any(axis=0)))
            if label not in example or step < example[label][0]:
                example[label] = (step, str(numbers[int(np.argmax(wrong[:, step]))]))
        for name, grids, aggregate in _again(part, request):
            for label, one, other in zip(found.grid_columns, values, grids, strict=True):
                if not _same(one, other):
                    changed[name][names.get(label, label)] = None
            if aggregate is not None:
                for k, label in enumerate(totals):
                    if not _same(found.aggregate[0][k], aggregate[k]):
                        changed[name][names[label]] = None
    bad = sorted((label for label in used if undefined[label]), key=lambda x: example[x][0])
    told = "; ".join(
        f"{names.get(label, label)}: {undefined[label]} policies, first at step "
        f"{example[label][0]}, policy {example[label][1]}"
        for label in bad[:NAMED]
    )
    # Defined values can still add up to more than a number holds.
    over = [
        f"{names[label]} at step {int(np.argmax(~np.isfinite(row)))}"
        for label, row in zip(totals, sums[0], strict=True)
        if not undefined[label] and not np.isfinite(row).all()
    ]
    problems = []
    if bad:
        problems.append(
            f"{len(bad)} of {len(used)} columns have an undefined value. The earliest: {told}."
        )
    if over:
        problems.append(f"{len(over)} totals are not a number: {', '.join(over[:NAMED])}.")
    yield Finding(
        side.code,
        side.case,
        DEFINED,
        FAILED if problems else PASSED,
        " ".join(problems) or f"{len(used)} columns, {side.months} months.",
    )
    for name, passed in (
        (BATCHES, f"The same bits with batches of {SMALL_BATCH} policies and one thread."),
        (ORDER, "The same bits with the policies in reverse."),
    ):
        differ = list(changed[name])
        yield Finding(
            side.code,
            side.case,
            name,
            FAILED if differ else PASSED,
            f"{len(differ)} columns differ: {', '.join(differ[:NAMED])}." if differ else passed,
        )


def _again(side: ProductCase, request: OutputRequest) -> Iterator[tuple[str, Array, Array | None]]:
    """The same policies projected in two other ways: policy values, and totals if comparable."""
    threads = int(numba.get_num_threads())  # type: ignore[no-untyped-call]
    try:
        numba.set_num_threads(1)  # type: ignore[no-untyped-call]
        small = side.project(0, side.policies, replace(request, batch_size=SMALL_BATCH))
    finally:
        numba.set_num_threads(threads)  # type: ignore[no-untyped-call]
    assert small.grids is not None
    yield BATCHES, small.grids[0], small.aggregate[0]
    del small
    turned = _with_rows(side, slice(None, None, -1))
    grids = turned.project(0, side.policies, replace(request, aggregate=())).grids
    assert grids is not None
    yield ORDER, grids[0][:, ::-1], None  # a sum in another order may differ in its last bits


def _used(side: ProductCase, totals: Sequence[str]) -> list[str]:
    """The kernel columns that a total adds up or another formula reads.

    A ratio per policy may be undefined once no lives are left, as long as nothing uses it. An
    undefined value that is used is a fault even where no total shows it: a comparison with
    it is false, so a formula can turn an undefined rate into no lapse at all.
    """
    formulas = describe(side.factory).formulas
    read = {key for formula in formulas.values() for key in formula.columns}
    names = {name for name, _ in read}

    def is_read(label: str) -> bool:
        name, _, basis = label.partition("@")
        return (name, basis) in read if basis else name in names

    return [label for label in side.kernel.columns if label in totals or is_read(label)]


def _same(one: Array, other: Array) -> bool:
    """The same bits; two undefined values are the same."""
    both = np.isnan(one) & np.isnan(other)
    return bool(np.all(both | (one.view(np.int64) == other.view(np.int64))))


def _assign(
    given: Sequence[Figure], sides: Sequence[ProductCase]
) -> dict[tuple[str, str], list[Figure]]:
    """Each figure with the product and case it belongs to; refuse one that has no place."""
    found: dict[tuple[str, str], list[Figure]] = {(side.code, side.case): [] for side in sides}
    codes = list(dict.fromkeys(side.code for side in sides))
    bases = {side.code: side for side in reversed(sides)}
    for item in given:
        if item.product is None and len(codes) > 1:
            raise InputError(f"Figures, {item.place}: name the Product, one of {codes}")
        code = item.product or codes[0]
        if code not in bases:
            raise InputError(f"Figures, {item.place}: the run file has no product {code}")
        case = item.case or bases[code].case
        if (code, case) not in found:
            raise InputError(f"Figures, {item.place}: the run file has no case {case!r}")
        side = bases[code]
        schema = side.factory.valuation_output_schema(side.config.run_type, side.points.frame)
        names = [name for name, _, _ in schema.entries]
        item = replace(item, column=column_name(item.column))
        if item.column not in names:
            close = difflib.get_close_matches(item.column, names, n=3)
            hint = f"; did you mean {close}?" if close else "; see `avk outputs dictionary`"
            raise InputError(f"Figures, {item.place}: {code} has no such output{hint}")
        if item.step >= side.months:
            raise InputError(
                f"Figures, {item.place}: the last step of this run is {side.months - 1}"
            )
        found[code, case].append(item)
    return found


def _figures(side: ProductCase, wanted: Sequence[Figure]) -> Finding:
    """Compare the figures of one side over the whole book.

    A policy's figure is the output's own column, as the run writes it by policy. A book ratio
    is a quotient of totals and says nothing about that column."""
    schema = side.factory.valuation_output_schema(side.config.run_type, side.points.frame)
    own = {name: side.label(column, basis) for name, column, basis in schema.entries}
    measures = {
        item.name: item for item in product_measures(side, [figure.column for figure in wanted])
    }
    labels = tuple(dict.fromkeys(label for item in measures.values() for label in item.labels))
    places = tuple(
        dict.fromkeys(
            (own[figure.column], figure.step) for figure in wanted if figure.policy is not None
        )
    )
    request = OutputRequest(aggregate=labels, slices=places)
    totals = np.zeros((1, len(labels), side.months))
    policies: dict[str, dict[tuple[str, int], float]] = {}
    names = {figure.policy for figure in wanted if figure.policy is not None}
    for start, stop in side.ranges():
        values = side.project(start, stop, request, aggregate=totals).slices[0]
        if names:
            for row, number in enumerate(side.numbers(start, stop)):
                if number in names:
                    policies[number] = {
                        place: float(values[k, row]) for k, place in enumerate(places)
                    }
    absent = sorted(names - set(policies))
    if absent:
        raise InputError(f"Figures: the book has no policy {absent[0]}")
    wrong = []
    for figure in wanted:
        measure = measures[figure.column]
        if figure.policy is None:
            parts = [float(totals[0, labels.index(label), figure.step]) for label in measure.labels]
            actual = _value(measure, parts)
        else:
            actual = policies[figure.policy][own[figure.column], figure.step]
        if not abs(actual - figure.value) <= figure.tolerance:  # an undefined value is wrong
            told = "undefined" if np.isnan(actual) else f"{actual:.10g}"
            wrong.append(
                f"{figure.place} is {told}, expected {figure.value:.10g} "
                f"within {figure.tolerance:.3g}"
            )
    return Finding(
        side.code,
        side.case,
        FIGURES,
        FAILED if wrong else PASSED,
        f"{len(wrong)} of {len(wanted)} figures differ: {'; '.join(wrong[:NAMED])}."
        if wrong
        else f"{len(wanted)} figures, each within its stated tolerance.",
    )


def _value(measure: Measure, parts: Sequence[float]) -> float:
    """An output from its totals; the sign of a ratio belongs to its numerator."""
    if len(parts) == 2:
        parts = (measure.sign * parts[0], parts[1])
    return measure.headline(parts)
