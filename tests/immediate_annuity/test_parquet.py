"""A streamed Parquet book gives the same output bytes as the CSV book."""

import json

import polars as pl

from avk.api import run
from avk.demo.generate import generate

from .conftest import CODE


def test_parquet_book_streams_to_the_same_bytes(tmp_path):
    config = generate(tmp_path, CODE, 2500, 209)
    run(config)
    cfg = json.loads(config.read_text())
    book = tmp_path / "policies.parquet"
    pl.read_csv(tmp_path / "policies.csv", infer_schema_length=None).write_parquet(
        book, row_group_size=700
    )
    cfg["Inputs"]["Replace"]["policies_immediate_annuity"] = {
        "Path": str(book),
        "Source": "parquet",
    }
    cfg.update(Batch_Size=1024, Output_path=str(tmp_path / "output/parquet"))
    path = tmp_path / "parquet.json"
    path.write_text(json.dumps(cfg))
    run(path)
    left, right = tmp_path / "output/valuation", tmp_path / "output/parquet"
    expected = {p.name: p.read_bytes() for p in left.glob("*.csv")}
    actual = {p.name: p.read_bytes() for p in right.glob("*.csv")}
    assert actual and actual == expected
    record = json.loads((right / "run_record.json").read_text())
    assert record["policy_sources"]
