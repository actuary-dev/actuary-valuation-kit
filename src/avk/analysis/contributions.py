"""What each policy adds to a headline figure, with proof that the policies make it up.

A headline is one aggregate output at one projection step, for example `MCEV_bel_BE` at
step 1. `policy_contributions` projects the run file again and writes every policy's value at
that step: for the base, and for a named case beside it with the change.

Files, per product:

- `<CODE>_<case or Base>_contributions.parquet`: one row per policy in book order with
  `Policy_Number` (text), `Projection_Step` and, per measure `M`, the column `M`, or `M__base`,
  `M__case` and `M__change` when a case is named. A book ratio such as a reserve per life does
  not add up over policies, so it is written as its two additive parts, `M__numerator` (with the
  ratio's sign) and `M__denominator`, before any `__base` and `__case`.
- `contributions_reconciliation.csv`: per product, scenario and measure, the headline, the
  figure recomputed from the written policy rows, and whether the two are equal bit for bit.

The projection adds policies in book order within fixed blocks of 1,024, then adds the blocks.
`From_Policies` reads the finished file and repeats that order, so it must equal `Headline`
exactly. `Independent_Sum` is the correctly rounded total of the same rows; `Residual` is the
headline less it, which is rounding only. Policies are streamed: memory depends on the batch
size, not on the book.

A contribution says how much of a figure sits in a policy. It does not say why it moved.
"""

import csv
import difflib
import math
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.analysis.output_paths import protect_inputs, run_input_paths
from avk.analysis.projection import ProductCase, output_folder, product_cases
from avk.model.emit.common import BLOCK
from avk.model.executor import OutputRequest
from avk.outputs.names import file_name
from avk.outputs.typed import SCHEMA_VERSION, ParquetStream
from avk.runs.config import RunConfig
from avk.runs.scope import book_currency
from avk.runs.valuation import BASE
from avk.runtime.errors import ConfigError, InputError, OutputError

POLICY = "Policy_Number"
STEP = "Projection_Step"
SUM, RATIO = "sum", "ratio"
READ_ROWS = 64 * BLOCK  # rows of a written file read at once
PURPOSE = "Policy contributions"
ZERO_DENOMINATOR = "The book denominator is zero."

Array = npt.NDArray[np.float64]


class OrderedSum:
    """Adds policy values as the projection does: in order within each block of 1,024
    policies, skipping NaN, then the blocks in order."""

    def __init__(self) -> None:
        self.total = 0.0
        self._block = 0.0
        self._count = 0

    def add(self, values: Array) -> None:
        values = np.where(np.isnan(values), 0.0, values)
        start = 0
        while start < len(values):
            part = values[start : start + BLOCK - self._count]
            # `accumulate` adds strictly from left to right; `sum` would add in pairs.
            self._block = float(np.add.accumulate(np.concatenate(([self._block], part)))[-1])
            self._count += len(part)
            start += len(part)
            if self._count == BLOCK:
                self._close()

    def _close(self) -> None:
        self.total += self._block
        self._block, self._count = 0.0, 0

    def value(self) -> float:
        if self._count:
            self._close()
        return self.total


@dataclass(frozen=True)
class ColumnTotal:
    """One written column added up: in the projection's order, correctly rounded, and the
    policies whose value is undefined (NaN), which both totals skip."""

    ordered: float
    exact: float
    undefined: int


def column_total(path: Path, column: str) -> ColumnTotal:
    """Add up one column of a contributions file, reading it in order a few rows at a time."""
    import pyarrow as pa  # type: ignore[import-untyped]
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    ordered = OrderedSum()
    undefined = 0

    def values() -> Iterator[float]:
        nonlocal undefined
        with pq.ParquetFile(path) as file:
            for batch in file.iter_batches(batch_size=READ_ROWS, columns=[column]):
                array = batch.column(0).to_numpy(zero_copy_only=False).astype(np.float64)
                ordered.add(array)
                missing = np.isnan(array)
                undefined += int(missing.sum())
                yield from array[~missing].tolist()

    try:
        exact = math.fsum(values())
    except (OSError, pa.ArrowException, KeyError) as exc:
        raise InputError(f"Cannot read {column} from {path}: {exc}") from exc
    return ColumnTotal(ordered.value(), exact, undefined)


@dataclass(frozen=True)
class Measure:
    """One headline: a plain sum, or a book ratio `sign x numerator / denominator`."""

    name: str
    labels: tuple[str, ...]  # kernel columns: the value, or the numerator and denominator
    sign: float = 1.0

    @property
    def kind(self) -> str:
        return RATIO if len(self.labels) == 2 else SUM

    @property
    def parts(self) -> tuple[str, ...]:
        """The additive column names written for this measure, before any scenario suffix."""
        if self.kind == SUM:
            return (self.name,)
        return (f"{self.name}__numerator", f"{self.name}__denominator")

    def headline(self, totals: Sequence[float]) -> float:
        """The figure from its additive totals; `sign` is already in a ratio's numerator."""
        return totals[0] if self.kind == SUM else _divide(totals[0], totals[1])


def _divide(numerator: float, denominator: float) -> float:
    with np.errstate(divide="ignore", invalid="ignore"):
        return float(np.float64(numerator) / np.float64(denominator))


def product_measures(side: ProductCase, wanted: Sequence[str] | None) -> tuple[Measure, ...]:
    """The measures asked for (default: the product's case impact measures it writes)."""
    factory = side.factory
    schema = factory.valuation_output_schema(side.config.run_type, side.points.frame)
    entries = {output: (column, basis) for output, column, basis in schema.entries}
    ratios = factory.aggregate_ratios(schema)
    if wanted is None:
        folded = {name.casefold(): name for name in entries}
        wanted = [
            folded[name.casefold()]
            for name in factory.case_impact_metrics
            if name.casefold() in folded
        ]
    unknown = [name for name in wanted if name not in entries]
    if unknown:
        close = difflib.get_close_matches(unknown[0], entries, n=3)
        hint = f"; did you mean {close}?" if close else "; see `avk outputs dictionary`"
        raise ConfigError(f"{PURPOSE}: {side.code} has no aggregate output {unknown[0]}{hint}")
    found = []
    for name in dict.fromkeys(wanted):
        if name in ratios:
            numerator, denominator, basis, sign = ratios[name]
            labels = (side.label(numerator, basis), side.label(denominator, basis))
            found.append(Measure(name, labels, sign))
        else:
            found.append(Measure(name, (side.label(*entries[name]),)))
    return tuple(found)


def _side_names(part: str, sides: int) -> tuple[str, ...]:
    return (part,) if sides == 1 else (f"{part}__base", f"{part}__case")


def write_contributions(
    sides: tuple[ProductCase, ...], measures: tuple[Measure, ...], step: int, path: Path
) -> list[Array]:
    """Stream every policy's values to `path`; return each side's totals by kernel column."""
    labels = tuple(dict.fromkeys(label for item in measures for label in item.labels))
    request = OutputRequest(aggregate=labels, slices=tuple((label, step) for label in labels))
    totals = [np.zeros((1, len(labels), side.months)) for side in sides]
    base = sides[0]
    held = [book_currency(side.report) for side in sides]
    if len({currency for currency in held if currency}) > 1:
        raise ConfigError(
            f"{PURPOSE}: the base is in {held[0]} and case {sides[-1].case!r} in {held[-1]}. "
            "AVK does not convert currencies, so it cannot subtract them"
        )
    stream = ParquetStream(
        path,
        {
            "schema_version": SCHEMA_VERSION,
            "table": "policy_contributions",
            "product": base.code,
            "scenario": sides[-1].case,
            "step": step,
            "kernel_identity": base.kernel.identity,
            "valuation_date": str(base.config.valuation_date),
        },
        lambda: None,
    )
    try:
        for start, stop in base.ranges():
            numbers = base.numbers(start, stop)
            values = [
                side.project(start, stop, request, aggregate=total).slices[0]
                for side, total in zip(sides, totals, strict=True)
            ]
            columns: dict[str, Any] = {
                POLICY: numbers,
                STEP: pl.repeat(step, stop - start, dtype=pl.Int64, eager=True),
            }
            for item in measures:
                for k, (part, label) in enumerate(zip(item.parts, item.labels, strict=True)):
                    sign = item.sign if item.kind == RATIO and k == 0 else 1.0
                    found = [sign * rows[labels.index(label)] for rows in values]
                    columns.update(zip(_side_names(part, len(sides)), found, strict=True))
                    if len(sides) == 2 and item.kind == SUM:
                        before, after = (np.where(np.isnan(value), 0.0, value) for value in found)
                        columns[f"{part}__change"] = after - before
            stream.append(pl.DataFrame(columns))
        stream.close()
    except BaseException:
        stream.abandon()
        raise
    return [total[0, :, step] for total in totals]


def published_path(folder: Path, code: str, case: str) -> Path:
    """The aggregate file of one product and case in a finished run."""
    where = folder if case == BASE else folder / case
    return where / f"{file_name(code, case, 'aggregate_output')}.csv"


def published_figures(folder: Path, code: str, case: str, step: int) -> dict[str, float]:
    """The step's row of a finished run's aggregate file."""
    path = published_path(folder, code, case)
    try:
        with path.open(newline="", encoding="utf-8-sig") as source:
            header = next(csv.reader(source), [])
        repeated = [name for name, count in Counter(header).items() if count > 1]
        if repeated:
            raise InputError(f"{path}: column(s) {repeated} appear twice")
        frame = pl.scan_csv(path, infer_schema_length=None).filter(pl.col(STEP) == step).collect()
    except (OSError, UnicodeError, csv.Error, pl.exceptions.PolarsError) as exc:
        raise InputError(f"{PURPOSE}: cannot read the published results {path}: {exc}") from exc
    if frame.height != 1:
        raise InputError(f"{PURPOSE}: {path} has {frame.height} rows at step {step}, not one")
    return {
        name: math.nan if value is None else float(value)
        for name, value in frame.row(0, named=True).items()
        if not isinstance(value, str)
    }


def same_bits(a: float, b: float) -> bool:
    """Equal figures, two undefined ones included."""
    return a == b or (math.isnan(a) and math.isnan(b))


RECONCILIATION = {
    "Product": pl.String,
    "Scenario": pl.String,
    "Measure": pl.String,
    "Kind": pl.String,
    "Step": pl.Int64,
    "Policies": pl.Int64,
    "Headline": pl.Float64,
    "From_Policies": pl.Float64,
    "Exact": pl.Boolean,
    "Independent_Sum": pl.Float64,
    "Residual": pl.Float64,
    "Undefined_Policies": pl.Int64,
    "Published": pl.Float64,
    "Matches_Published": pl.Boolean,
    "Reason": pl.String,
}


def reconcile(
    path: Path,
    sides: tuple[ProductCase, ...],
    measures: tuple[Measure, ...],
    step: int,
    totals: Sequence[Mapping[str, float]],
    published: Path | None,
) -> list[dict[str, Any]]:
    """Add the written policies up again and set them beside each headline."""
    rows = []
    for index, side in enumerate(sides):
        figures = (
            None if published is None else published_figures(published, side.code, side.case, step)
        )
        for item in measures:
            names = [_side_names(part, len(sides))[index] for part in item.parts]
            found = [column_total(path, name) for name in names]
            kernel = [totals[index][label] for label in item.labels]
            headline = item.headline([item.sign * kernel[0], *kernel[1:]])
            policies = item.headline([total.ordered for total in found])
            exact = item.headline([total.exact for total in found])
            zero = item.kind == RATIO and kernel[1] == 0
            policy_zero = item.kind == RATIO and found[1].ordered == 0
            exact_zero = item.kind == RATIO and found[1].exact == 0
            row: dict[str, Any] = {
                "Product": side.code,
                "Scenario": side.case,
                "Measure": item.name,
                "Kind": item.kind,
                "Step": step,
                "Policies": side.policies,
                "Headline": None if zero else headline,
                "From_Policies": None if policy_zero else policies,
                "Exact": zero == policy_zero and same_bits(headline, policies),
                "Independent_Sum": None if exact_zero else exact,
                "Residual": None if zero or exact_zero else headline - exact,
                "Undefined_Policies": max(total.undefined for total in found),
                "Reason": ZERO_DENOMINATOR if zero or policy_zero or exact_zero else None,
            }
            if figures is not None:
                if item.name not in figures:
                    raise InputError(
                        f"{PURPOSE}: the published results of {side.code} {side.case} have no "
                        f"{item.name}"
                    )
                row["Published"] = (
                    None if zero and same_bits(headline, figures[item.name]) else figures[item.name]
                )
                row["Matches_Published"] = same_bits(headline, figures[item.name])
            rows.append(row)
    return rows


@dataclass(frozen=True)
class Contributions:
    """The written files, one per product, and the reconciliation of every headline."""

    files: tuple[Path, ...]
    reconciliation: pl.DataFrame

    @property
    def reconciled(self) -> bool:
        """Every headline is reproduced, and equals its published figure when one was given."""
        return self.failures().is_empty()

    def failures(self) -> pl.DataFrame:
        """The headlines the policies (or the published results) do not reproduce."""
        return self.reconciliation.filter(
            ~pl.col("Exact") | ~pl.col("Matches_Published").fill_null(True)
        )


def policy_contributions(
    config: str | Path | RunConfig,
    *,
    output: str | Path | None = None,
    case: str | None = None,
    measures: Sequence[str] | None = None,
    step: int | None = None,
    published: str | Path | None = None,
    root: str | Path | None = None,
) -> Contributions:
    """Write what each policy adds to every headline of a single-path Valuation run file.

    `case` sets one of the run file's cases beside the base. `measures` are aggregate output
    columns (default: the product's case impact measures); `step` is the projection step
    (default: the product's headline step). `published` is the folder of a finished run of the
    same file: each headline must then equal its published figure exactly. Files go to `output`
    (default: `contributions` under the run's output folder).
    """
    products = product_cases(config, case=case, root=root, purpose=PURPOSE)
    rows: list[dict[str, Any]] = []
    first = next(iter(products.values()))[0]
    folder = output_folder(first.report, output, "contributions", root)
    summary = folder / "contributions_reconciliation.csv"
    published_folder = None if published is None else Path(published)
    inputs: set[Path] = set()
    targets = []
    for code, sides in products.items():
        base = sides[0]
        for side in sides[1:]:
            if side.policies != base.policies or any(
                not side.numbers(start, stop).equals(base.numbers(start, stop))
                for start, stop in base.ranges()
            ):
                raise ConfigError(
                    f"{PURPOSE}: case {side.case!r} values other policies than the base; "
                    "compare two runs instead"
                )
        for side in sides:
            inputs.update(run_input_paths(side.report, root))
            if published_folder is not None:
                inputs.add(published_path(published_folder, code, side.case))
        path = folder / f"{file_name(code, sides[-1].case, 'contributions')}.parquet"
        targets.append((path, path.with_name(f".{path.name}.partial"), sides))
    protect_inputs(
        (summary, *(target for path, partial, _ in targets for target in (path, partial))), inputs
    )

    for path, partial, sides in targets:
        chosen = sides[0].factory.case_impact_step if step is None else step
        if not 0 <= chosen < sides[0].months:
            raise ConfigError(f"{PURPOSE}: step {chosen} is outside 0 to {sides[0].months - 1}")
        wanted = product_measures(sides[0], measures)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            totals = write_contributions(sides, wanted, chosen, partial)
            labels = tuple(dict.fromkeys(label for item in wanted for label in item.labels))
            named = [dict(zip(labels, map(float, total), strict=True)) for total in totals]
            rows += reconcile(
                partial,
                sides,
                wanted,
                chosen,
                named,
                published_folder,
            )
            partial.replace(path)
        except OSError as exc:
            raise OutputError(f"Cannot write {path}: {exc}") from exc
        finally:
            partial.unlink(missing_ok=True)
    table = pl.DataFrame(rows, schema=RECONCILIATION, orient="row")
    (table if published is not None else table.drop("Published", "Matches_Published")).write_csv(
        summary
    )
    return Contributions((*(path for path, _, _ in targets), summary), table)


def largest_contributions(path: str | Path, measure: str, top: int = 10) -> pl.DataFrame:
    """The policies with the largest part of `measure` in a contributions file, by size, then
    one row for all others, so that the rows add up to the figure (or, in a file with a
    case, to its change).

    A policy's part of a book ratio is its numerator over the book's denominator in the same
    scenario. Undefined values count as zero in changes and book ratios. A zero book
    denominator gives one row with the reason and no ranking.
    """
    if top < 1:
        raise ConfigError("top must be at least 1")
    path = Path(path)
    try:
        lazy = pl.scan_parquet(path)
        names = set(lazy.collect_schema().names())
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise InputError(f"Cannot read contributions from {path}: {exc}") from exc
    schema = {
        "Rank": pl.Int64,
        POLICY: pl.String,
        "Policies": pl.Int64,
        "Contribution": pl.Float64,
        "Share": pl.Float64,
    }
    if measure in names:
        part, total = pl.col(measure), column_total(path, measure).exact
    elif f"{measure}__change" in names:
        part, total = pl.col(f"{measure}__change"), column_total(path, f"{measure}__change").exact
    else:
        suffixes = ("",) if f"{measure}__numerator" in names else ("__base", "__case")
        ratio = [(f"{measure}__numerator{s}", f"{measure}__denominator{s}") for s in suffixes]
        if any(name not in names for pair in ratio for name in pair):
            raise ConfigError(f"{path.name} has no measure {measure}")
        sums = [tuple(column_total(path, name).exact for name in pair) for pair in ratio]
        if any(d == 0 for _, d in sums):
            return pl.DataFrame(
                [{"Reason": ZERO_DENOMINATOR}], schema={**schema, "Reason": pl.String}
            )
        parts = [pl.col(n).fill_nan(0.0) / d for (n, _), (_, d) in zip(ratio, sums, strict=True)]
        figures = [_divide(n, d) for n, d in sums]
        part, total = parts[0], figures[0]
        if len(parts) == 2:
            part, total = parts[1] - parts[0], figures[1] - figures[0]
    valid = lazy.select(POLICY, part.alias("Contribution")).filter(
        pl.col("Contribution").is_not_nan()
    )
    count = int(valid.select(pl.len()).collect(engine="streaming").item())
    found = (
        valid.with_columns(pl.col("Contribution").abs().alias("_size"))
        .top_k(top, by=["_size", POLICY], reverse=[False, True])
        .collect(engine="streaming")
        .sort("_size", POLICY, descending=[True, False])
    )
    shown = found["Contribution"].to_list()
    rows = [
        {"Rank": i + 1, POLICY: number, "Policies": 1, "Contribution": value}
        for i, (number, value) in enumerate(zip(found[POLICY], shown, strict=True))
    ]
    if count > len(rows):
        rest = math.fsum((total, *(-value for value in shown)))
        rows.append(
            {"Rank": None, POLICY: None, "Policies": count - len(rows), "Contribution": rest}
        )
    share = pl.col("Contribution") / total if total else pl.lit(None, pl.Float64)
    return pl.DataFrame(rows, schema=schema, orient="row").with_columns(share.alias("Share"))
