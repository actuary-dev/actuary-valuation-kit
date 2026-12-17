"""Compare the complete policy population on one path of two seriatim outputs."""

import math
from pathlib import Path
from typing import Any

import polars as pl

from avk.ui.studio import results

# Term's step-0 present values and step-1 annualised premium are amounts per contract.
# Reserve-per-survivor ratios, codes and unclassified slices never get portfolio totals.
_ADDITIVE = frozenset(
    {"MCEV_pvfp_BE", "MCEV_pv_premium_BE", "MCEV_bel_BE", "MCEV_fcc_BE", "Annualised_premium"}
)


def _paths(frame: pl.LazyFrame, column: str) -> set[str] | None:
    schema = frame.collect_schema()
    if schema.get("Policy_Number") != pl.String:
        raise ValueError("Both outputs need text policy numbers.")
    if column in ("Policy_Number", "Scenario") or column not in schema:
        raise ValueError("Choose a measure present in both policy outputs.")
    if "Scenario" not in schema:
        return None
    if schema["Scenario"] != pl.String:
        raise ValueError("Use text scenario identifiers in both outputs.")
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


def compare(a: Path, b: Path, column: str, scenario: str | None = None) -> dict[str, Any]:
    """Select a shared path and return full counts, eligible totals and the 25 largest moves.

    For additive amounts a new policy contributes its B amount and an exit contributes
    minus its A amount. An absent observation on an existing policy stays unknown.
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

    additive = column in _ADDITIVE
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
