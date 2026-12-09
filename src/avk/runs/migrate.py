"""Migrate a run file between versions into a separate file, without changing any setting.

The source is read and validated first; the migrated text is parsed back and must normalize
to the same settings, with every run-folder-relative path naming the same file, before
anything is written. Any ambiguity raises `ConfigError` and writes nothing.
"""

import csv
import json
import os
import re
import tempfile
import warnings
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]
from pydantic import ValidationError

from avk.runs.config import RunConfig, load_run_config
from avk.runs.run_file import (
    CURRENT_VERSION,
    RETIRED,
    VERSION_KEY,
    VERSIONS,
    describe_errors,
    normalize,
    parse_text,
    path_sites,
    read_run_file,
    rebase_path,
    resolve_path,
    set_site,
    site_name,
    stress_sites,
    v2_key,
)
from avk.runtime.errors import ConfigError

_RETIRED_KEYS = {"Stream_Parquet_Path", "stream_parquet_path"}
_OVERRIDE_COLUMNS = {"Tables", "Curves", "Policy_Data"}
_TOP_KEY = re.compile(r"""^(?P<q>["']?)(?P<key>[A-Za-z_][A-Za-z0-9_]*)(?P=q)[ \t]*:(?=[ \t]|$)""")


@dataclass(frozen=True)
class RunFileMigration:
    """What a migration changed (or, for a dry run, would change)."""

    source: Path
    destination: Path
    from_version: int
    to_version: int
    renamed: tuple[tuple[str, str], ...]
    removed: tuple[str, ...]
    rebased: tuple[tuple[str, str, str], ...]  # (setting, old value, new value)
    layout_kept: bool | None  # YAML: comments and layout kept; None for JSON
    text: str
    written: bool

    def lines(self) -> list[str]:
        result = [
            f"Run file version {self.from_version} -> {self.to_version}: "
            f"{self.source} -> {self.destination}"
        ]
        result += [f"  rename {old} -> {new}" for old, new in self.renamed]
        result += [f"  remove {key}: {RETIRED['Stream_Parquet_Path']}" for key in self.removed]
        result += [f"  rebase {name}: {old} -> {new}" for name, old, new in self.rebased]
        if not (self.renamed or self.removed or self.rebased):
            result.append("  no key or path changes")
        if self.layout_kept is True:
            result.append("  YAML comments and layout kept")
        elif self.layout_kept is False:
            result.append("  YAML rewritten: comments and layout are not carried over")
        result.append("  settings verified identical")
        result.append(f"Wrote {self.destination}" if self.written else "Dry run: nothing written")
        return result


def resolved_settings(config: RunConfig, folder: Path) -> dict[str, Any]:
    """Validated settings with every run-folder-relative file made absolute against `folder`."""
    data = config.model_dump(mode="json", by_alias=True)
    for where, value, kind in list(path_sites(data)):
        if kind != "opaque":
            set_site(data, where, resolve_path(value, folder))
    return data


def run_file_settings(path: str | Path) -> dict[str, Any]:
    """The validated settings of a run file of either version, keyed by the internal (version
    1) names, with every file it names resolved against its folder: two run files that return
    equal mappings run identically from the same working directory and root."""
    config = load_run_config(path)
    assert config._path is not None
    return resolved_settings(config, config._path.parent)


def _validate(data: Any, path: Path, renames: list[tuple[str, str]]) -> tuple[RunConfig, int, Any]:
    """Validate parsed run-file content as `load_run_config` does; also return its normalized
    mapping."""
    version = 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)  # a migration reports removals
            canonical, version = normalize(data, RunConfig, renames)
        config = RunConfig.model_validate(canonical)
    except ValidationError as exc:
        raise ConfigError(
            f"{path}: invalid run configuration: {describe_errors(exc, version)}"
        ) from exc
    except ValueError as exc:
        raise ConfigError(f"{path}: invalid run configuration: {exc}") from exc
    config._path = path
    return config, version, canonical


def _guard(source: Path, destination: Path, force: bool) -> None:
    if (source.suffix.lower() == ".json") != (destination.suffix.lower() == ".json"):
        raise ConfigError(
            f"{destination}: keep the source format; a JSON run file migrates to a .json file "
            "and a YAML run file to a YAML file"
        )
    if destination == source or (destination.exists() and os.path.samefile(source, destination)):
        raise ConfigError(f"{destination}: a migration never replaces its source; name a new file")
    if destination.is_dir():
        raise ConfigError(f"{destination}: is a folder; name the destination file")
    if destination.exists() and not force:
        raise ConfigError(f"{destination}: already exists; pass --force to replace it")


def _inner_paths(kind: str, path: Path) -> list[str]:
    """Relative paths inside a file the run file names; they resolve against the run folder."""
    try:
        if kind == "stress_file":
            raw = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
            return [
                f"{site_name(where)} = {value} in {path}"
                for where, value, _ in stress_sites((), raw)
                if not Path(value).is_absolute()
            ]
        found = []
        with path.open(encoding="utf-8-sig", newline="") as handle:
            for line, row in enumerate(csv.DictReader(handle), start=2):
                for column, value in row.items():
                    parts = (column or "").split(".")
                    if (
                        len(parts) == 3
                        and parts[0] == "Overrides"
                        and parts[1] in _OVERRIDE_COLUMNS
                        and isinstance(value, str)
                        and value.strip()
                        and not Path(value.strip()).is_absolute()
                    ):
                        found.append(f"{column} = {value.strip()} on line {line} of {path}")
        return found
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return [f"{path} cannot be read to check its paths ({type(exc).__name__})"]


def _relocate(
    body: dict[str, Any], old: Path, new: Path, destination: Path
) -> list[tuple[str, str, str]]:
    rebased, problems = [], []
    for where, value, kind in list(path_sites(body)):
        if kind == "opaque":
            if not Path(value).is_absolute():
                problems.append(
                    f"{site_name(where)} = {value} (a setting of a scenario generator this "
                    "release cannot tell is a file name)"
                )
            continue
        if kind in ("stress_file", "cases_csv"):
            problems += _inner_paths(kind, Path(resolve_path(value, old)))
        moved = rebase_path(value, old, new)
        if moved != value:
            set_site(body, where, moved)
            rebased.append((site_name(where), value, moved))
    if problems:
        raise ConfigError(
            f"{destination}: a run file in {new} would read different files: "
            + "; ".join(problems)
            + f". Migrate into {old}, or make those paths absolute first."
        )
    return rebased


def _single_line(lines: list[str], index: int) -> bool:
    value = lines[index].split(":", 1)[1].split(" #", 1)[0].strip()
    if not value or value[0] in "|>&*!":
        return False
    for line in lines[index + 1 :]:
        if line.strip() and not line.lstrip().startswith("#"):
            return line[0] not in " \t"
    return True


def _replace_scalar(text: str, old: str, new: str) -> str:
    if any(character in new for character in "'\"\\#"):
        return text
    pattern = re.compile(
        r"(?P<pre>:[ \t]+|-[ \t]+|[\[,{][ \t]*)(?P<q>[\"']?)"
        + re.escape(old)
        + r"(?P=q)(?=[ \t]*(?:#.*)?$|[ \t]*[,\]}])",
        re.MULTILINE,
    )
    return pattern.sub(lambda match: f"{match['pre']}{match['q']}{new}{match['q']}", text)


def _edit_yaml(
    text: str,
    keys: dict[str, str | None],
    version_line: str | None,
    rebased: list[tuple[str, str, str]],
) -> str | None:
    """Rename or drop top-level keys and replace rebased values in the text itself, keeping
    comments and layout; `None` when the text has no simple block layout to edit."""
    lines = text.splitlines(keepends=True)
    result = []
    for index, line in enumerate(lines):
        match = _TOP_KEY.match(line)
        if match:
            if version_line is not None:
                result.append(version_line + "\n")
                version_line = None
            key = match["key"]
            if key in keys:
                target = keys[key]
                if target is None:
                    if not _single_line(lines, index):
                        return None
                    continue
                line = line[: match.start("key")] + target + line[match.end("key") :]
        result.append(line)
    if version_line is not None:
        return None
    edited = "".join(result)
    for _, old, new in rebased:
        edited = _replace_scalar(edited, old, new)
    return edited


def migrate_run_file(
    source: str | Path,
    destination: str | Path,
    *,
    to_version: int = CURRENT_VERSION,
    dry_run: bool = False,
    force: bool = False,
) -> RunFileMigration:
    """Write `source` as a run file of `to_version` at `destination`, never over the source.

    Keys are respelled for the target version, the retired `Stream_Parquet_Path` is dropped and,
    when the destination is in another folder, every path relative to the run file's folder is
    rewritten to name the same file. JSON stays JSON and YAML stays YAML. A relative destination
    is relative to the working directory. `dry_run` checks everything and writes nothing.
    """
    if type(to_version) is not int or to_version not in VERSIONS:
        raise ConfigError(f"Cannot migrate to run-file version {to_version!r}: use 1 or 2")
    source = Path(source).resolve()
    destination = Path(destination).resolve()
    _guard(source, destination, force)
    data, text = read_run_file(source)
    renames: list[tuple[str, str]] = []
    config, version, normalized = _validate(data, source, renames)
    assert isinstance(data, dict)
    internal = {}
    for name, info in RunConfig.model_fields.items():
        key = info.alias or name
        internal.update({name: key, key: key, v2_key(key): key})
    # Respell the top-level keys in the source's order; validation proved them unambiguous.
    body: dict[str, Any] = {VERSION_KEY: 2} if to_version == 2 else {}
    renamed: list[tuple[str, str]] = []
    removed: list[str] = []
    keys: dict[str, str | None] = {}
    for key in data:
        if key == VERSION_KEY:
            if to_version == 1 or version != 2:
                keys[key] = None
            continue
        if key in _RETIRED_KEYS:
            removed.append(key)
            keys[key] = None
            continue
        target = v2_key(internal[key]) if to_version == 2 else internal[key]
        body[target] = deepcopy(normalized[internal[key]])
        if key != target:
            renamed.append((key, target))
            keys[key] = target
    renamed += [(old, new) for old, new in renames if "." in old]
    old_folder, new_folder = source.parent, destination.parent
    rebased = (
        []
        if os.path.normcase(old_folder) == os.path.normcase(new_folder)
        else _relocate(body, old_folder, new_folder, destination)
    )
    layout_kept: bool | None = None
    if destination.suffix.lower() == ".json":
        output = json.dumps(body, indent=2, ensure_ascii=False) + "\n"
    else:
        version_line = "Version: 2" if to_version == 2 and version != 2 else None
        edited = _edit_yaml(text, keys, version_line, rebased)
        layout_kept = edited is not None and _parses(edited, destination) == body
        output = (
            edited
            if layout_kept and edited is not None
            else yaml.safe_dump(body, sort_keys=False, allow_unicode=True, default_flow_style=False)
        )
    # Prove the new file before writing it: same version, same settings, same files.
    migrated, written_version, _ = _validate(_parses(output, destination), destination, [])
    if written_version != to_version or resolved_settings(
        migrated, new_folder
    ) != resolved_settings(config, old_folder):
        raise ConfigError(f"{source}: migration would change a setting; nothing written")
    if not dry_run:
        _write(source, destination, output, force)
    return RunFileMigration(
        source,
        destination,
        version,
        to_version,
        tuple(renamed),
        tuple(removed),
        tuple(rebased),
        layout_kept,
        output,
        not dry_run,
    )


def _parses(text: str, path: Path) -> Any:
    try:
        return parse_text(text, path)
    except (ValueError, yaml.YAMLError):
        return None


def _write(source: Path, destination: Path, output: str, force: bool) -> None:
    newline = "\r\n" if b"\r\n" in source.read_bytes() else "\n"
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(
        dir=destination.parent, prefix=f".{destination.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline=newline) as stream:
            stream.write(output)
        if destination.exists() and not force:
            raise ConfigError(f"{destination}: already exists; pass --force to replace it")
        os.replace(temporary, destination)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
