"""Compose a run folder from a workspace run file and the studio's edits.

The composed `run.json` is an ordinary run file of the version its base file has. Between
reading and writing, settings are keyed by the engine's internal (version 1) names, so the
screens and this module never meet two spellings. Edited tables are written as new files
and replace their logical names under `Inputs.Replace`, settings are written as run-file
keys, and every relative path is made absolute so the run does not depend on where its file
lives. `changes.json` lists every difference from the base run file for the audit trail.
"""

import copy
import json
import math
from pathlib import Path
from typing import Any

import polars as pl
from pydantic import BaseModel, ConfigDict, Field

from avk.api import (
    InputError,
    RunFileContent,
    describe_run,
    identifier_column,
    read_input,
    read_run_file_content,
    spell_run_file,
)
from avk.ui.studio.store import Store, write_json

MANAGED = frozenset(
    {"Version", "Output_path", "Inputs", "root_folder", "Stream_Parquet_Path", "Scope_Digest"}
)
NAMED = 5  # identifiers listed in a message
PATH_SUFFIXES = (".csv", ".parquet", ".yaml", ".yml", ".json", ".txt")


class TableEdit(BaseModel):
    """A complete replacement table: column names and rows of values."""

    model_config = ConfigDict(extra="forbid")
    columns: list[str]
    rows: list[list[Any]]


class Setup(BaseModel):
    """What the studio changes around one workspace run file."""

    model_config = ConfigDict(extra="forbid")
    workspace: str
    run_file: str
    label: str = ""
    settings: dict[str, Any] = Field(default_factory=dict)
    parameters: dict[str, dict[str, float]] = Field(default_factory=dict)
    tables: dict[str, TableEdit] = Field(default_factory=dict)
    files: dict[str, TableEdit] = Field(default_factory=dict)
    policies: list[str] | None = None


class ComposeError(ValueError):
    """A setup that cannot become a run file."""


def base_path(store: Store, setup: Setup) -> Path:
    workspace = store.workspace(setup.workspace)
    folder = workspace.path().resolve()
    path = (folder / setup.run_file).resolve()
    if folder not in path.parents or not path.is_file():
        raise ComposeError(f"{setup.run_file} is not a run file of {workspace.name}.")
    return path


def _absolutize(node: Any, base: Path) -> Any:
    """Relative file paths anywhere in the run file become absolute (against its folder)."""
    if isinstance(node, dict):
        return {
            key: value if key == "Output_path" else _absolutize(value, base)
            for key, value in node.items()
        }
    if isinstance(node, list):
        return [_absolutize(value, base) for value in node]
    if isinstance(node, str) and node.lower().endswith(PATH_SUFFIXES):
        candidate = Path(node)
        if not candidate.is_absolute() and (base / candidate).exists():
            return str((base / candidate).resolve())
    return node


def _replace_strings(node: Any, old: str, new: str) -> Any:
    if isinstance(node, dict):
        return {key: _replace_strings(value, old, new) for key, value in node.items()}
    if isinstance(node, list):
        return [_replace_strings(value, old, new) for value in node]
    if isinstance(node, str) and Path(node) == Path(old):
        return new
    return node


def frame_from_edit(edit: TableEdit, like: pl.DataFrame | None, label: str) -> pl.DataFrame:
    """The edited rows as a frame with the original column types wherever they exist."""
    if len(set(edit.columns)) != len(edit.columns) or not edit.columns:
        raise ComposeError(f"{label}: column names must be nonempty and unique")
    width = len(edit.columns)
    for number, row in enumerate(edit.rows, 1):
        if len(row) != width:
            raise ComposeError(f"{label}: row {number} has {len(row)} values, not {width}")
    columns: dict[str, pl.Series] = {}
    for index, name in enumerate(edit.columns):
        values = [None if row[index] == "" else row[index] for row in edit.rows]
        dtype = like.schema.get(name) if like is not None else None
        if dtype is not None and dtype.is_numeric():
            converted: list[float | None] = []
            for number, value in enumerate(values, 1):
                if value is None:
                    converted.append(None)
                    continue
                try:
                    number_value = float(value)
                except (TypeError, ValueError) as exc:
                    raise ComposeError(
                        f"{label}: column {name!r} row {number}: {value!r} is not a number"
                    ) from exc
                if not math.isfinite(number_value):
                    raise ComposeError(f"{label}: column {name!r} row {number} is not finite")
                converted.append(number_value)
            series = pl.Series(name, converted, dtype=pl.Float64)
            if dtype.is_integer() and all(v is None or float(v).is_integer() for v in converted):
                series = series.cast(dtype)
            columns[name] = series
        elif dtype is not None:
            typed = pl.Series(
                name, [None if value is None else str(value) for value in values], dtype=pl.String
            )
            if dtype == pl.Date:
                columns[name] = typed.str.to_date(strict=False)
            elif isinstance(dtype, pl.Datetime):
                columns[name] = typed.str.to_datetime(strict=False).cast(dtype)
            else:
                columns[name] = typed.cast(dtype, strict=False)
            # A value the column's type cannot hold is an error, never a silent blank.
            lost = (columns[name].is_null() & typed.is_not_null()).arg_max()
            if columns[name].null_count() > typed.null_count() and lost is not None:
                raise ComposeError(
                    f"{label}: column {name!r} row {lost + 1}: {typed[lost]!r} is not a "
                    f"{str(dtype).lower()}"
                )
        else:
            columns[name] = pl.Series(name, values, strict=False)
    return pl.DataFrame(columns)


def _write(frame: pl.DataFrame, path: Path, source: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if source == "parquet":
        frame.write_parquet(path)
    else:
        frame.write_csv(path)


def _cell_changes(before: pl.DataFrame, after: pl.DataFrame) -> str:
    if before.columns != after.columns or before.height != after.height:
        return (
            f"{before.height} x {before.width} -> {after.height} x {after.width} "
            "(shape or columns changed)"
        )
    changed = 0
    for name in before.columns:
        left, right = before[name], after[name]
        if left.dtype.is_numeric() and right.dtype.is_numeric():
            differs = (left.cast(pl.Float64) != right.cast(pl.Float64)).fill_null(
                left.is_null() != right.is_null()
            )
        else:
            differs = (left.cast(pl.String) != right.cast(pl.String)).fill_null(
                left.is_null() != right.is_null()
            )
        changed += int(differs.sum())
    return f"{changed} of {before.height * before.width} cells changed"


def internal_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Changed settings under the internal names, whichever version's spelling they use."""
    result: dict[str, Any] = {}
    for key, value in settings.items():
        name = RunFileContent.name_of(key)
        if name in result and result[name] != value:
            raise ComposeError(f"{key} and {name} are the same setting. Give it once.")
        if name in MANAGED:
            raise ComposeError(f"The studio sets {key} itself. Leave it out.")
        result[name] = value
    return result


def valuation_basis(config: Path, output: Path) -> dict[str, Any]:
    """The run file at `config` as a plain Valuation of the same inputs, for an audit
    workbook of a run type the workbook does not cover."""
    content = read_run_file_content(config)
    data = copy.deepcopy(content.settings)
    data["Run_Type"] = "Valuation"
    for key in (
        "IFRS17",
        "Stress_Set",
        "Cases",
        "Scenario_Summary",
        "Technical_Provisions",
        "Scope_Digest",
    ):
        data.pop(key, None)
    data["Output_path"] = str(output)
    return spell_run_file(data, content.version)


def _short(value: Any) -> str:
    text = json.dumps(value, default=str)
    return text if len(text) <= 80 else text[:77] + "..."


def compose(
    store: Store, setup: Setup, run_dir: Path
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Write `run.json`, `setup.json` and `changes.json` into `run_dir`; return the run
    file's settings under the internal names and the list of changes."""
    path = base_path(store, setup)
    content = read_run_file_content(path)
    data: dict[str, Any] = _absolutize(copy.deepcopy(content.settings), path.parent)
    data.pop("Scope_Digest", None)  # a pin of the base file does not cover an edited copy
    changes: list[dict[str, str]] = []
    for key, value in internal_settings(setup.settings).items():
        before = data.get(key)
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
        if before != value:
            changes.append(
                {"kind": "setting", "name": key, "detail": f"{_short(before)} -> {_short(value)}"}
            )
    try:
        description = describe_run(path)
    except Exception as exc:  # an unreadable base still reports a readable message
        raise ComposeError(f"{setup.run_file}: {exc}") from exc
    locations = {info.name: info for info in description.inputs}
    inputs = data.get("Inputs") or {}
    replace = dict(inputs.get("Replace") or {})
    folder = run_dir / "inputs"

    def location_of(name: str) -> Any:
        if name not in locations:
            raise ComposeError(f"{setup.run_file} has no input named {name}.")
        return locations[name]

    def install(name: str, frame: pl.DataFrame) -> None:
        info = location_of(name)
        source = "parquet" if info.source == "parquet" else "csv"
        target = folder / f"{name}.{source}"
        _write(frame, target, source)
        entry: dict[str, Any] = {"Path": str(target)}
        if source == "parquet":
            entry["Source"] = "parquet"
        if info.format:
            entry["Format"] = info.format
        replace[name] = entry

    edited: dict[str, pl.DataFrame] = {}
    for name, edit in setup.tables.items():
        location_of(name)
        try:
            stored = read_input(path, name)
        except InputError as exc:
            raise ComposeError(str(exc)) from exc
        frame = frame_from_edit(edit, stored, name)
        edited[name] = frame
        changes.append({"kind": "table", "name": name, "detail": _cell_changes(stored, frame)})

    if setup.parameters:
        if "product_parameters" in edited:
            frame = edited["product_parameters"]
        else:
            frame = read_input(path, "product_parameters")
        for column, values in setup.parameters.items():
            for name, value in values.items():
                if not math.isfinite(value):
                    raise ComposeError(f"{column}.{name} must be finite")
                mask = (pl.col("product") == column) & (pl.col("parameter") == name)
                existing = frame.filter(mask)
                before = existing["value"][0] if existing.height else None
                if existing.height:
                    frame = frame.with_columns(
                        pl.when(mask)
                        .then(pl.lit(float(value)))
                        .otherwise(pl.col("value"))
                        .alias("value")
                    )
                else:
                    frame = pl.concat(
                        [
                            frame,
                            pl.DataFrame(
                                {"product": [column], "parameter": [name], "value": [float(value)]},
                                schema=frame.schema,
                            ),
                        ]
                    )
                if before is None or float(before) != float(value):
                    changes.append(
                        {
                            "kind": "parameter",
                            "name": f"{column}.{name}",
                            "detail": f"{before} -> {value!r}",
                        }
                    )
        edited["product_parameters"] = frame

    if setup.policies is not None:
        wanted = [str(policy) for policy in setup.policies]
        if not wanted:
            raise ComposeError("Choose at least one policy, or value the whole book.")
        subset = 0
        missing = set(wanted)
        for info in description.inputs:
            if info.category != "Model points" or not info.products:
                continue
            held = edited.get(info.name)
            frame = held if held is not None else read_input(path, info.name)
            policy_key = identifier_column(frame.columns)
            if policy_key is None:
                continue
            before_rows = frame.height
            # Identifiers are text: policy 0001 is not policy 1.
            frame = frame.filter(pl.col(policy_key).cast(pl.String).is_in(wanted))
            edited[info.name] = frame
            if info.name.startswith("policies_"):
                subset = max(subset, frame.height)
                missing.difference_update(frame[policy_key].cast(pl.String))
            changes.append(
                {
                    "kind": "policies",
                    "name": info.name,
                    "detail": f"{frame.height} of {before_rows} rows (selected policies)",
                }
            )
        if subset == 0:
            raise ComposeError("None of the selected policies is in the policy data of the run.")
        if missing:
            absent = [policy for policy in dict.fromkeys(wanted) if policy in missing]
            named = ", ".join(absent[:NAMED])
            more = f" and {len(absent) - NAMED} more" if len(absent) > NAMED else ""
            changes.append(
                {
                    "kind": "policies",
                    "name": "not found",
                    "detail": f"{len(absent)} selected policies are not in the book: {named}{more}",
                }
            )

    for name, frame in edited.items():
        install(name, frame)

    for source, edit in setup.files.items():
        target = folder / "files" / Path(source).name
        like: pl.DataFrame | None
        try:
            like = pl.read_csv(source, infer_schema_length=None)
        except (OSError, pl.exceptions.PolarsError):
            like = None
        frame = frame_from_edit(edit, like, Path(source).name)
        _write(frame, target, "csv")
        data = _replace_strings(data, source, str(target))
        changes.append(
            {
                "kind": "file",
                "name": Path(source).name,
                "detail": _cell_changes(like, frame) if like is not None else "replaced",
            }
        )

    if replace:
        inputs = {**inputs, "Replace": replace}
        data["Inputs"] = inputs
    data["Output_path"] = str(run_dir / "output")
    write_json(run_dir / "run.json", spell_run_file(data, content.version))
    write_json(run_dir / "setup.json", setup.model_dump())
    write_json(run_dir / "changes.json", changes)
    return data, changes
