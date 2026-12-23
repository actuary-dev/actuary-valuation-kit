"""A run file that names its inputs by content, and the run rebuilt from it elsewhere."""

import json
import math
import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import polars as pl

from avk.inputs.sources import Sources
from avk.outputs.names import with_column_names
from avk.review import verify_pack
from avk.review.finished import PATH, STEP, FinishedRun, file_digest
from avk.runs.config import RunConfig
from avk.runs.run_file import path_sites, resolve_path, set_site
from avk.runtime.errors import AvkError, InputError

RUN_FILE = "run/run-file.json"
INPUTS = "run/inputs.json"


def _key(path: str | Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def input_file(name: str, suffix: str) -> str:
    """Where an input sits beside the rebuilt run file."""
    plain = "".join(c if c.isalnum() or c in "-_." else "_" for c in name.removeprefix("file:"))
    return f"inputs/{plain.removesuffix(suffix)}{suffix}"


def portable_settings(run: FinishedRun) -> tuple[dict[str, Any] | None, str]:
    """The recorded settings with every input named by its place beside the run file, or why
    this run cannot be rebuilt from a pack."""
    config = run.config
    if config is None:
        return None, "The recorded settings cannot be read by this version."
    data = config.model_dump(mode="json", by_alias=True, exclude_none=True)
    if (data.get("Inputs") or {}).get("Connections"):
        return None, "The run reads a database. Export its tables to files to rebuild it."
    places = {
        _key(item.path): input_file(item.name, item.path.suffix.lower())
        for item in run.inputs
        if item.role != "run file"
    }
    if len(set(places.values())) != len(places):
        return None, "Two inputs share one name."
    placed: set[str | None] = set()
    if config.inputs is not None:
        try:
            locations = Sources.resolve(config.inputs, base=run.base).locations
        except (AvkError, OSError):
            return None, "The table list the run used is no longer here to read."
        replace = {}
        for name, location in locations.items():
            place = places.get(_key(location.path)) if location.path else None
            if place is None:
                continue  # declared, but not read by this run
            placed.add(place)
            replace[name] = {"Source": location.source, "Path": place}
            if location.format:
                replace[name]["Format"] = location.format
        data["Inputs"]["Replace"] = replace
        if data["Inputs"].pop("Tables", None) and config.inputs.tables is not None:
            placed.add(places.get(_key(resolve_path(config.inputs.tables, run.base))))
    for where, value, _ in list(path_sites(data)):
        if where[:2] == ("Inputs", "Replace"):
            continue
        place = places.get(_key(resolve_path(value, run.base)))
        if place is None:
            return None, "A setting names a file the run did not record."
        placed.add(place)
        set_site(data, where, place)
    if set(places.values()) - placed:
        return None, "Some input files are named inside other input files."
    data["Output_path"] = "output"
    data.pop("root_folder", None)
    try:
        RunConfig.model_validate(data)
    except ValueError:
        return None, "The rebuilt settings are not valid in this version."
    return data, ""


@dataclass(frozen=True)
class TableReplay:
    """One book-level table of the pack against the same table of the rebuilt run."""

    table: str
    identical: bool
    largest_absolute: float | None
    largest_relative: float | None
    where: str


@dataclass(frozen=True)
class PackReplay:
    """What rebuilding a run from its pack showed."""

    identical: bool
    output: Path
    tables: tuple[TableReplay, ...]
    notes: tuple[str, ...]


def _find(folder: Path, wanted: Mapping[str, str]) -> dict[str, Path]:
    """Files under `folder` by SHA-256, whatever they are called."""
    digests = set(wanted.values())
    found: dict[str, Path] = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file() and len(found) < len(digests):
            digest = file_digest(path)
            if digest in digests:
                found.setdefault(digest, path)
    return found


def _frame(path: Path) -> pl.DataFrame:
    if path.suffix == ".parquet":
        return with_column_names(pl.read_parquet(path))
    return with_column_names(pl.read_csv(path, infer_schema_length=None))


def _compare(name: str, packed: Path, rebuilt: Path) -> TableReplay:
    if not rebuilt.is_file():
        return TableReplay(name, False, None, None, "The rebuilt run did not write this table.")
    if packed.read_bytes() == rebuilt.read_bytes():
        return TableReplay(name, True, 0.0, 0.0, "")
    left, right = _frame(packed), _frame(rebuilt)
    if left.columns != right.columns or left.height != right.height:
        return TableReplay(name, False, None, None, "The rows or columns differ.")
    worst, relative, where = 0.0, 0.0, ""
    for column in left.columns:
        a, b = left[column], right[column]
        if not (a.dtype.is_numeric() and b.dtype.is_numeric()):
            if not a.equals(b, null_equal=True):
                return TableReplay(name, False, None, None, f"{column} differs.")
            continue
        a, b = a.cast(pl.Float64).fill_nan(None), b.cast(pl.Float64).fill_nan(None)
        if not a.is_null().equals(b.is_null()):
            return TableReplay(name, False, None, None, f"{column} is undefined in one run only.")
        gap = (b - a).abs()
        size = float(gap.max() or 0.0)  # type: ignore[arg-type]
        if size > worst:
            row = int(gap.arg_max() or 0)
            step = f", step {left[STEP][row]}" if STEP in left.columns else ""
            path = f", path {left[PATH][row]}" if PATH in left.columns else ""
            worst, where = size, f"{column}{step}{path}"
        scale = pl.DataFrame({"a": a.abs(), "b": b.abs()}).max_horizontal()
        ratio = (gap / scale).fill_nan(0.0).max()
        relative = max(relative, float(ratio or 0.0))  # type: ignore[arg-type]
    return TableReplay(name, worst == 0 and math.isfinite(relative), worst, relative, where)


def replay_review_pack(path: str | Path, inputs: str | Path, out: str | Path) -> PackReplay:
    """Rebuild the run of a pack from the original inputs and compare the book-level tables.

    `inputs` is searched for files by SHA-256. Nothing is written into the pack.
    """
    from avk.runs.registry import run as run_model

    pack, out = Path(path).resolve(), Path(out).resolve()
    digest, _, problems = verify_pack.check(pack)
    if digest is None or problems:
        raise InputError("The pack is not as recorded: " + "; ".join(problems[:5]))
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise InputError(f"{out.name} already holds files. Choose an empty folder.")
    with TemporaryDirectory(prefix="avk-pack-") as temporary:
        if not pack.is_dir():
            import zipfile

            with zipfile.ZipFile(pack) as archive:  # every name was checked above
                archive.extractall(temporary)
            pack = Path(temporary)
        overview = json.loads((pack / "review-pack.json").read_text(encoding="utf-8"))
        if not overview["rebuild"]["possible"]:
            raise InputError(f"This run cannot be rebuilt. {overview['rebuild']['reason']}")
        needed = json.loads((pack / INPUTS).read_text(encoding="utf-8"))
        wanted = {item["place"]: item["sha256"] for item in needed}
        found = _find(Path(inputs), wanted) | _find(pack / "run", wanted)
        missing = [item for item in needed if item["sha256"] not in found]
        if missing:
            raise InputError(
                f"{len(missing)} input(s) were not found in {Path(inputs).name}: "
                + "; ".join(f"{item['name']} (SHA-256 {item['sha256']})" for item in missing)
            )
        out.mkdir(parents=True, exist_ok=True)
        for place, sha256 in wanted.items():
            target = out / place
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(found[sha256], target)
        run_file = out / "run-file.json"
        shutil.copyfile(pack / RUN_FILE, run_file)
        run_model(run_file, root=out)
        rebuilt = FinishedRun(out / "output")
        tables = tuple(
            _compare(name, pack / "tables" / name, out / "output" / name)
            for name in overview["tables"]
        )
        scope = json.loads((pack / "scope.json").read_text(encoding="utf-8"))["runs"][-1]
        packed = {Path(name).with_suffix("").as_posix() for name in overview["tables"]}
        packed |= {item["table"] for item in scope["policy_level_tables"]}
        tables += tuple(
            TableReplay(name, False, None, None, "The packed run does not hold this table.")
            for name in sorted({table.name for table in rebuilt.tables} - packed)
        )
        notes = []
        if scope["engine_version"] != rebuilt.record.get("engine_version"):
            notes.append(
                f"AVK {scope['engine_version']} wrote the pack; "
                f"{rebuilt.record.get('engine_version')} rebuilt it."
            )
        kernels = rebuilt.record.get("kernel_identities") or {}
        for item in scope["products"]:
            if item["kernel_identity"] != kernels.get(item["product"]):
                notes.append(f"The compiled formulas of {item['product']} differ.")
    return PackReplay(all(t.identical for t in tables), out / "output", tables, tuple(notes))
