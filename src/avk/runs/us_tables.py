"""Output tables shared by the United States reserve runs."""

from pathlib import Path

import polars as pl

from avk.outputs.sinks import CsvSink
from avk.runs.us_reserve_math import Array


def scenario_table(code: str, ids: tuple[int, ...], reserves: Array) -> pl.DataFrame:
    return pl.DataFrame(
        {"Product": [code] * len(ids), "Scenario": ids, "Scenario_Reserve": reserves}
    )


def write_tables(sink: CsvSink, rows: pl.DataFrame, by_scenario: list[pl.DataFrame]) -> list[Path]:
    files = [sink.write_table("us_reserves", rows)]
    if by_scenario:
        files.append(sink.write_table("us_scenario_reserves", pl.concat(by_scenario)))
    return files
