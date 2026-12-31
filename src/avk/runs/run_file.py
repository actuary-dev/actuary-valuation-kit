"""Run-file versions: reading, version dispatch, the version 2 key map and path sites.

A run file without a `Version` key is version 1 and reads exactly as in 0.1. A file that
declares `Version: 2` spells every key the canonical way. Both normalize to one mapping, keyed
by the internal `RunConfig` aliases, before validation, so both build the same configuration.
"""

import json
import os
import types
import warnings
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Annotated, Any, Union, get_args, get_origin

import yaml  # type: ignore[import-untyped]
from pydantic import BaseModel, ValidationError

from avk.runtime.errors import ConfigError, reader_failure

VERSION_KEY = "Version"
VERSIONS = (1, 2)
CURRENT_VERSION = 2

# The version 1 keys that version 2 spells differently, with the reason. Every other key,
# including every nested key, keeps its version 1 spelling.
RENAMED: dict[str, tuple[str, str]] = {
    "fiscal_start_month": ("Fiscal_Start_Month", "the only lower-case setting"),
    "Products_to_run": ("Products_To_Run", "capitalised like the other keys"),
    "Output_path": ("Output_Path", "capitalised like Path in input locations"),
    "Output_seriatim_cf_flag": (
        "Output_Seriatim_Cashflows",
        "spells out the abbreviation; the value stays 0 or 1",
    ),
    "root_folder": ("Root_Folder", "capitalised like the other keys"),
}
# Keys that no run reads: version 1 ignores them with a warning; version 2 rejects them.
RETIRED: dict[str, str] = {
    "Stream_Parquet_Path": "no run reads Stream_Parquet_Path; delete it",
}
_RETIRED_SPELLINGS = {"Stream_Parquet_Path": "Stream_Parquet_Path", "stream_parquet_path": ""}
# Keys from older drafts, rejected in every version with guidance.
_REJECTED = {
    "Sensitivities_Flag": "use Cases for sensitivity runs",
    "sensitivities_flag": "use Cases for sensitivity runs",
    "data_source": "declare sources under Inputs",
}
# Scenario generator settings that name files, resolved against the run file's folder.
GENERATOR_PATH_SETTINGS: dict[str, tuple[str, ...]] = {
    "DeterministicCurveESG": (),
    "MultiAssetLognormalESG": ("Assets", "Correlations"),
}
_OVERRIDE_SOURCES = ("Tables", "Curves", "Policy_Data")


def v2_key(key: str) -> str:
    """The version 2 spelling of an internal (version 1) key."""
    return RENAMED[key][0] if key in RENAMED else key


def v1_key(key: str) -> str:
    """The internal (version 1) spelling of a version 2 key."""
    for old, (new, _) in RENAMED.items():
        if new == key:
            return old
    return key


# Reading -------------------------------------------------------------------------------


class RepeatedKey(ValueError):
    """A key given twice in one mapping: the parsers would silently keep the last value."""


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise RepeatedKey(f"key {key!r} appears twice in one mapping")
        result[key] = value
    return result


class _Loader(yaml.SafeLoader):  # type: ignore[misc]
    """A safe loader that rejects a key repeated in one mapping (PyYAML keeps the last)."""

    def construct_mapping(self, node: Any, deep: bool = False) -> Any:
        if isinstance(node, yaml.MappingNode):
            seen: set[Any] = set()
            for key_node, _ in node.value:
                if key_node.tag == "tag:yaml.org,2002:merge":
                    continue
                key = self.construct_object(key_node, deep=True)
                try:
                    repeated = key in seen
                    seen.add(key)
                except TypeError:
                    continue
                if repeated:
                    raise RepeatedKey(
                        f"key {key!r} appears twice in one mapping "
                        f"(line {key_node.start_mark.line + 1})"
                    )
        return super().construct_mapping(node, deep=deep)


def parse_text(text: str, path: Path) -> Any:
    """Parse run-file text: JSON for a `.json` file, otherwise YAML."""
    if path.suffix.lower() == ".json":
        return json.loads(text, object_pairs_hook=_pairs)
    return yaml.load(text, Loader=_Loader)  # noqa: S506 - a SafeLoader subclass


def read_run_file(path: Path) -> tuple[Any, str]:
    """The parsed content and text of a run file; a repeated key is an error."""
    try:
        text = path.read_text(encoding="utf-8-sig")
        return parse_text(text, path), text
    except RepeatedKey as exc:
        raise ConfigError(f"{path}: invalid run configuration: {exc}") from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ConfigError(reader_failure("invalid run configuration", path, exc)) from exc


# Version dispatch ----------------------------------------------------------------------


def file_version(data: Mapping[str, Any]) -> int:
    """The declared run-file version; a file without `Version` is version 1."""
    if "version" in data and VERSION_KEY not in data:
        raise ValueError("Unknown run-file key version: the version key is spelled Version")
    if VERSION_KEY not in data:
        return 1
    value = data[VERSION_KEY]
    if type(value) is not int or value not in VERSIONS:
        shown = repr(value) if isinstance(value, (int, float)) else f"a {type(value).__name__}"
        raise ValueError(
            f"Unsupported run-file Version ({shown}): this release reads version 1 "
            "(no Version key) and the integer Version: 2"
        )
    return value


def _models(annotation: Any) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [model for arg in get_args(annotation) for model in _models(arg)]


def _canonical_value(
    value: Any, annotation: Any, version: int, where: str, renames: list[tuple[str, str]]
) -> Any:
    """Canonical nested keys inside the declared models of `annotation`; data is unchanged."""
    if not _models(annotation):
        return value
    origin = get_origin(annotation)
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        if isinstance(value, Mapping):
            return _canonical_model(value, annotation, version, where, renames)
        return value
    if origin is Annotated:
        return _canonical_value(value, get_args(annotation)[0], version, where, renames)
    if origin is Union or origin is types.UnionType:
        for arg in get_args(annotation):
            matches = (
                isinstance(value, Mapping)
                and (_models(arg) == [arg] or get_origin(arg) is dict)
                or isinstance(value, list)
                and get_origin(arg) in (list, tuple)
            )
            if matches and _models(arg):
                return _canonical_value(value, arg, version, where, renames)
        return value
    if origin is dict and isinstance(value, Mapping):
        item = get_args(annotation)[1]
        return {
            key: _canonical_value(entry, item, version, f"{where}{key}.", renames)
            for key, entry in value.items()
        }
    if origin in (list, tuple) and isinstance(value, list):
        item = get_args(annotation)[0]
        return [
            _canonical_value(entry, item, version, f"{where}{index}.", renames)
            for index, entry in enumerate(value)
        ]
    return value


def _canonical_model(
    data: Mapping[str, Any],
    model: type[BaseModel],
    version: int,
    where: str,
    renames: list[tuple[str, str]],
    *,
    top: bool = False,
) -> dict[str, Any]:
    spellings: dict[str, tuple[str, str]] = {}  # accepted spelling -> (field, internal key)
    field_names: dict[str, str] = {}
    for name, info in model.model_fields.items():
        key = info.alias or name
        if version == 1:
            spellings[key] = spellings[name] = (name, key)
        else:
            spellings[v2_key(key) if top else key] = (name, key)
            if name != key:
                field_names[name] = key
    result: dict[str, Any] = {}
    given: dict[str, str] = {}
    for key, value in data.items():
        if key not in spellings:
            if key in field_names:
                raise ValueError(
                    f"{where}{key}: a version 2 file spells this key {field_names[key]}"
                )
            result[key] = value  # unknown: validation reports it
            continue
        name, internal = spellings[key]
        if internal in given:
            raise ValueError(
                f"{where}{given[internal]} and {where}{key} both set one setting; give it once"
            )
        given[internal] = key
        if key != internal:
            renames.append((f"{where}{key}", f"{where}{internal}"))
        result[internal] = _canonical_value(
            value, model.model_fields[name].annotation, version, f"{where}{internal}.", renames
        )
    return result


def normalize(
    data: Any, model: type[BaseModel], renames: list[tuple[str, str]] | None = None
) -> tuple[Any, int]:
    """The internal mapping of a parsed run file of any version, and that version.

    Spellings of one setting given twice, a version 1 key in a version 2 file (or the reverse)
    and an unsupported version raise `ValueError`. `renames` collects nested spellings that
    were made canonical.
    """
    if not isinstance(data, Mapping):
        return data, 1
    renames = [] if renames is None else renames
    version = file_version(data)
    body = {key: value for key, value in data.items() if key != VERSION_KEY}
    for key, guidance in _REJECTED.items():
        if key in body:
            raise ValueError(f"Unknown run-file key {key}. Delete it and {guidance}.")
    for key, internal in _RETIRED_SPELLINGS.items():
        if key not in body:
            continue
        if version != 1:
            raise ValueError(f"{key} is retired: {RETIRED['Stream_Parquet_Path']}")
        del body[key]
        warnings.warn(
            f"Run-file key {internal or key} is ignored: {RETIRED['Stream_Parquet_Path']}",
            FutureWarning,
            stacklevel=3,
        )
    for old, (new, _) in RENAMED.items():
        theirs, ours = (new, old) if version == 1 else (old, new)
        if theirs not in body:
            continue
        other = "Version: 2" if version == 1 else "version 1"
        hint = f"a version {version} file spells it {ours}"
        if ours in body:
            relation = "the same" if body[ours] == body[theirs] else "a different"
            raise ValueError(
                f"{theirs} is a {other} key and {ours} gives {relation} value: {hint}; give it once"
            )
        if version == 1:
            raise ValueError(f"{theirs} is a version 2 key: declare Version: 2 or spell it {old}")
        raise ValueError(f"{theirs} is a version 1 key: {hint}")
    return _canonical_model(body, model, version, "", renames, top=True), version


def describe_errors(exc: ValidationError, version: int) -> str:
    """Validation errors in the file's own spelling; version 1 text is unchanged."""
    if version == 1:
        return str(exc)
    parts = []
    for error in exc.errors(include_input=False, include_url=False):
        loc = [str(part) for part in error["loc"]]
        if loc:
            loc[0] = v2_key(loc[0])
        parts.append(f"{'.'.join(loc) or 'run file'}: {error['msg']}")
    return f"{len(parts)} validation error{'s' if len(parts) != 1 else ''}: " + "; ".join(parts)


def lenient_setting(data: Mapping[str, Any], key: str) -> Any:
    """A raw top-level setting under any accepted spelling, for evidence before validation."""
    for spelling in (key, key.lower(), v2_key(key)):
        if spelling in data:
            return data[spelling]
    return None


# Paths ---------------------------------------------------------------------------------

# A site is (keys into the mapping, value, kind). Kinds: "path" is a file resolved against
# the run file's folder; "stress_file" and "cases_csv" are such files that hold further
# paths resolved against the run file's folder; "opaque" is a setting that may be a path.
Site = tuple[tuple[str | int, ...], str, str]


def _location(where: tuple[str | int, ...], source: Any) -> Iterator[Site]:
    if isinstance(source, str):
        yield where, source, "path"
    elif isinstance(source, Mapping):
        for key in ("Path", "path"):
            if isinstance(source.get(key), str):
                yield (*where, key), source[key], "path"


def _overrides(where: tuple[str | int, ...], overrides: Any) -> Iterator[Site]:
    if isinstance(overrides, Mapping):
        for key in _OVERRIDE_SOURCES:
            sources = overrides.get(key)
            if isinstance(sources, Mapping):
                for name, source in sources.items():
                    yield from _location((*where, key, name), source)


def stress_sites(where: tuple[str | int, ...], raw: Any) -> Iterator[Site]:
    """Paths in a stress set given as a file name or inline mapping."""
    if isinstance(raw, str):
        yield where, raw, "stress_file"
        return
    if not isinstance(raw, Mapping):
        return
    cases = raw.get("Cases")
    if isinstance(cases, Mapping) and isinstance(cases.get("CSV"), str):
        yield (*where, "Cases", "CSV"), cases["CSV"], "path"
    elif isinstance(cases, list):
        for index, case in enumerate(cases):
            if isinstance(case, Mapping):
                yield from _overrides((*where, "Cases", index, "Overrides"), case.get("Overrides"))
    correlation = raw.get("Correlation")
    if isinstance(correlation, str):
        yield (*where, "Correlation"), correlation, "path"
    elif (
        isinstance(correlation, Mapping)
        and set(correlation) == {"CSV", "Format"}
        and isinstance(correlation["CSV"], str)
    ):
        yield (*where, "Correlation", "CSV"), correlation["CSV"], "path"


def path_sites(data: Mapping[str, Any]) -> Iterator[Site]:
    """Every setting of a run file that names a file relative to the run file's folder.

    `Output_path` and `root_folder` are not among them: they resolve against `--root`,
    `root_folder` or the working directory.
    """
    inputs = data.get("Inputs")
    if isinstance(inputs, Mapping):
        if isinstance(inputs.get("Tables"), str):
            yield ("Inputs", "Tables"), inputs["Tables"], "path"
        replace = inputs.get("Replace")
        if isinstance(replace, Mapping):
            for name, source in replace.items():
                yield from _location(("Inputs", "Replace", name), source)
        scenarios = inputs.get("Scenarios")
        if isinstance(scenarios, Mapping):
            yield from _location(("Inputs", "Scenarios"), scenarios)
            settings = scenarios.get("Settings")
            if isinstance(settings, Mapping):
                source = scenarios.get("Source", "csv")
                generator = scenarios.get("Generator") if source == "generator" else None
                known = () if generator is None else GENERATOR_PATH_SETTINGS.get(generator)
                for key, value in settings.items():
                    if not isinstance(value, str):
                        continue
                    if known is None:
                        yield ("Inputs", "Scenarios", "Settings", key), value, "opaque"
                    elif key in known:
                        yield ("Inputs", "Scenarios", "Settings", key), value, "path"
    gaap = data.get("US_GAAP")
    if isinstance(gaap, Mapping):
        for name in ("Opening_Table", "Opening_Folder", "Actuals"):
            if isinstance(gaap.get(name), str):
                yield ("US_GAAP", name), gaap[name], "path"
    annuities = data.get("US_Annuity_Reserves")
    if isinstance(annuities, Mapping):
        for name in ("Scenario_File", "Exclusion_Scenario_File"):
            if isinstance(annuities.get(name), str):
                yield ("US_Annuity_Reserves", name), annuities[name], "path"
    cases = data.get("Cases")
    if isinstance(cases, Mapping) and isinstance(cases.get("CSV"), str):
        yield ("Cases", "CSV"), cases["CSV"], "cases_csv"
    elif isinstance(cases, list):
        for index, case in enumerate(cases):
            if isinstance(case, Mapping):
                yield from _overrides(("Cases", index, "Overrides"), case.get("Overrides"))
    yield from stress_sites(("Stress_Set",), data.get("Stress_Set"))
    ifrs17 = data.get("IFRS17")
    if isinstance(ifrs17, Mapping):
        yield from stress_sites(("IFRS17", "Stress_Set"), ifrs17.get("Stress_Set"))
        roll = ifrs17.get("Roll_Forward")
        if isinstance(roll, Mapping):
            yield from _overrides(("IFRS17", "Roll_Forward", "Opening"), roll.get("Opening"))


def site_name(where: tuple[str | int, ...]) -> str:
    return ".".join(str(part) for part in where)


def set_site(data: Any, where: tuple[str | int, ...], value: str) -> None:
    for part in where[:-1]:
        data = data[part]
    data[where[-1]] = value


def resolve_path(value: str, folder: Path) -> str:
    """The absolute file a run-folder-relative setting names (no symbolic-link resolution)."""
    return Path(os.path.abspath(os.path.join(folder, value))).as_posix()


def rebase_path(value: str, old: Path, new: Path) -> str:
    """`value`, relative to folder `old`, rewritten relative to folder `new`."""
    if Path(value).is_absolute():
        return value
    target = os.path.abspath(os.path.join(old, value))
    try:
        relative = os.path.relpath(target, new)
    except ValueError:  # another drive
        return Path(target).as_posix()
    return Path(relative).as_posix()
