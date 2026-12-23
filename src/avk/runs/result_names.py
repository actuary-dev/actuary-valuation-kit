"""Result tables under their current column names, and those names in plain words.

`avk.api` offers both to the apps and to scripts that read result files."""

import polars as pl

from avk.outputs.labels import column_label as _column_label
from avk.outputs.labels import in_currency as in_currency
from avk.outputs.labels import product_label as product_label
from avk.outputs.labels import run_type_label as run_type_label
from avk.outputs.names import column_name as _column_name
from avk.outputs.names import with_column_names as _with_column_names


def with_column_names[Frame: (pl.DataFrame, pl.LazyFrame)](frame: Frame) -> Frame:
    """A table read from any result file, under the current column names: files written by
    earlier versions name some values in small letters (`MCEV_bel_BE`)."""
    return _with_column_names(frame)


def column_name(name: str) -> str:
    """The name result files give a column, from any spelling: `MCEV_bel_BE` is MCEV_BEL_BE."""
    return _column_name(name)


def column_label(name: str) -> str:
    """The plain name of a result column: `MCEV_BEL_BE` is Best estimate liability."""
    return _column_label(name)
