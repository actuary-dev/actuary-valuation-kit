import csv
import hashlib

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from avk.onboarding import reading
from avk.onboarding.reading import read_source
from avk.onboarding.source import SourceOptions
from avk.runtime.errors import ConfigError, InputError


def test_csv_preserves_text_and_source_bytes(tmp_path):
    path = tmp_path / "extract.CSV"
    payload = b'\xef\xbb\xbf ID ,Name,Note,Empty\r\n0001,"A, B","He said ""hi""\r\nNext",\r\n'
    path.write_bytes(payload)
    before = path.stat()
    table = read_source(str(path))
    assert table.path == path
    assert table.format == "csv"
    assert table.options.delimiter == ","
    assert table.options.encoding == "utf-8-sig"
    assert table.headers == (" ID ", "Name", "Note", "Empty")
    assert table.columns == ("ID", "Name", "Note", "Empty")
    assert table.frame.row(0) == ("0001", "A, B", 'He said "hi"\r\nNext', None)
    assert table.sha256 == hashlib.sha256(payload).hexdigest()
    assert table.size == len(payload)
    assert path.read_bytes() == payload
    assert path.stat().st_mtime_ns == before.st_mtime_ns


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r"])
@pytest.mark.parametrize("short_row", ["0003,short,", "0003,short"])
def test_csv_counts_records_like_csv_module(tmp_path, monkeypatch, ending, short_row):
    if ending != "\r":

        def unexpected_fallback(*args):
            pytest.fail("Polars should read the body with LF or CRLF record boundaries")

        monkeypatch.setattr(reading, "_csv_module_body", unexpected_fallback)

    records = [
        "ID,Note,Code",
        '0001,"first line\nsecond line",NA',
        "",
        ",,",
        '0002,"",N/A',
        short_row,
        " ,  , ",
        "0004,  keep spaces  ,NULL",
    ]
    path = tmp_path / "extract.csv"
    path.write_bytes((ending.join([*records, "", ""]) + ending).encode())
    with path.open(newline="") as stream:
        expected = list(csv.reader(stream))[1:]
    while expected[-1] == []:
        expected.pop()
    table = read_source(path)
    assert table.physical_rows == len(expected) == 7
    assert table.blank_rows == 3
    assert table.row_numbers.dtype == pl.UInt32
    assert table.row_numbers.to_list() == [1, 4, 5, 7]
    assert table.frame["Code"].to_list() == ["NA", "N/A", None, "NULL"]
    assert table.frame["Note"].to_list() == [
        "first line\nsecond line",
        None,
        "short",
        "  keep spaces  ",
    ]
    findings = {finding.rule: finding for finding in table.findings}
    assert (findings["blank-rows"].rows, findings["blank-rows"].first_row) == (3, 2)
    if short_row.endswith(","):
        assert "short-rows" not in findings
    else:
        short = findings["short-rows"]
        assert (short.severity, short.rows, short.first_row) == ("blocker", 1, 5)


@pytest.mark.parametrize("delimiter", [";", "\t", "|"])
def test_csv_delimiters(tmp_path, delimiter):
    path = tmp_path / "extract.txt"
    path.write_text(f"ID{delimiter}Rate\n0001{delimiter}0.1\n", encoding="utf-8")
    table = read_source(path)
    assert table.options.delimiter == delimiter
    assert table.frame.row(0) == ("0001", "0.1")
    assert [f.severity for f in table.findings if f.rule == "delimiter"] == (
        ["info"] if delimiter in {";", "\t"} else []
    )


@pytest.mark.parametrize("encoding", ["utf-16", "cp1252"])
def test_csv_encoding(tmp_path, encoding):
    path = tmp_path / "extract.csv"
    path.write_bytes("ID,Name\n0001,Café\n".encode(encoding))
    table = read_source(path)
    assert table.options.encoding == encoding
    assert table.frame.row(0) == ("0001", "Café")
    assert [f.severity for f in table.findings if f.rule == "encoding-assumed"] == (
        ["review"] if encoding == "cp1252" else []
    )
    assert read_source(path, SourceOptions(encoding=encoding)).findings == ()


def test_csv_bom_decides_encoding(tmp_path):
    path = tmp_path / "extract.csv"
    path.write_bytes("ID\n0001\n".encode("utf-16"))
    table = read_source(path, SourceOptions(encoding="cp1252"))
    assert table.headers == ("ID",)
    assert table.options.encoding == "utf-16"


@pytest.mark.parametrize("content", ["A,B;C\n1,2;3\n", "A,B;C\n1,2,3;4;5\n"])
def test_csv_requires_delimiter_when_sample_cannot_decide(tmp_path, content):
    path = tmp_path / "extract.csv"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(InputError, match="delimiter"):
        read_source(path)
    if content.startswith("A,B;C\n1,2;"):
        assert read_source(path, SourceOptions(delimiter=";")).frame.row(0) == ("1,2", "3")


def test_csv_single_column_keeps_record_numbers(tmp_path):
    path = tmp_path / "extract.csv"
    path.write_bytes(b'ID\n\n0001\n"0002"\n\n\n')
    table = read_source(path)
    assert table.frame["ID"].to_list() == ["0001", "0002"]
    assert table.physical_rows == 3
    assert table.row_numbers.to_list() == [2, 3]


def test_csv_registers_title_duplicate_missing_and_repeated_headers(tmp_path):
    path = tmp_path / "extract.csv"
    path.write_text(
        'Extract title\n\nID," \ufeffPREMIUM\n Rate ",PREMIUM Rate,'
        "PREMIUM Rate (column 2),,\n"
        "0001,1,2,3,4,\n"
        'ID," \ufeffPREMIUM\n Rate ",PREMIUM Rate,PREMIUM Rate (column 2),,\n',
        encoding="utf-8",
        newline="",
    )
    with pytest.raises(InputError, match=r"file row 3"):
        read_source(path)
    table = read_source(path, SourceOptions(header_row=3))
    assert table.headers[1] == " \ufeffPREMIUM\n Rate "
    assert table.columns[3:] == ("PREMIUM Rate (column 2)", "(column 5)")
    assert table.columns[1].startswith("PREMIUM Rate (column 2)")
    assert table.columns[2] == "PREMIUM Rate (column 3)"
    assert len(set(table.columns)) == 5
    findings = {finding.rule: finding for finding in table.findings}
    assert "2" in findings["rows-above-header"].message
    assert findings["duplicate-header"].severity == "review"
    assert "2" in findings["duplicate-header"].message
    assert "3" in findings["duplicate-header"].message
    assert findings["missing-header"].field == "(column 5)"
    repeated = findings["repeated-header"]
    assert (repeated.severity, repeated.rows, repeated.first_row) == ("blocker", 1, 2)


def test_csv_reports_count_for_long_rows(tmp_path):
    path = tmp_path / "extract.csv"
    path.write_bytes(b"ID,Rate\n0001,0.2,extra\n0002,0.3\n0003,0.4,more\n")
    with pytest.raises(InputError, match=r"ragged-rows.*2 .*data row 1") as error:
        read_source(path)
    assert "0001" not in str(error.value)


@pytest.mark.parametrize("payload", [b"", b"ID,Rate", b"ID,Rate\n\n"])
def test_csv_without_data(tmp_path, payload):
    path = tmp_path / "extract.csv"
    path.write_bytes(payload)
    with pytest.raises(InputError, match="no policies under the headings"):
        read_source(path)


def test_invalid_source_options(tmp_path):
    path = tmp_path / "extract.csv"
    path.write_bytes(b"ID,Rate\n0001,0.2\n")
    for options, field in [
        (SourceOptions(header_row=0), "header_row"),
        (SourceOptions(delimiter="/"), "delimiter"),
        (SourceOptions(encoding="not-an-encoding"), "encoding"),
    ]:
        with pytest.raises(ConfigError, match=field):
            read_source(path, options)


@pytest.mark.parametrize("suffix", [".csv", ".pq"])
def test_large_extract_keeps_last_row_and_fingerprint(tmp_path, suffix):
    path = tmp_path / f"extract{suffix}"
    count = 20_001
    ids = [f"{row:08d}" for row in range(count)]
    if suffix == ".csv":
        path.write_text("ID,Count\n" + "".join(f"{key},3\n" for key in ids), encoding="utf-8")
    else:
        pl.DataFrame({"ID": ids, "Count": [3] * count}).write_parquet(path)
    original = path.stat()
    table = read_source(path)
    assert table.physical_rows == table.frame.height == count
    assert table.row_numbers[-1] == count
    assert table.frame.row(-1) == ("00020000", "3" if suffix == ".csv" else 3)
    assert table.frame.schema["ID"] == pl.String
    assert table.frame.schema["Count"] == (pl.String if suffix == ".csv" else pl.Int64)
    assert table.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert table.size == original.st_size
    assert path.stat().st_mtime_ns == original.st_mtime_ns


@pytest.mark.parametrize(
    "arrays,names,match",
    [
        ([pa.array([[1]])], ["List"], "nested"),
        ([pa.array([b"a"])], ["Binary"], "binary"),
        ([pa.array([1]), pa.array([2])], ["Count", "Count"], "duplicate"),
    ],
)
def test_parquet_refuses_unsupported_columns(tmp_path, arrays, names, match):
    path = tmp_path / "extract.parquet"
    pq.write_table(pa.Table.from_arrays(arrays, names=names), path)
    with pytest.raises(InputError, match=match):
        read_source(path)


def test_parquet_blank_rows_keep_native_types(tmp_path):
    path = tmp_path / "extract.parquet"
    pl.DataFrame({" ID ": ["0001", " ", "0002", None], "Count": [1, None, 0, None]}).write_parquet(
        path
    )
    table = read_source(path)
    assert table.headers == (" ID ", "Count")
    assert table.frame.rows() == [("0001", 1), ("0002", 0)]
    assert table.physical_rows == 4
    assert table.row_numbers.to_list() == [1, 3]


@pytest.mark.parametrize(
    "name,payload,match",
    [
        ("extract.parquet", b"ID\n0001\n", "Parquet"),
        ("extract.xlsx", b"ID\n0001\n", "Excel"),
        ("extract.csv", b"PAR1contentsPAR1", "Parquet"),
        ("extract.xls", b"", r"Save it as \.xlsx or CSV"),
        ("extract.xlsb", b"", r"Save it as \.xlsx or CSV"),
        ("extract.xlsx", bytes.fromhex("D0 CF 11 E0 00"), "password"),
        ("extract.json", b"", "kind of file"),
    ],
)
def test_source_suffix_matches_bytes(tmp_path, name, payload, match):
    path = tmp_path / name
    path.write_bytes(payload)
    with pytest.raises(InputError, match=match):
        read_source(path)


def test_csv_preserves_bom_in_data_cell(tmp_path):
    path = tmp_path / "extract.csv"
    path.write_text("ID,Rate\n\ufeff0001,0.1\n", encoding="utf-8")
    assert read_source(path).frame.row(0) == ("\ufeff0001", "0.1")


def test_parquet_hash_and_parse_use_the_same_bytes(tmp_path, monkeypatch):
    path = tmp_path / "extract.parquet"
    pl.DataFrame({"ID": ["0001"]}).write_parquet(path)
    original = path.read_bytes()
    parquet_file = pq.ParquetFile

    def change_source(snapshot):
        path.write_bytes(b"replaced extract")
        return parquet_file(snapshot)

    monkeypatch.setattr(pq, "ParquetFile", change_source)
    table = read_source(path)
    assert table.frame.row(0) == ("0001",)
    assert table.sha256 == hashlib.sha256(original).hexdigest()
    assert table.size == len(original)


def test_invalid_quotes_do_not_turn_multicolumn_csv_into_one_column(tmp_path):
    path = tmp_path / "extract.csv"
    path.write_bytes(b'ID,Note\n0001,"unfinished\n')
    with pytest.raises(InputError, match="quoting"):
        read_source(path)
