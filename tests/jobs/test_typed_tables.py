import hashlib
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pyarrow.parquet as pq
import pytest
from polars.testing import assert_frame_equal

from avk import api
from avk.outputs.sinks import CsvSink
from avk.outputs.typed import TypedResults, typed_results
from avk.runs.jobs.manifest import inventory
from avk.runs.jobs.records import Column, Engine, Manifest, RunSummary
from avk.runs.jobs.store import now
from avk.testing.demo import column_class
from avk.testing.parity import compare


@pytest.fixture
def finished(book, tmp_path):
    store = tmp_path / "store"
    status = api.submit_job(book, store=store)
    assert status.state == "succeeded", status.error
    return api.job_result(status.job_id, store=store), store


@pytest.fixture
def synthetic(tmp_path):
    folder = tmp_path / "synthetic"
    values = [None, float("nan"), -0.0, float("inf"), -float("inf"), 5e-324]
    frame = pl.DataFrame({"Policy_Number": ["0001", "01", "2", "03", "004", "5"], "value": values})
    labels = {"run_type": "Valuation", "product": "TERM", "scenario": "Base"}
    typed = TypedResults(folder, labels=lambda _: labels)
    with typed_results(typed):
        path = CsvSink(folder).write_table("TERM_Base_synthetic", frame)
    stamp = now()
    manifest = Manifest(
        job_id="synthetic",
        attempt_id="a001",
        state="succeeded",
        run=RunSummary(run_type="Valuation", products=["TERM"], scenarios=["Base"]),
        engine=Engine(name="AVK", version="0", python="3.14", libraries={}),
        submitted_at=stamp,
        finished_at=stamp,
        results=inventory(folder, [path], typed, ["TERM"], ["Base"]),
    )
    return api.JobResult("synthetic", folder, manifest), frame


def test_stream_projected_columns_and_verify(finished, monkeypatch):
    result, _ = finished
    assert result.names == tuple(table.name for table in result.tables())
    for table in result.tables():
        assert isinstance(table, api.JobTable)
        assert table.labels["table"] == table.name
        api.verify_table(table)
    table = result.tables()[0]
    column = table.columns[0].name
    expected = pl.read_parquet(table.path, columns=[column])
    iter_batches = pq.ParquetFile.iter_batches

    def projected(self, *args, **kwargs):
        assert kwargs["columns"] == [column]
        yield from iter_batches(self, *args, **kwargs)

    monkeypatch.setattr(pq.ParquetFile, "iter_batches", projected)
    batches = list(result.open_table(table.name, columns=[column], batch_rows=2))
    assert all(0 < batch.height <= 2 for batch in batches)
    assert_frame_equal(pl.concat(batches), expected)
    with pytest.raises(api.JobError, match="no result named"):
        list(result.open_table("missing"))


@pytest.mark.parametrize(
    "change,error",
    [
        ("truncate", "size"),
        ("swap", "SHA-256"),
        ("type", "type"),
        ("name", "column"),
        ("labels", "label"),
        ("rows", "row count"),
    ],
)
def test_verify_refuses_changed_table(synthetic, tmp_path, change, error):
    result, _ = synthetic
    (table,) = result.tables()
    altered = tmp_path / "altered.parquet"
    if change == "truncate":
        altered.write_bytes(table.path.read_bytes()[:-1])
        candidate = replace(table, path=altered)
    elif change == "swap":
        arrow = pq.read_table(table.path)
        labels = {**table.labels, "table": "TERM_Base_other"}
        pq.write_table(
            arrow.replace_schema_metadata({b"avk": json.dumps(labels).encode()}), altered
        )
        candidate = replace(table, path=altered, bytes=altered.stat().st_size)
    else:
        arrow = pq.read_table(table.path)
        if change == "type":
            arrow = arrow.set_column(1, "value", arrow.column(1).cast("float32"))
        elif change == "name":
            arrow = arrow.rename_columns(["renamed", "value"])
        elif change == "labels":
            labels = {**table.labels, "scenario": "other"}
            arrow = arrow.replace_schema_metadata({b"avk": json.dumps(labels).encode()})
        elif change == "rows":
            arrow = arrow.slice(1)
        pq.write_table(arrow, altered)
        payload = altered.read_bytes()
        candidate = replace(
            table, path=altered, bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest()
        )
    with pytest.raises(api.JobError, match=error) as caught:
        api.verify_table(candidate)
    assert table.name in str(caught.value) and str(tmp_path) not in str(caught.value)


def test_copy_refuses_existing_and_removes_bad_copy(synthetic, tmp_path):
    result, _ = synthetic
    (table,) = result.tables()
    destination = tmp_path / "copy.parquet"
    assert api.copy_table(table, destination) == destination
    assert destination.read_bytes() == table.path.read_bytes()
    with pytest.raises(api.JobError, match="exists"):
        api.copy_table(table, destination)
    assert destination.read_bytes() == table.path.read_bytes()
    destination.unlink()
    with pytest.raises(api.JobError, match="SHA-256"):
        api.copy_table(replace(table, sha256="0" * 64), destination)
    assert not destination.exists()


def test_index_lists_tables_and_reports_unreadable_record(finished, tmp_path):
    result, store = finished
    broken = store / "jobs" / "broken"
    broken.mkdir()
    (broken / "job.json").write_bytes(str(tmp_path).encode())
    index = api.result_index(store)
    assert index.height == len(result.names) + 1
    rows = index.filter(pl.col("problem").is_null())
    assert rows["table"].to_list() == sorted(result.names)
    tables = sorted(result.tables(), key=lambda table: table.name)
    for row, table in zip(rows.to_dicts(), tables, strict=True):
        assert row == {
            "job_id": result.job_id,
            "finished_at": result.manifest.finished_at.isoformat(timespec="microseconds"),
            "run_type": "Valuation",
            "valuation_date": result.manifest.run.valuation_date,
            "product": table.product,
            "scenario": table.scenario,
            "table": table.name,
            "rows": table.rows,
            "bytes": table.bytes,
            "sha256": table.sha256,
            "replay_of": None,
            "problem": None,
        }
    problem = index.filter(pl.col("job_id") == "broken").row(0, named=True)
    assert problem["problem"] and str(tmp_path) not in problem["problem"]
    assert api.result_index(tmp_path / "empty").schema == index.schema


def test_csv_and_typed_copy_agree(finished, synthetic):
    real, _ = finished
    invented, frame = synthetic
    for result in (real, invented):
        for table in result.tables():
            typed = pl.concat(list(result.open_table(table.name, batch_rows=2)))
            floats = [name for name, dtype in typed.schema.items() if dtype.is_float()]
            normalised = typed.with_columns(pl.col(floats).fill_nan(None))
            expected = pl.read_csv(
                result.csv(table.name),
                schema=typed.schema,
                null_values=["", "NaN", "nan"],
            )
            assert_frame_equal(normalised, expected, check_exact=True)
            for name in floats:
                bits = normalised[name].drop_nulls().to_numpy().view(np.uint64)
                csv_bits = expected[name].drop_nulls().to_numpy().view(np.uint64)
                np.testing.assert_array_equal(bits, csv_bits)
            actual = result.folder / "normalised.parquet"
            normalised.write_parquet(actual)
            classes = {name: column_class(name, dtype) for name, dtype in typed.schema.items()}
            compare(result.csv(table.name), actual, classes=classes).assert_ok()
            actual.unlink()
    (table,) = invented.tables()
    assert_frame_equal(pl.read_parquet(table.path), frame)
    assert [(c.nulls, c.nans) for c in table.columns] == [(0, 0), (1, 1)]
    assert Column(name="old", type="int64").nulls is None


def test_verify_job_rehashes_same_size_output(finished):
    result, store = finished
    table = result.tables()[0]
    content = bytearray(table.path.read_bytes())
    content[4] ^= 1
    table.path.write_bytes(content)
    verification = api.verify_job(result.job_id, store=store)
    assert verification.problems == (f"result {table.path.name} has changed since publication",)


def test_copy_io_is_at_most_half_the_csv_route(finished, tmp_path, monkeypatch):
    result, _ = finished
    counts = {"read": 0, "write": 0}
    open_file = Path.open

    class CountedFile:
        def __init__(self, handle):
            self.handle = handle

        def __getattr__(self, name):
            return getattr(self.handle, name)

        def __enter__(self):
            self.handle.__enter__()
            return self

        def __exit__(self, *args):
            return self.handle.__exit__(*args)

        def read(self, *args):
            data = self.handle.read(*args)
            counts["read"] += len(data)
            return data

        def readinto(self, buffer):
            size = self.handle.readinto(buffer)
            counts["read"] += size
            return size

        def write(self, data):
            size = self.handle.write(data)
            counts["write"] += size
            return size

    def counted(path, mode="r", *args, **kwargs):
        return CountedFile(open_file(path, mode, *args, **kwargs))

    monkeypatch.setattr(Path, "open", counted)
    tables = result.tables()
    for table in tables:
        api.copy_table(table, tmp_path / f"{table.name}-copy.parquet")
    assert counts == dict.fromkeys(counts, sum(table.bytes for table in tables))
    copied_bytes = sum(counts.values())

    counts.update(read=0, write=0)
    for table in tables:
        csv = result.csv(table.name)
        with csv.open("rb") as source:
            frame = pl.read_csv(source.read(), infer_schema_length=None)
        parquet = tmp_path / f"{table.name}-converted.parquet"
        with parquet.open("wb") as target:
            frame.write_parquet(target, compression="zstd", statistics=True)
        for path in (csv, parquet):
            with path.open("rb") as source:
                hashlib.file_digest(source, "sha256")
    assert copied_bytes * 2 <= sum(counts.values())
