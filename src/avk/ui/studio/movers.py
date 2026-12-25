"""Compare the complete policy population on one path of two seriatim outputs."""

import math
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

import polars as pl

from avk import api
from avk.ui.studio import results

# Values by policy at the headline step are calculated for books up to this size.
MOST_POLICIES = 100_000


def at_headline(
    run: Path, output: Path, product: str, case: str | None, column: str
) -> Path | None:
    """One measure of the policies in `output`, at the step of the headline figures.

    A policy output holds the opening values, and most headline figures stand one step later.
    The values are calculated from the run's own inputs, and kept beside the run only when
    they add up to its published figure exactly. Otherwise, and for a run this cannot be done
    for (several economic paths, a case with its own policies, a ratio), the answer is None.
    """
    kept = run / "by_policy" / f"{output.stem}-{column}.parquet"
    if kept.is_file():
        return kept
    if results._scan(output).select(pl.len()).collect().item() > MOST_POLICIES:
        return None
    try:
        with tempfile.TemporaryDirectory() as folder:
            found = api.policy_contributions(
                run / "run.json",
                output=folder,
                case=case,
                measures=(column,),
                published=run / "output",
            )
            name = column if case is None else f"{column}__case"
            wanted = f"{product}_{case or 'Base'}_contributions.parquet"
            file = next((f for f in found.files if f.name == wanted), None)
            if file is None or not found.reconciled or name not in pl.read_parquet_schema(file):
                return None
            values = pl.read_parquet(file, columns=["Policy_Number", name])
            kept.parent.mkdir(exist_ok=True)
            partial = kept.with_name(f"{uuid4().hex}.partial")
            values.rename({name: column}).write_parquet(partial)
            partial.replace(kept)
    except (api.AvkError, OSError, pl.exceptions.PolarsError):
        return None
    return kept


def _paths(frame: pl.LazyFrame, column: str) -> set[str] | None:
    schema = frame.collect_schema()
    if schema.get("Policy_Number") != pl.String:
        raise ValueError("The policy numbers of both outputs must be text.")
    if column in ("Policy_Number", "Scenario") or column not in schema:
        raise ValueError("Choose a measure present in both policy outputs.")
    if "Scenario" not in schema:
        return None
    if schema["Scenario"] != pl.String:
        raise ValueError("The scenario names of both outputs must be text.")
    paths = set(frame.select(pl.col("Scenario").unique()).collect().to_series().to_list())
    if any(path is None or not path.strip() for path in paths):
        raise ValueError("An output contains blank scenario identifiers.")
    return paths


def _policies(frame: pl.LazyFrame, column: str, scenario: str | None, side: str) -> pl.DataFrame:
    if scenario is not None:
        frame = frame.filter(pl.col("Scenario") == scenario)
    data = frame.select(pl.col("Policy_Number").alias("id"), pl.col(column).alias(side)).collect()
    if data.select((pl.col("id").str.strip_chars() == "").fill_null(True).any()).item():
        raise ValueError(f"Run {side.upper()} contains blank policy numbers on this path.")
    if data["id"].n_unique() != data.height:
        raise ValueError(f"Run {side.upper()} repeats a policy number on this path.")
    # An entirely blank CSV column can be inferred as text.
    if not data[side].dtype.is_numeric() and data[side].null_count() != data.height:
        raise ValueError("Choose a numeric measure in both policy outputs.")
    value = pl.col(side).cast(pl.Float64)
    return data.with_columns(pl.when(value.is_finite()).then(value).alias(side))


def _total(values: pl.Series) -> float | None:
    if values.null_count():
        return None
    # Opposing large values can erase a small policy contribution in a plain sum.
    try:
        return math.fsum(values)
    except OverflowError as error:
        raise ValueError("The selected amounts overflow the portfolio total.") from error


def compare(
    a: Path, b: Path, column: str, scenario: str | None = None, *, additive: bool
) -> dict[str, Any]:
    """Select a shared path and return full counts, eligible totals and the 25 largest moves.

    `additive` comes from the output dictionary (`Summable`): only then do policy values
    add up to book totals. For additive amounts a new policy contributes its B amount and
    an exit contributes minus its A amount. An absent observation on an existing policy
    stays unknown. Ratios, per-policy values, attributes and unclassified columns get
    policy-by-policy differences only.
    """
    try:
        first, second = results._scan(a), results._scan(b)
        pa, pb = _paths(first, column), _paths(second, column)
        if (pa is None) != (pb is None):
            raise ValueError("Only one output contains scenarios. Choose compatible outputs.")
        common = sorted((pa or set()) & (pb or set()))
        if pa is not None and not common:
            raise ValueError("The outputs have no scenario in common.")
        if scenario is None and common:
            scenario = common[0]
        if scenario is not None and scenario not in common:
            raise ValueError("Choose a scenario present in both outputs.")
        left = _policies(first, column, scenario, "a")
        right = _policies(second, column, scenario, "b")
    except pl.exceptions.PolarsError as error:
        raise ValueError("Cannot read the selected policy outputs. Check both files.") from error

    total_a = _total(left["a"]) if additive else None
    total_b = _total(right["b"]) if additive else None
    if total_a is not None and total_b is not None and not math.isfinite(total_b - total_a):
        raise ValueError("The selected amounts overflow the portfolio difference.")
    # Retain both keys until after classifying entries and exits. A null amount alone
    # cannot tell us whether the policy was absent.
    joined = left.join(right, on="id", how="full", coalesce=False)
    entry, exit_ = pl.col("id").is_null(), pl.col("id_right").is_null()
    delta = pl.col("b") - pl.col("a")
    if additive:
        delta = pl.when(entry).then(pl.col("b")).when(exit_).then(-pl.col("a")).otherwise(delta)
    ranked = joined.with_columns(delta.alias("diff"))
    if ranked["diff"].is_infinite().any():
        raise ValueError("The selected amounts overflow the policy difference.")
    bridge = None
    if total_a is not None and total_b is not None:
        # Use the entire selected path for each contribution, before ranking the preview.
        entered = ranked["id"].is_null()
        exited = ranked["id_right"].is_null()
        changes = ranked["diff"]
        bridge = {
            "matched": _total(changes.filter(~(entered | exited))),
            "entered": _total(changes.filter(entered)),
            "exited": _total(changes.filter(exited)),
        }
    # Break ties on the exact policy number, even at the cut-off. Materialize labels
    # only for the small response, and explicitly sort the unordered top-k set.
    policy = pl.coalesce("id", "id_right")
    order = [pl.col("diff").abs(), policy]
    top = ranked.top_k(25, by=order, reverse=[False, True]).sort(
        order, descending=[True, False], nulls_last=True
    )
    rows = top.select(
        policy.alias("id"),
        "a",
        "b",
        "diff",
        pl.when(entry)
        .then(pl.lit("only_b"))
        .when(exit_)
        .then(pl.lit("only_a"))
        .otherwise(pl.lit("matched"))
        .alias("status"),
    )
    return {
        "column": column,
        "scenario": scenario,
        "scenarios": common,
        "paths_only_a": len(pa or ()) - len(common),
        "paths_only_b": len(pb or ()) - len(common),
        "additive": additive,
        "matched": left.height + right.height - joined.height,
        "only_a": joined.height - right.height,
        "only_b": joined.height - left.height,
        "missing_a": left["a"].null_count(),
        "missing_b": right["b"].null_count(),
        "total_a": total_a,
        "total_b": total_b,
        "bridge": bridge,
        "rows": rows.to_dicts(),
    }
