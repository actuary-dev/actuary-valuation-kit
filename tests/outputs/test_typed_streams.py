import hashlib
import weakref
from importlib import import_module

import polars as pl
import pyarrow.parquet as pq
import pytest
from polars.testing import assert_frame_equal

from avk.outputs import typed
from avk.outputs.sinks import CsvSink, PathFragments
from avk.outputs.typed import TypedResults, typed_results
from avk.runs.jobs.manifest import inventory
from avk.runtime.errors import OutputError


def test_stream_digests_and_bytes(tmp_path, monkeypatch):
    frame = pl.DataFrame({"Policy_Number": ["0001", "0002"], "value": [None, float("nan")]})

    def write(folder):
        with CsvSink(folder).open_stream("detail") as stream:
            fragments = PathFragments(stream)
            try:
                fragments.append_path(0, frame)
                fragments.append_path(1, frame)
                fragments.append_path(0, frame)
                fragments.complete(2)
            finally:
                fragments.close()
        return folder / "detail.csv"

    with monkeypatch.context() as plain:
        plain.setattr(typed, "DigestWriter", lambda _: pytest.fail("plain CSV was hashed"))
        baseline = write(tmp_path / "plain")
    folder = tmp_path / "typed"
    results = typed.TypedResults(folder)
    with typed.typed_results(results):
        csv = write(folder)
    table = results.tables[csv.resolve()]
    assert csv.read_bytes() == baseline.read_bytes()
    assert not baseline.with_suffix(".parquet").exists()

    arrow = frame.to_arrow()
    schema = arrow.schema.with_metadata(typed._metadata(table.labels))
    reference = tmp_path / "reference.parquet"
    with pq.ParquetWriter(reference, schema) as writer:
        for _ in range(3):  # path 0 twice, then the held fragment of path 1
            writer.write_table(arrow)
    assert table.parquet.read_bytes() == reference.read_bytes()

    for file, digest, size in (
        (csv, table.csv_digest, table.csv_bytes),
        (table.parquet, table.parquet_digest, table.parquet_bytes),
    ):
        payload = file.read_bytes()
        assert size == len(payload)
        assert digest == hashlib.sha256(payload).hexdigest()

    hashed = []
    manifests = import_module("avk.runs.jobs.manifest")
    digest_file = manifests.digest

    def record(path):
        hashed.append(path)
        return digest_file(path)

    monkeypatch.setattr(manifests, "digest", record)
    (entry,) = inventory(folder, [csv], results, [], [])
    assert hashed == []
    assert [(c.nulls, c.nans) for c in entry.columns] == [(0, 0), (3, 3)]
    csv.write_bytes(csv.read_bytes() + b"\n")
    (entry,) = inventory(folder, [csv], results, [], [])
    assert hashed == [csv]
    assert entry.csv.sha256 == digest_file(csv)


@pytest.mark.parametrize(
    "payload",
    [
        b"Policy Number,Policy ID,Policy_Number,promote,float,blank,nan,bool,date,quote\r\n"
        b'0001,0002,12345678901234567890123,1,1,,NaN,true,2026-01-02,"x,y"\r\n'
        b'0002,0003,00004,2,2,,NaN,FALSE,2026-01-03,"two\r\nlines"\r\n'
        b'0003,0004,00005,3.5,3.5,,,true,2026-01-04,""\r\n'
        b"0004,0005,00006,late,4,5,NaN,false,2026-01-05,z",
        b'item,nan_text,empty\n1,NaN,\n2,other,\n3,"",\n',
        b"Policy ID,empty\r\n",
        b"",
    ],
)
def test_bounded_fallback_matches_whole_file(tmp_path, monkeypatch, payload):
    path = tmp_path / "plain.csv"
    path.write_bytes(payload)
    if payload:
        header = pl.read_csv(path, n_rows=0).columns
        expected = pl.read_csv(
            path,
            infer_schema_length=None,
            schema_overrides={c: pl.String for c in header if c in typed.TEXT_COLUMNS},
        )
    else:
        expected = pl.DataFrame()

    monkeypatch.setattr(typed, "CSV_BATCH_ROWS", 1)
    read_csv = pl.read_csv
    rows_read = []
    active_frames = []

    def read_batch(*args, **kwargs):
        assert isinstance(args[0], bytes)
        frame = read_csv(*args, **kwargs)
        rows_read.append(frame.height)
        active_frames[:] = [ref for ref in active_frames if ref() is not None]
        active_frames.append(weakref.ref(frame))
        assert sum(ref().height for ref in active_frames) <= typed.CSV_BATCH_ROWS
        return frame

    monkeypatch.setattr(pl, "read_csv", read_batch)
    table = typed.TypedResults(tmp_path).type_csv(path)
    assert_frame_equal(pl.read_parquet(table.parquet), expected)
    assert table.rows == expected.height
    assert table.csv_digest == hashlib.sha256(payload).hexdigest()
    assert table.csv_bytes == len(payload)
    assert table.labels == {"schema_version": "1", "table": "plain", "typed_from": "csv"}
    assert typed.read_labels(table.parquet) == table.labels
    with pq.ParquetFile(table.parquet) as parquet:
        assert all(
            parquet.metadata.row_group(i).num_rows <= typed.CSV_BATCH_ROWS
            for i in range(parquet.metadata.num_row_groups)
        )
    if expected.height:
        assert sum(rows_read) >= expected.height


def test_the_typed_copy_holds_the_rows_of_every_path(tmp_path):
    """Rows held back until earlier paths finish reach the typed copy too, in file order."""

    def frame(path, batch):
        return pl.DataFrame(
            {
                "Scenario": [str(path)] * 2,
                "Policy Number": [f"00{batch}{row}" for row in range(2)],
                "Value": [path + batch / 10, float("nan")],
            }
        )

    results = TypedResults(tmp_path)
    with typed_results(results), CsvSink(tmp_path).open_stream("detail") as stream:
        fragments = PathFragments(stream)
        for batch in range(2):
            for path in (0, 2, 1, 3):
                fragments.append_path(path, frame(path, batch))
        assert fragments.disk_high_water > 0
        fragments.complete(4)
        fragments.close()
    expected = pl.concat([frame(path, batch) for path in range(4) for batch in range(2)])
    (table,) = results.tables.values()
    assert table.rows == 16
    assert pl.read_parquet(table.parquet).equals(expected)
    written = pl.read_csv(
        table.csv, schema_overrides={"Scenario": pl.String, "Policy Number": pl.String}
    )
    assert written.equals(expected.with_columns(pl.col("Value").fill_nan(None)))


def test_a_typed_copy_missing_rows_is_refused(tmp_path):
    with (
        pytest.raises(OutputError, match="detail: the typed copy holds 1 rows, the CSV 2"),
        typed_results(TypedResults(tmp_path)),
        CsvSink(tmp_path).open_stream("detail") as stream,
    ):
        stream.append(pl.DataFrame({"a": [1]}))
        stream.companion = None
        stream.append(pl.DataFrame({"a": [2]}))
