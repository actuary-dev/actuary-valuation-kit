"""Verify the saved results after the IFRS 17 book-ratio fix against a snapshot made before.

Only the per-policy ratio columns of the IFRS 17 measurement and roll-forward aggregate
tables (and their opening and prior-assumption snapshots) may move. Every other saved
file, column and manifest entry must be byte-identical. Prints the largest change per
file and column.

    python scripts/compare_known_faults_saved.py BEFORE_SNAPSHOT tests/saved/demo
"""

import argparse
import json
from pathlib import Path

import numpy as np
import polars as pl

RATIOS = (
    "cashflows_gross_reserve_pp_reserving",
    "cashflows_net_reserve_pp_reserving",
    "MCEV_bel_pp_BE",
    "MCEV_ifrs_bel_pp_BE",
    # PARTICIPATING
    "cashflows_liability_pp_reserving",
    "cashflows_res_raw_pp_reserving",
    "cashflows_reserve_pp_reserving",
    "cashflows_capital_pp_BE",
    "cashflows_liability_pp_BE",
    "cashflows_liability_pp_MC",
    "cashflows_rsm_pp_BE",
)
MODES = ("measurement", "rollforward")


def same_bits(before: pl.Series, after: pl.Series) -> bool:
    """Compare float payloads and signed zeros, and check null placement and types."""
    if before.dtype != after.dtype:
        return False
    if before.dtype.is_float():
        if not before.is_null().equals(after.is_null()):
            return False
        return np.array_equal(
            before.drop_nulls().to_numpy().view(np.uint8),
            after.drop_nulls().to_numpy().view(np.uint8),
        )
    return before.equals(after)


def may_move(path: Path) -> bool:
    """IFRS 17 aggregate tables, including roll-forward snapshots in subfolders."""
    return (
        len(path.parts) >= 4
        and path.parts[2] in MODES
        and path.name.endswith("_Base_aggregate_output.parquet")
    )


def inventory(root: Path) -> set[Path]:
    return {path.relative_to(root) for path in root.rglob("*") if path.is_file()}


def describe(path: Path, column: str, old: pl.DataFrame, new: pl.DataFrame) -> str:
    before = old[column].cast(pl.Float64).to_numpy()
    after = new[column].cast(pl.Float64).to_numpy()
    finite = np.isfinite(before) & np.isfinite(after)
    change = np.where(finite, np.abs(after - before), 0.0)
    row = int(np.argmax(change))
    with np.errstate(divide="ignore", invalid="ignore"):
        relative = np.where(finite & (before != 0), change / np.abs(before), 0.0)
    became_nan = int(np.count_nonzero(np.isfinite(before) & ~np.isfinite(after)))
    step = int(old["Projection_Step"][row])
    first = old["Projection_Step"].to_list().index(1)
    return (
        f"{path.as_posix()} | {column} | largest change {change[row]:.6f} at step {step} "
        f"({before[row]:.6f} -> {after[row]:.6f}) | largest relative {np.max(relative):.6g} | "
        f"step 1: {before[first]:.6f} -> {after[first]:.6f} | finite -> NaN: {became_nan}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    before, after = args.before, args.after
    paths = inventory(before)
    if paths != inventory(after):
        raise SystemExit(f"Saved-file inventory changed: {sorted(paths ^ inventory(after))}")
    old_manifest = json.loads((before / "MANIFEST.json").read_text(encoding="utf-8"))
    new_manifest = json.loads((after / "MANIFEST.json").read_text(encoding="utf-8"))
    if old_manifest != new_manifest:
        raise SystemExit("MANIFEST.json changed")
    identical, moved = 0, []
    for path in sorted(paths):
        if (before / path).read_bytes() == (after / path).read_bytes():
            identical += 1
            continue
        if not may_move(path):
            raise SystemExit(f"{path}: changed but must be byte-identical")
        old, new = pl.read_parquet(before / path), pl.read_parquet(after / path)
        if old.columns != new.columns or old.height != new.height:
            raise SystemExit(f"{path}: columns or rows changed")
        changed = [c for c in old.columns if not same_bits(old[c], new[c])]
        unexpected = sorted(set(changed) - set(RATIOS))
        if unexpected:
            raise SystemExit(f"{path}: columns other than the ratios changed: {unexpected}")
        moved.extend(describe(path, column, old, new) for column in changed)
    print(f"{identical} files byte-identical; {len(paths) - identical} files changed")
    print("Every other column of the changed files is bit-identical. Moved columns:")
    print("\n".join(moved))


if __name__ == "__main__":
    main()
