"""The policy part of a movement: what left, joined or differs from what was expected.

The opening run's value of each policy at the closing date (its expected value) is matched by
policy number with the closing policy file valued on the opening basis. Both sides are written
to Parquet first and joined lazily, so per-policy values never sit in Python objects.

A continuing policy is expected to be partly gone: its expected value `E` is the value of the
lives `S` the opening run still expects. The closing file holds it whole, with value `A`. Its
effect `A - E` is `A (1 - S)`, for staying in force, plus `A S - E`. `S` is on the measure's own
basis. The second part is zero when the contract data is unchanged and the value depends only
on policy age, duration and lives. It is not zero when the data changed, or when something
counts from the valuation date and so starts again at the closing date: the annual curves,
expense inflation, the years of the IFRS renewal expense schedule and, in a monthly flow such
as the increase in reserves, the opening balance.
"""

import math
from collections.abc import Mapping, Sequence
from itertools import chain
from pathlib import Path
from typing import Any

import polars as pl

from avk.analysis.contributions import POLICY, SUM, Measure
from avk.analysis.projection import ProductCase
from avk.runs.scope import book_currency
from avk.runtime.errors import ConfigError, InputError

IDENTIFIER = "Policy Number"  # the column the model points take their number from
LEFT, NEW, ADDED, CONTINUING = "left", "new business", "added in force", "continuing"
EXPECTED_LIVES = "Expected_Lives"
MAIN_BASIS = "be"
RESTARTED = "Continuing policies: restarted at the closing date"
SUPPRESSED = "Suppressed groups"
BLANK = "(blank)"


def _supplied(side: ProductCase) -> pl.DataFrame:
    """The policy file as supplied, its policy number as the text column `Policy_Number`."""
    frame = side.report.inputs.read(side.factory.policy_table)
    return frame.rename({IDENTIFIER: POLICY}).with_columns(pl.col(POLICY).cast(pl.String))


def require_same_currency(opening: ProductCase, closing: ProductCase) -> None:
    """Refuse two known currencies, from the policy files or declared in the run files."""
    found: set[str] = set()
    for side in (opening, closing):
        frame = side.report.inputs.read(side.factory.policy_table)
        if "Currency" in frame.columns:
            found |= set(frame["Currency"].cast(pl.String).drop_nulls().unique())
    if len(found) < 2:
        declared = (book_currency(opening.report), book_currency(closing.report))
        found |= {currency for currency in declared if currency}
    if len(found) > 1:
        raise InputError(f"The policy files hold several currencies: {sorted(found)}")


def _differs(column: str, before: pl.DataFrame, after: pl.DataFrame) -> pl.Expr:
    """Whether a contract column changed: numbers by value, anything else as text."""
    numeric = before.schema[column].is_numeric() and after.schema[column].is_numeric()
    kind = pl.Float64 if numeric else pl.String
    old, new = pl.col(column).cast(kind), pl.col(f"{column}__closing").cast(kind)
    return old.ne_missing(new).alias(column)


def _data_changes(before: pl.DataFrame, after: pl.DataFrame) -> tuple[pl.LazyFrame, dict[str, int]]:
    """Per continuing policy whether its contract data changed, and the count by column."""
    shared = [name for name in before.columns if name in after.columns and name != POLICY]
    joined = before.lazy().join(
        after.lazy().select(POLICY, *shared),
        on=POLICY,
        how="inner",
        suffix="__closing",
        validate="1:1",
    )
    flags = joined.select(POLICY, *(_differs(name, before, after) for name in shared))
    counts = flags.select(pl.col(shared).sum()).collect(engine="streaming").row(0, named=True)
    changed = flags.select(POLICY, pl.any_horizontal(shared).alias("Data_Changed"))
    return changed, {name: int(count) for name, count in counts.items() if count}


def expected_lives(side: ProductCase, measures: Sequence[Measure]) -> dict[str, Measure]:
    """Per additive measure, the opening lives of a month on its own basis, one life per policy
    at the valuation date. A measure without a basis uses the best-estimate lives."""
    schema = side.factory.valuation_output_schema(side.config.run_type, side.points.frame)
    bases = {output: basis or MAIN_BASIS for output, _, basis in schema.entries}
    found = {}
    for item in measures:
        if item.kind == SUM:
            basis = bases[item.name]
            name = EXPECTED_LIVES if basis == MAIN_BASIS else f"{EXPECTED_LIVES}_{basis}"
            found[item.name] = Measure(name, (side.label("lives_begin", basis),))
    return found


def write_policy_effects(
    expected: Path,
    actual: Path,
    opening: ProductCase,
    closing: ProductCase,
    lives: Mapping[str, Measure],
    months: int,
    group_by: str | None,
    path: Path,
) -> dict[str, int]:
    """Write each policy's status and, per additive measure, its expected value, its value on
    the opening basis, the effect and, for a continuing policy, the part of the effect that
    comes from staying in force; return the changed contract columns with their counts.
    `lives` names the measures, each with the expected lives of its basis.

    A policy whose value is undefined counts as zero, as in the book totals.
    """
    counted = tuple(dict.fromkeys(item.name for item in lives.values()))
    before, after = _supplied(opening), _supplied(closing)
    if group_by is not None and not (group_by in before.columns and group_by in after.columns):
        raise ConfigError(f"Both policy files need the column {group_by!r} to group by it")
    changed, counts = _data_changes(before, after)
    # `Duration_in_Months` counts the issue month: at most `months` means issued since.
    issued = closing.points.frame.lazy().select(
        pl.col("Policy_Number").cast(pl.String).alias(POLICY),
        (pl.col("Duration_in_Months") <= months).alias("_new"),
    )
    sides = [
        pl.scan_parquet(file).select(
            POLICY,
            pl.lit(True).alias(f"_{side}"),
            *(pl.col(name).fill_nan(0.0).alias(f"{name}__{side}") for name in lives),
            *(counted if side == "expected" else ()),
        )
        for side, file in (("expected", expected), ("actual", actual))
    ]
    status = (
        pl.when(pl.col("_actual").is_null())
        .then(pl.lit(LEFT))
        .when(pl.col("_expected").is_not_null())
        .then(pl.lit(CONTINUING))
        .when(pl.col("_new"))
        .then(pl.lit(NEW))
        .otherwise(pl.lit(ADDED))
        .alias("Status")
    )
    table = (
        sides[0]
        .join(sides[1], on=POLICY, how="full", coalesce=True, validate="1:1")
        .join(issued, on=POLICY, how="left")
        .join(changed, on=POLICY, how="left")
        .with_columns(status, pl.col("Data_Changed").fill_null(False))
    )
    columns = [POLICY, "Status", "Data_Changed", *counted]
    if group_by is not None:
        group = pl.col(group_by).cast(pl.String).alias("Group")
        table = (
            table.join(after.lazy().select(POLICY, group), on=POLICY, how="left")
            .join(before.lazy().select(POLICY, group), on=POLICY, how="left", suffix="_opening")
            .with_columns(pl.coalesce("Group", "Group_opening").fill_null(BLANK))
        )
        columns.append("Group")
    effects = []
    for name, survivors in lives.items():
        held, value = pl.col(f"{name}__expected"), pl.col(f"{name}__actual")
        effect = value.fill_null(0.0) - held.fill_null(0.0)
        stayed = pl.when(pl.col("Status") == CONTINUING).then(
            value * (1 - pl.col(survivors.name)).clip(0.0, 1.0)
        )
        effects += [
            held,
            value,
            effect.alias(f"{name}__effect"),
            stayed.alias(f"{name}__in_force"),
        ]
    # Sorted, so that the threads of the join cannot change a byte.
    table.select(*columns, *effects).sort(POLICY).sink_parquet(path)
    return counts


def policy_lines(path: Path, measure: str) -> list[tuple[str, float, int]]:
    """The policy lines of the walk: text, correctly rounded effect, number of policies. The
    lines add up to every policy's effect."""
    effect, stayed = f"{measure}__effect", f"{measure}__in_force"
    changed = pl.col("Data_Changed")

    def read(status: str, *more: pl.Expr) -> pl.DataFrame:
        rows = pl.scan_parquet(path).filter(pl.col("Status") == status, *more)
        return rows.select(effect, stayed).collect(engine="streaming")

    lines = []
    for text, status in (
        ("Policies that left", LEFT),
        ("New business", NEW),
        ("Policies added in force", ADDED),
    ):
        frame = read(status)
        lines.append((text, math.fsum(frame[effect].to_numpy()), frame.height))
    parts = (
        ("Continuing policies: changed contract data", read(CONTINUING, changed)),
        (RESTARTED, read(CONTINUING, ~changed)),
    )
    kept = [part[stayed].to_numpy() for _, part in parts]
    text = "Continuing policies: in force against expected exits"
    lines.append((text, math.fsum(chain(*kept)), sum(part.height for _, part in parts)))
    for (text, part), in_force in zip(parts, kept, strict=True):
        rest = math.fsum(chain(part[effect].to_numpy(), -in_force))
        lines.append((text, rest, part.height))
    return lines


def undefined_policies(path: Path, measures: Sequence[Measure]) -> dict[str, int]:
    """Per measure, the policies of a written side with an undefined value (NaN), where any."""
    counts = (
        pl.scan_parquet(path)
        .select(pl.any_horizontal(pl.col(*m.parts).is_nan()).sum().alias(m.name) for m in measures)
        .collect(engine="streaming")
    )
    return {name: int(count) for name, count in counts.row(0, named=True).items() if count}


def magnitude(path: Path, measure: str) -> tuple[float, int]:
    """The total size of the expected and actual values, which bounds the rounding of any
    sum of them, and the number of policies."""
    sizes = (pl.col(f"{measure}__{side}").abs().sum() for side in ("expected", "actual"))
    frame = pl.scan_parquet(path).select(pl.len(), pl.sum_horizontal(sizes).alias("size"))
    count, size = frame.collect(engine="streaming").row(0)
    return float(size), int(count)


def group_effects(path: Path, measures: Sequence[str], minimum: int) -> pl.DataFrame:
    """Policy effects by group. Groups below `minimum` policies are pooled in one row with
    their count and total, so nothing disappears."""
    frame = pl.read_parquet(path, columns=["Group", *(f"{name}__effect" for name in measures)])
    rows: list[dict[str, Any]] = [
        {
            "Group": str(group),
            "Policies": part.height,
            **{name: math.fsum(part[f"{name}__effect"].to_numpy()) for name in measures},
        }
        for (group,), part in frame.group_by("Group")
    ]
    rows.sort(key=lambda row: row["Group"])
    shown = [row for row in rows if row["Policies"] >= minimum]
    pooled = [row for row in rows if row["Policies"] < minimum]
    # A pool that is itself too small would reveal the group behind it by subtraction.
    while pooled and shown and sum(row["Policies"] for row in pooled) < minimum:
        smallest = min(shown, key=lambda row: (row["Policies"], row["Group"]))
        shown.remove(smallest)
        pooled.append(smallest)
    if pooled:
        shown.append(
            {
                "Group": SUPPRESSED,
                "Policies": sum(row["Policies"] for row in pooled),
                **{name: math.fsum(row[name] for row in pooled) for name in measures},
            }
        )
    schema = {"Group": pl.String, "Policies": pl.Int64, **dict.fromkeys(measures, pl.Float64)}
    return pl.DataFrame(shown, schema=schema, orient="row")
