"""Compare the complete policy population on one path of two seriatim outputs."""

import hashlib
import math
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

import polars as pl

from avk import api
from avk.ui.studio import results
from avk.ui.studio.store import read_json

# Values by policy at the headline step are calculated for books up to this size.
MOST_POLICIES = 100_000
BY_POLICY = ("Valuation", "Sensitivities")


def by_policy(run: Path, product: str, case: str | None, column: str, step: int) -> Path:
    """What each policy adds to one published figure of a finished run, as a file.

    Where the run's own policy file adds up to the figure, it is used. It mostly holds the
    opening values, and most headline figures stand one step later: those values are calculated
    from the run's own inputs, and used only when they add up to the published figure exactly.
    They are kept beside the run. A ValueError says why there are none.
    """
    name = hashlib.sha256(f"{product}/{case}/{column}/{step}".encode()).hexdigest()[:24]
    kept = run / "by_policy" / f"{name}.parquet"
    if kept.is_file():
        return kept
    kept.parent.mkdir(exist_ok=True)
    written = _written(run / "output", product, case, column, step)
    if written is not None:
        return _keep(written, kept)
    if case == "StressCapital":
        raise ValueError(
            "The run writes no amounts by policy for this figure. Press one of the stresses to "
            "see its policies."
        )
    record = read_json(run / "output" / "run_record.json", None) or {}
    if ((record.get("scope") or {}).get("run_type") or "Valuation") not in BY_POLICY:
        raise ValueError(
            "AVK calculates what each policy adds for valuation and sensitivity runs only. Run "
            "this book as a valuation to see it."
        )
    if _valued(record, product, case) > MOST_POLICIES:
        raise ValueError(
            f"This run has more than {MOST_POLICIES:,} policies, so what each one adds is not "
            "calculated here. The table Policies of the run holds their opening values."
        )
    try:
        with tempfile.TemporaryDirectory() as folder:
            found = api.policy_contributions(
                run / "run.json",
                output=folder,
                case=case,
                measures=(column,),
                step=step,
                published=run / "output",
            )
            wanted = f"{product}_{case or 'Base'}_contributions.parquet"
            file = next((f for f in found.files if f.name == wanted), None)
            held = column if case is None else f"{column}__case"
            if file is None or held not in pl.read_parquet_schema(file):
                raise ValueError(
                    "This is an amount per policy or a ratio, so the policies do not add up to it."
                )
            if not found.reconciled:
                raise ValueError(
                    "The policies no longer add up to this figure: an input or the engine has "
                    "changed since the run. Press Rerun to value the book again."
                )
            values = pl.read_parquet(file, columns=["Policy_Number", held])
            return _keep(values.rename({held: column}), kept)
    except api.AvkError as error:
        raise ValueError(f"What each policy adds cannot be calculated. {error}") from error
    except (OSError, pl.exceptions.PolarsError) as error:
        raise ValueError(
            "What each policy adds could not be read or kept. Check that the disk is not full."
        ) from error


def _keep(values: pl.DataFrame, kept: Path) -> Path:
    partial = kept.with_name(f"{uuid4().hex}.partial")
    values.write_parquet(partial)
    partial.replace(kept)
    return kept


def _written(
    output: Path, product: str, case: str | None, column: str, step: int
) -> pl.DataFrame | None:
    """The run's policy file, when its values add up to the figure at this step."""
    paths = {
        item["kind"]: output / item["path"]
        for item in results.list_outputs(output, [product])
        if (item["product"], item["case"]) == (product, case or "Base")
        and item["path"].count("/") <= 1
    }
    if not {"aggregate", "seriatim"} <= paths.keys():
        return None
    totals, policies = (results.scan(paths[kind]) for kind in ("aggregate", "seriatim"))
    names = policies.collect_schema().names()
    if "Scenario" in names or column not in names or column not in totals.collect_schema():
        return None
    amount = pl.col(column).cast(pl.Float64, strict=False)
    figure = totals.filter(pl.col("Projection_Step") == step).select(amount).collect()[column]
    values = policies.select(pl.col("Policy_Number").cast(pl.String), amount).collect()
    total = _total(values[column])
    if len(figure) != 1 or figure[0] is None or total is None:
        return None
    if not figure[0] and case != "StressCapital":
        return None  # amounts per policy, which are never added, agree with it by chance
    return values if math.isclose(total, figure[0], rel_tol=1e-9, abs_tol=1e-9) else None


def _valued(record: dict[str, Any], product: str, case: str | None) -> int:
    """How many policies the run recorded for a product; a case can have a book of its own."""
    scope = record.get("scope") or {}
    own = ((scope.get("case_inputs") or {}).get(case) or {}).get("policies") or {}
    return int(own.get(product) or (scope.get("policies") or {}).get(product) or 0)


def heaviest(file: Path, column: str, count: int) -> dict[str, Any]:
    """The policies with the largest part of a figure, and what the others add."""
    values = pl.read_parquet(file)
    total = _total(values[column])
    size = pl.col(column).abs()
    top = values.top_k(count, by=[size, "Policy_Number"], reverse=[False, True]).sort(
        size, "Policy_Number", descending=[True, False]
    )
    listed = math.fsum(top[column])
    return {
        "policies": values.height,
        "total": total,
        "other": None if total is None else total - listed,
        "rows": [
            {"id": key, "value": value} for key, value in top.select("Policy_Number", column).rows()
        ],
    }


def _paths(frame: pl.LazyFrame, column: str) -> set[str] | None:
    schema = frame.collect_schema()
    if schema.get("Policy_Number") != pl.String:
        raise ValueError("The policy numbers of one run cannot be read as text. Run it again.")
    if column in ("Policy_Number", "Scenario") or column not in schema:
        raise ValueError("Only one of the runs has this measure by policy. Choose another.")
    if "Scenario" not in schema:
        return None
    if schema["Scenario"] != pl.String:
        raise ValueError("The path names of one run cannot be read as text. Run it again.")
    paths = set(frame.select(pl.col("Scenario").unique()).collect().to_series().to_list())
    if any(path is None or not path.strip() for path in paths):
        raise ValueError(
            "One of the runs has a path without a name. Name every scenario, then run it again."
        )
    return paths


def _policies(frame: pl.LazyFrame, column: str, scenario: str | None, side: str) -> pl.DataFrame:
    if scenario is not None:
        frame = frame.filter(pl.col("Scenario") == scenario)
    data = frame.select(pl.col("Policy_Number").alias("id"), pl.col(column).alias(side)).collect()
    if data.select((pl.col("id").str.strip_chars() == "").fill_null(True).any()).item():
        raise ValueError(
            f"Run {side.upper()} has a policy without a number, so policies cannot be matched. Add "
            "the number to its book, then run it again."
        )
    if data["id"].n_unique() != data.height:
        raise ValueError(
            f"Run {side.upper()} has a policy number twice, so policies cannot be matched. Correct "
            "its book, then run it again."
        )
    # An entirely blank CSV column can be inferred as text.
    if not data[side].dtype.is_numeric() and data[side].null_count() != data.height:
        raise ValueError("This measure is not a number in both runs. Choose another.")
    value = pl.col(side).cast(pl.Float64)
    return data.with_columns(pl.when(value.is_finite()).then(value).alias(side))


def _total(values: pl.Series) -> float | None:
    if values.null_count():
        return None
    # Opposing large values can erase a small policy contribution in a plain sum.
    try:
        return math.fsum(values)
    except OverflowError as error:
        raise ValueError(
            "The amounts of this measure are too large to add. Choose another."
        ) from error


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
        first, second = results.scan(a), results.scan(b)
        pa, pb = _paths(first, column), _paths(second, column)
        if (pa is None) != (pb is None):
            raise ValueError(
                "Only one of the runs has economic paths. Choose two runs of the same kind."
            )
        common = sorted((pa or set()) & (pb or set()))
        if pa is not None and not common:
            raise ValueError(
                "The runs have no economic path in common. Choose two runs with the same scenarios."
            )
        if scenario is None and common:
            scenario = common[0]
        if scenario is not None and scenario not in common:
            raise ValueError("Only one of the runs has this path. Choose another.")
        left = _policies(first, column, scenario, "a")
        right = _policies(second, column, scenario, "b")
    except pl.exceptions.PolarsError as error:
        raise ValueError(
            "The policy tables of these runs cannot be read. Run them again."
        ) from error

    total_a = _total(left["a"]) if additive else None
    total_b = _total(right["b"]) if additive else None
    if total_a is not None and total_b is not None and not math.isfinite(total_b - total_a):
        raise ValueError("The amounts of this measure are too large to compare. Choose another.")
    # Retain both keys until after classifying entries and exits. A null amount alone
    # cannot tell us whether the policy was absent.
    joined = left.join(right, on="id", how="full", coalesce=False)
    entry, exit_ = pl.col("id").is_null(), pl.col("id_right").is_null()
    delta = pl.col("b") - pl.col("a")
    if additive:
        delta = pl.when(entry).then(pl.col("b")).when(exit_).then(-pl.col("a")).otherwise(delta)
    ranked = joined.with_columns(delta.alias("diff"))
    if ranked["diff"].is_infinite().any():
        raise ValueError("The amounts of this measure are too large to compare. Choose another.")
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
