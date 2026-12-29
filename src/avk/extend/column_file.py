"""Read the columns a new product adds to the policy file, and write them into its package.

A description is a small TOML file with one `[[column]]` for each column: name, type and
description, then values, minimum, maximum and default where they apply.
"""

import json
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import fields
from pathlib import Path
from typing import Any

import polars as pl

from avk.extend.own_columns import PolicyColumn
from avk.onboarding.contracts import described, normalise
from avk.runtime.errors import ConfigError

SETTINGS = tuple(item.name for item in fields(PolicyColumn))


def read_columns(path: str | Path) -> tuple[PolicyColumn, ...]:
    try:
        content = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"Cannot read the columns {path}: {error}") from error
    return parse_columns(content)


def parse_columns(content: Mapping[str, Any]) -> tuple[PolicyColumn, ...]:
    """The declared columns; every problem is told with the setting to change."""
    items = content.get("column")
    if set(content) != {"column"} or not isinstance(items, list) or not items:
        raise ConfigError("Describe each policy column in a part of its own that starts [[column]]")
    made = []
    for item in items:
        given = dict(item)
        name = given.get("name", "without a name")
        unknown = sorted(set(given) - set(SETTINGS))
        if unknown:
            raise ConfigError(
                f"Policy column {name!r}: {unknown[0]} is not known. Use {', '.join(SETTINGS)}"
            )
        lacking = [key for key in ("name", "type", "description") if key not in given]
        if lacking:
            raise ConfigError(f"Policy column {name!r}: add its {lacking[0]}")
        if not isinstance(given.get("values", {}), Mapping):
            raise ConfigError(f'Policy column {name!r}: write values as {{ 1 = "Male" }}')
        try:
            given["values"] = {int(key): told for key, told in given.get("values", {}).items()}
        except ValueError as error:
            raise ConfigError(f"Policy column {name!r}: each value is a whole number") from error
        made.append(PolicyColumn(**given))
    return tuple(made)


def refuse_taken(columns: Sequence[PolicyColumn], base: str) -> None:
    """A new column has a name that no policy file of AVK uses, whatever its product reads."""
    taken = {normalise(name) for name in described("single", "book", base)}
    for column in columns:
        if normalise(column.name) in taken:
            raise ConfigError(
                f"AVK's policy files have a column like {column.name!r} already, for {base} or for "
                f"another product. If the formulas of {base} read it, use that one. If not, choose "
                "another name"
            )
        taken.add(normalise(column.name))


def source(columns: Sequence[PolicyColumn]) -> str:
    """The declaration in the package's factory."""
    lines = []
    for column in columns:
        given = [column.name, column.type, column.description.strip()]
        lines += ["        PolicyColumn("]
        lines += [f"            {json.dumps(text, ensure_ascii=False)}," for text in given]
        if column.values:
            held = ", ".join(
                f"{key}: {json.dumps(told, ensure_ascii=False)}"
                for key, told in column.values.items()
            )
            lines.append(f"            values={{{held}}},")
        for name in ("minimum", "maximum", "default"):
            value = getattr(column, name)
            if value is not None:
                lines.append(f"            {name}={value!r},")
        lines.append("        ),")
    return "\n".join(["    own_columns = (", *lines, "    )", ""])


def fill(book: pl.DataFrame, columns: Sequence[PolicyColumn]) -> pl.DataFrame:
    """The example with a value of each new column: its default, or the first that is allowed."""

    def value(column: PolicyColumn) -> str:
        low, high = column.bounds
        first = next(iter(column.values), low if low is not None else min(0.0, high or 0.0))
        return f"{first if column.default is None else column.default:g}"

    return book.with_columns(pl.lit(value(column)).alias(column.name) for column in columns)
