"""The steps from one run to another, for a product that `avk movement` does not split.

Every step holds the inputs of the step before it and replaces one more with the later run's, so
the last step has every input that could be replaced. The steps are the cases of one ordinary run,
or a run each for a product that is only valued without cases.
What is still missing from the later run's figure is shown as unexplained, never spread or dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl
from avk import api

from .cards import Json

POLICIES = "Model points"  # the engine's name for the group of policy files
ECONOMIC = "Interest and economic"
FROM_FILES = "tables_from"  # in a kept setup: tables by file, so that a proposal stays small
MOST_ROWS = 100_000
# What a step switches, what is about the output only, and where files are.
SWITCHED = {
    "Valuation_Date", "Inputs", "Run_Type", "Products_to_run", "Cases", "Scenario_Summary",
    "Output_path", "Output_seriatim_cf_flag", "Batch_Size", "Scope_Digest", "root_folder",
    "Stream_Parquet_Path", "Version",
}  # fmt: skip


@dataclass
class Steps:
    cases: list[Json] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)  # a case's name -> its bar
    left: list[str] = field(default_factory=list)  # differences no step can switch


def _alike(first: pl.DataFrame, second: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Both tables with the same columns and types, so that 1 and 1.0 are the same value."""
    both = pl.concat([first, second], how="diagonal_relaxed")
    return both.head(first.height), both.tail(second.height)


def _stamp(frame: pl.DataFrame) -> str | None:
    """The column in which a policy file repeats its valuation date."""
    named = (c for c in frame.columns if c.strip().replace("_", " ").lower() == "valuation date")
    return next(named, None)


def _ids(frame: pl.DataFrame, column: str) -> set[str]:
    return set(frame[column].cast(pl.String).drop_nulls())


def _same(first: pl.DataFrame, second: pl.DataFrame) -> bool:
    """The same rows in any order. The date a file is stamped with is not a difference."""
    first, second = (frame.drop(filter(None, [_stamp(frame)])) for frame in (first, second))
    if first.height != second.height or set(first.columns) != set(second.columns):
        return False
    first, second = _alike(first, second)
    order = first.columns
    return first.sort(order, nulls_last=True).equals(second.sort(order, nulls_last=True))


def _words(name: str) -> str:
    return name.replace("_", " ").strip().lower()


def between(
    opening: Path, closing: Path, product: str, policy_table: str, folder: Path, *, date_first: bool
) -> Steps:
    """The cases that lead from the run file `opening` to `closing`: policies, assumptions, then
    the date. The policy files of the steps between are written to `folder`."""
    old, new = api.describe_run(opening), api.describe_run(closing)
    before = {item.name: item for item in old.inputs if product in item.products}
    after = {item.name: item for item in new.inputs if product in item.products}
    read = {name: api.read_input(opening, name) for name, item in before.items() if item.path}
    later = {name: api.read_input(closing, name) for name, item in after.items() if item.path}
    found = Steps()
    tables: dict[str, Json] = {}
    policies: dict[str, Json] = {}
    dates = [str(run.settings["Valuation_Date"]) for run in (old, new)]
    books = [
        name
        for name, item in after.items()
        if item.category == POLICIES and name in read and name in later
    ]
    sides = {name: _alike(read[name], later[name]) for name in books}
    now = {name: first for name, (first, _) in sides.items()}  # the policy files at this step
    dated = dates[0]

    def add(name: str, label: str) -> None:
        overrides: Json = {"Tables": dict(tables), "Policy_Data": dict(policies)}
        overrides = {key: value for key, value in overrides.items() if value}
        if dated != dates[0]:
            overrides["Valuation_Date"] = dated
        found.cases.append({"Name": name, "Overrides": overrides})
        found.labels[name] = label

    def source(name: str, frame: pl.DataFrame, step: str) -> Json:
        item = after[name]
        parquet = item.source == "parquet"
        target = folder / f"{name}-{step}.{'parquet' if parquet else 'csv'}"
        folder.mkdir(parents=True, exist_ok=True)
        if parquet:
            frame.write_parquet(target)
        else:
            frame.write_csv(target)
        held: Json = {"Path": str(target)} | ({"Source": "parquet"} if parquet else {})
        return held | ({"Format": item.format} if item.format else {})

    def write_policies(step: str) -> None:
        for name, frame in now.items():
            stamp = _stamp(frame)
            if stamp:  # a file that names its own valuation date gets the date of the step
                own = sides[name][dated != dates[0]][stamp]
                frame = frame.with_columns(pl.lit(own.first(), own.dtype).alias(stamp))
            policies[name] = source(name, frame, step)

    def switch_date() -> None:
        nonlocal dated
        if dates[0] != dates[1]:
            dated = dates[1]
            if any(_stamp(frame) for frame in now.values()):
                write_policies("date")
            add("Valuation date", f"Time: valued at {dates[1]} instead of {dates[0]}")

    if date_first:
        switch_date()

    # Policies: the new ones join, those that left go, then the rest take their later data.
    ids = {name: api.identifier_column(frame.columns) for name, frame in now.items()}
    keyed = {name: column for name, column in ids.items() if column}
    held, kept = (
        _ids(sides[policy_table][side], keyed[policy_table]) if policy_table in keyed else set()
        for side in (0, 1)
    )

    def part(name: str, side: int, wanted: set[str]) -> pl.DataFrame:
        return sides[name][side].filter(pl.col(keyed[name]).cast(pl.String).is_in(list(wanted)))

    if kept - held:
        for name in keyed:
            now[name] = pl.concat([sides[name][0], part(name, 1, kept - held)])
        write_policies("new")
        add("New policies", f"New policies ({len(kept - held):,})")
    if held - kept:
        for name in keyed:
            now[name] = pl.concat([part(name, 0, held & kept), part(name, 1, kept - held)])
        write_policies("left")
        add("Policies that left", f"Policies that left ({len(held - kept):,})")
    if any(
        not _same(part(name, 0, held & kept), part(name, 1, held & kept))
        if name in keyed
        else not _same(*sides[name])
        for name in books
    ):
        now.update({name: second for name, (_, second) in sides.items()})
        write_policies("later")
        add("Changed policy data", "Changed data of policies in both runs")

    # Assumptions, those of the economy last.
    for name in sorted(after, key=lambda name: (after[name].category == ECONOMIC, name)):
        if name in books or name not in later:
            continue
        if (
            name in read
            and before[name].format == after[name].format
            and _same(read[name], later[name])
        ):
            continue
        tables[name] = source(name, later[name], "later")
        add(re.sub(r"[^A-Za-z0-9 .-]", " ", f"New {_words(name)}"), f"New: {_words(name)}")

    if not date_first:
        switch_date()

    found.left = [f"the {_words(name)} table" for name in sorted(set(read) - set(later))]
    settings = [dict(run.declared) for run in (old, new)]
    found.left += [
        f"the {_words(name)} setting"
        for name in sorted((set(settings[0]) | set(settings[1])) - SWITCHED)
        if settings[0].get(name) != settings[1].get(name)
    ]
    scenarios = [(settings[side].get("Inputs") or {}).get("scenarios") for side in (0, 1)]
    if scenarios[0] != scenarios[1]:
        found.left.append("the scenario files")
    return found


def setups(setup: Json, product: str, label: str, steps: Steps, *, in_one_run: bool) -> list[Json]:
    """The Studio's setups for the steps, made from the first run's own setup."""
    settings = (setup.get("settings") or {}) | {"Products_to_run": [product]}
    settings |= {"Scenario_Summary": None, "Cases": None}
    if in_one_run:
        settings |= {"Run_Type": "Sensitivities", "Cases": steps.cases}
        return [setup | {"label": label[:120], "settings": settings}]
    found = []
    for case in steps.cases:
        given = case["Overrides"]
        own = settings | {"Run_Type": "Valuation"}
        if "Valuation_Date" in given:
            own |= {"Valuation_Date": given["Valuation_Date"]}
        places = {**given.get("Tables", {}), **given.get("Policy_Data", {})}
        step = setup | {
            "label": f"{steps.labels[case['Name']]} ({label})"[:120],
            "settings": own,
            FROM_FILES: {name: place["Path"] for name, place in places.items()},
        }
        if "Policy_Data" in given:
            step["policies"] = None  # the step's file already holds the selection
        if "product_parameters" in places:
            step["parameters"] = {}
        found.append(step)
    return found


def filled(setup: Json) -> Json:
    """A setup as the Studio takes it, with the rows of the files a step names."""
    if FROM_FILES not in setup:
        return setup
    tables = dict(setup.get("tables") or {})
    for name, path in setup[FROM_FILES].items():
        if path.endswith(".parquet"):
            frame = pl.read_parquet(path).with_columns(pl.selectors.temporal().cast(pl.String))
        else:
            frame = pl.read_csv(path, infer_schema=False)
        if frame.height > MOST_ROWS:
            raise ValueError(
                f"{name} has more than {MOST_ROWS:,} rows, too many to send step by step"
            )
        tables[name] = {"columns": frame.columns, "rows": [list(row) for row in frame.iter_rows()]}
    return {key: value for key, value in setup.items() if key != FROM_FILES} | {"tables": tables}
