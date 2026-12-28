"""Helpers shared by tests of several folders."""

import os
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl

from avk.api import check
from avk.esg.library import write_parquet
from avk.testing.demo import column_class
from avk.testing.parity import compare


def write_pair(tmp: Path, candidate: pl.DataFrame, golden: pl.DataFrame, stem: str):
    """Compare two tables under the parity tolerances, through CSV as saved tables are."""
    candidate.write_csv(tmp / f"{stem}_engine.csv")
    golden.write_csv(tmp / f"{stem}_oracle.csv")
    classes = {name: column_class(name, dtype) for name, dtype in golden.schema.items()}
    return compare(tmp / f"{stem}_engine.csv", tmp / f"{stem}_oracle.csv", classes=classes)


def error_chain(error: BaseException) -> str:
    """The text of an error and of every error behind it."""
    texts = []
    seen: BaseException | None = error
    while seen is not None:
        texts.append(f"{type(seen).__name__}: {seen}")
        seen = seen.__cause__ or seen.__context__
    return "\n".join(texts)


def relative(value, folder):
    """`value` with every absolute path under `folder` written relative to it."""
    if isinstance(value, dict):
        return {key: relative(item, folder) for key, item in value.items()}
    if isinstance(value, list):
        return [relative(item, folder) for item in value]
    if isinstance(value, str) and value.startswith(str(folder)):
        return Path(os.path.relpath(value, folder)).as_posix()
    return value


def supply_rate_paths(file: Path, config: dict, paths: int) -> None:
    """Give the run file at `file` rate paths of its own: the base path, each one steeper."""
    base = check(file).scenarios
    assert base is not None
    variables = {name: np.repeat(values, paths, axis=0) for name, values in base.variables.items()}
    for path in range(1, paths):
        variables["roi"][path, 1:] *= 1 + 0.25 * path
    path_set = replace(
        base,
        variables=variables,
        ids=tuple(str(10 + path) for path in range(paths)),
        weights=np.full(paths, 1 / paths),
        measure="real_world",
        seeds=tuple(range(paths)),
    )
    source = write_parquet(path_set, file.parent / "paths.parquet")
    config["Inputs"]["Scenarios"] = {
        "Source": "parquet",
        "Path": str(source),
        "Settings": {"Measure": "real_world"},
    }
