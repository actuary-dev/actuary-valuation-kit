"""Verify P6b saved outputs against a snapshot made before regeneration."""

import argparse
import json
from pathlib import Path

import numpy as np
import polars as pl

PRODUCT = "UNIT_LINKED"
MODES = ("valuation", "capital", "measurement", "rollforward")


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


def compare_table(before: Path, after: Path) -> tuple[int, int]:
    old, new = pl.read_parquet(before), pl.read_parquet(after)
    if old.height != new.height:
        raise ValueError(f"{after}: row count changed from {old.height} to {new.height}")
    if old.columns != [c for c in new.columns if c in old.schema]:
        raise ValueError(f"{after}: old columns were reordered or removed")
    changed = [c for c in old.columns if not same_bits(old[c], new[c])]
    if changed:
        raise ValueError(f"{after}: pre-existing columns changed: {changed}")
    added = [c for c in new.columns if c not in old.schema]
    nonzero = [
        c
        for c in added
        if not new[c].dtype.is_numeric() or new[c].null_count() or not (new[c] == 0).all()
    ]
    if nonzero:
        raise ValueError(f"{after}: new columns are not all exactly zero: {nonzero}")
    return old.width, len(added)


def inventory(root: Path) -> set[Path]:
    return {path.relative_to(root) for path in root.rglob("*") if path.is_file()}


def manifest(root: Path) -> dict:
    return json.loads((root / "MANIFEST.json").read_text(encoding="utf-8"))


def compare_saved(before: Path, after: Path) -> None:
    paths = inventory(before)
    updated = inventory(after)
    if paths != updated:
        raise ValueError(f"Saved-file inventory changed: {sorted(paths ^ updated)}")
    old_manifest, new_manifest = manifest(before), manifest(after)
    old_entries, new_entries = old_manifest.pop("files"), new_manifest.pop("files")
    if old_manifest != new_manifest or old_entries.keys() != new_entries.keys():
        raise ValueError("Manifest metadata or table inventory changed")

    other = [path for path in paths if PRODUCT not in path.parts and path.name != "MANIFEST.json"]
    changed = [
        path
        for path in sorted(other)
        if (before / path).read_bytes() != (after / path).read_bytes()
        or old_entries.get(path.as_posix()) != new_entries.get(path.as_posix())
    ]
    if changed:
        raise ValueError(f"Other saved files or manifest entries changed: {changed}")
    print(f"Other products: {len(other)} byte-identical files and unchanged manifest entries")

    for mode in MODES:
        tables = sorted(p for p in paths if PRODUCT in p.parts and mode in p.parts)
        if not tables:
            raise ValueError(f"No UNIT_LINKED tables for {mode}")
        old_columns, new_columns = 0, 0
        for path in tables:
            old, added = compare_table(before / path, after / path)
            old_entry, new_entry = old_entries[path.as_posix()], new_entries[path.as_posix()]
            if old_entry["rows"] != new_entry["rows"] or any(
                new_entry["classes"].get(c) != kind for c, kind in old_entry["classes"].items()
            ):
                raise ValueError(f"{path}: old manifest rows or column classes changed")
            old_columns += old
            new_columns += added
        print(
            f"{mode}: {len(tables)} tables; {old_columns} existing columns bit-identical; "
            f"{new_columns} new columns exactly zero"
        )


def compare_grids(before: Path, after: Path) -> None:
    old = json.loads(before.read_text(encoding="utf-8"))
    new = json.loads(after.read_text(encoding="utf-8"))
    changed = [label for label, digest in old.items() if new.get(label) != digest]
    if changed:
        raise ValueError(f"Pre-existing diagnostic column hashes changed: {changed}")
    print(f"Diagnostic grids: {len(old)} existing column hashes matched across all bases")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="pre-P6b saved demo root")
    parser.add_argument("after", type=Path, help="regenerated saved demo root")
    parser.add_argument("--grids", nargs=2, type=Path, metavar=("BEFORE_JSON", "AFTER_JSON"))
    args = parser.parse_args()
    compare_saved(args.before, args.after)
    if args.grids:
        compare_grids(*args.grids)


if __name__ == "__main__":
    main()
