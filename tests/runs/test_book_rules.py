"""One book gives one verdict: stored as CSV or Parquet, in any row groups, read in any batches.

Every comparison is of the whole diagnosis: rule, place, count, sample and message text.
"""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

from avk.api import InputError, check, diagnose, run
from avk.demo.generate import generate
from avk.inputs.book import DayMonthRule, UniqueIdentifierRule, near_names
from avk.inputs.validation import SingleValueRule
from avk.products.term.validation import TermPolicyValidator
from avk.runs.check import _Spool
from avk.runs.partition import partitioned

START = "Policy Start Date"
TERM_YEARS = "Policy Term (Years)"


class Book:
    """One demo book, edited, as a CSV file and as a Parquet text file with small row groups."""

    def __init__(self, folder: Path, product: str, count: int = 8) -> None:
        self.folder = folder
        path = generate(folder, product, count, 209)
        self.config = json.loads(path.read_text())
        self.entry = next(
            entry
            for entry in self.config["Inputs"]["Replace"].values()
            if Path(entry["Path"]).name == "policies.csv"
        )
        self.frame = pl.read_csv(self.entry["Path"], infer_schema_length=0)

    def set(self, cells: dict[str, dict[int, str]]) -> "Book":
        """Change cells, by column and row (from 0)."""
        for column, values in cells.items():
            series = self.frame[column].to_list()
            for row, value in values.items():
                series[row] = value
            self.frame = self.frame.with_columns(pl.Series(column, series, dtype=pl.String))
        return self

    def write(self, source: str, batch: int = 8192) -> Path:
        path = self.folder / f"book.{source}"
        if source == "csv":
            self.frame.write_csv(path)
        else:
            self.frame.write_parquet(path, row_group_size=3)
        self.entry.update(Path=str(path), Source=source)
        self.config["Batch_Size"] = batch
        target = self.folder / f"{source}-{batch}.json"
        target.write_text(json.dumps(self.config))
        return target

    def verdict(self, source: str, batch: int = 8192) -> dict:
        result = diagnose(self.write(source, batch)).to_dict(reveal=True)
        for item in result["findings"]:
            item["file"] = None
        return result

    def one_verdict(self, batches: tuple[int, ...] = (1, 3, 8192)) -> list[dict]:
        """The findings, after asserting that storage and batches do not change them."""
        whole = self.verdict("csv")
        for batch in batches:
            assert self.verdict("parquet", batch) == whole
        return [item for item in whole["findings"] if item["severity"] == "error"]


def test_row_faults_of_different_batches_are_reported_together(tmp_path):
    book = Book(tmp_path, "TERM").set(
        {
            "Age at Policy Start": {1: "31.5", 6: "40.5"},
            "Premium Amount": {4: "-1"},
            TERM_YEARS: {7: "2.5"},
        }
    )
    found = book.one_verdict()
    assert [(item["column"], item["count"], item["row"]) for item in found] == [
        ("Age at Policy Start", 2, 2),
        ("Premium Amount", 1, 5),
        (TERM_YEARS, 1, 8),
    ]
    assert {item["total"] for item in found} == {8}
    assert "2 row(s) are not, first at data row 2" in found[0]["message"]


def test_duplicates_within_and_across_batches(tmp_path):
    book = Book(tmp_path, "TERM")
    numbers = book.frame["Policy Number"].to_list()
    book.set({"Policy Number": {1: numbers[0], 7: numbers[0], 6: numbers[2]}})
    [found] = book.one_verdict((1, 2, 3, 7, 8192))
    assert (found["code"], found["count"], found["total"]) == ("policy.duplicate_id", 3, 8)
    assert [item["row"] for item in found["sample"]] == [2, 7, 8]


def test_a_duplicate_and_a_bad_value_are_both_reported(tmp_path):
    book = Book(tmp_path, "TERM")
    numbers = book.frame["Policy Number"].to_list()
    book.set({"Policy Number": {7: numbers[0]}, "Premium Amount": {3: "x"}})
    assert {item["code"] for item in book.one_verdict()} == {
        "policy.duplicate_id",
        "value.not_numeric",
    }


def test_matured_rows_wait_for_the_row_rules(tmp_path):
    matured = {START: {0: "2000-01-01"}, TERM_YEARS: {0: "1"}, "Premium Payment Term": {0: "1"}}
    book = Book(tmp_path, "TERM").set(matured)
    [found] = book.one_verdict()
    assert (found["code"], found["row"]) == ("policy.matured", 1)
    [found] = book.set({"Premium Amount": {6: "-5"}}).one_verdict()
    assert (found["code"], found["row"]) == ("value.out_of_range", 7)


def test_a_table_fault_waits_for_the_row_rules(tmp_path):
    book = Book(tmp_path, "TERM").set({"Distribution Channel": {0: "77", 5: "78"}})
    [found] = book.one_verdict()
    assert (found["code"], found["count"], found["row"]) == ("basis.unknown_key", 2, 1)
    [found] = book.set({"Premium Amount": {6: "-5"}}).one_verdict()
    assert found["code"] == "value.out_of_range"


def test_table_faults_of_one_book_are_reported_together(tmp_path):
    """Preparation of a whole book must not stop at a fault that another batch would not have."""
    book = Book(tmp_path, "TERM").set(
        {
            "Distribution Channel": {6: "77"},
            "Age at Policy Start": {1: "0"},
            START: {1: "2027-01-01"},
        }
    )
    faults = {(item["code"], item["count"], item["row"]) for item in book.one_verdict((1, 2, 3))}
    assert faults == {("basis.unknown_key", 1, 7), ("basis.age_outside_table", 1, 2)}


def test_an_empty_book(tmp_path):
    book = Book(tmp_path, "TERM")
    book.frame = book.frame.clear()
    [found] = book.one_verdict((1, 8192))
    assert (found["code"], found["total"]) == ("policy.empty", 0)


def test_missing_columns_count_the_rows_of_the_book(tmp_path):
    book = Book(tmp_path, "TERM")
    book.frame = book.frame.drop("Premium Amount", "Gender")
    [found] = book.one_verdict((1, 3))
    assert (found["code"], found["count"], found["total"]) == ("policy.missing_column", 8, 8)


def test_a_rule_of_the_book_comes_before_the_tables(tmp_path, monkeypatch):
    rule = SingleValueRule("policies_term", "Gender", "Split the book.")
    monkeypatch.setattr(TermPolicyValidator, "book_rules", lambda self: (replace(rule),))
    book = Book(tmp_path, "TERM").set({"Distribution Channel": {0: "77"}})
    book.set({"Gender": {0: "M", 1: "F"}})
    [found] = book.one_verdict((1, 3))
    assert found["code"] == "book.mixed_value"


def test_unrequested_products_are_a_row_rule(tmp_path):
    book = Book(tmp_path, "TERM").set({"Distribution Channel": {6: "77"}})
    book.frame = book.frame.with_columns(pl.lit("TERM").alias("Product Code"))
    [found] = book.set({"Product Code": {1: "OTHER"}}).one_verdict((1, 3))
    assert (found["code"], found["count"], found["row"]) == ("product.not_requested", 1, 2)
    book.frame = book.frame.drop("Gender")
    [found] = book.one_verdict((1, 3))
    assert found["code"] == "policy.missing_column"


def test_an_extension_without_a_duplicate_message_reports_once(tmp_path, monkeypatch):
    monkeypatch.setattr(TermPolicyValidator, "duplicate_template", lambda self: None)
    book = Book(tmp_path, "TERM")
    number = book.frame["Policy Number"][0]
    book.set({"Policy Number": {1: number, 7: number}})
    for source, batch in (("csv", 8192), ("parquet", 8192), ("parquet", 3)):
        [found] = [f for f in book.verdict(source, batch)["findings"] if f["severity"] == "error"]
        assert (found["code"], found["count"]) == ("policy.duplicate_id", 2)


def test_dictionary_text_is_read_as_text(tmp_path):
    book = Book(tmp_path, "TERM").set({"Sum Assured": {2: "1,5"}})
    path = book.write("parquet", 3)
    encoded = book.frame.with_columns(pl.col("Sum Assured", "Gender").cast(pl.Categorical))
    encoded.write_parquet(tmp_path / "book.parquet", row_group_size=3)
    [found] = [item for item in diagnose(path).findings if item.severity == "error"]
    assert (found.code, found.row) == ("value.ambiguous_grouping", 3)


def test_a_status_of_spaces_is_blank_in_any_batch(tmp_path):
    book = Book(tmp_path, "TERM").set({"Policy Status": {2: " ", 5: ""}})
    for source, batch in (("csv", 8192), ("parquet", 1), ("parquet", 3)):
        status = check(book.write(source, batch)).points.frame["Policy_Status"]
        assert status.cast(pl.Float64).fill_nan(None).null_count() == 2


def test_a_value_beyond_its_type_is_not_quoted(tmp_path):
    book = Book(tmp_path, "TERM").set({"Age at Policy Start": {2: "123456789123456789123"}})
    [found] = book.one_verdict((1, 3))
    assert "cannot prepare model points" in found["message"]
    assert "12345" not in json.dumps(found)


def test_a_failed_spool_closes_its_file(tmp_path, monkeypatch):
    def refuse(*args):
        raise OSError("no space")

    points = check(Book(tmp_path, "TERM", 4).write("csv")).points
    spool = _Spool(SimpleNamespace(temporary=lambda: tmp_path / "spool"))
    monkeypatch.setattr("pyarrow.ipc.new_file", refuse)
    with pytest.raises(OSError, match="no space"):
        spool.write(points)
    handle = spool._handle
    spool.close()
    assert handle.closed


def test_warnings_of_several_batches_are_one_warning(tmp_path):
    book = Book(tmp_path, "TERM").set({"Premium Amount": {1: "0", 6: "0"}})
    assert book.one_verdict() == []
    warnings = [
        item for item in book.verdict("parquet", 2)["findings"] if item["code"] == "value.zero"
    ]
    assert [(item["count"], item["total"], item["row"]) for item in warnings] == [(2, 8, 2)]


def test_other_row_orders_change_only_places(tmp_path):
    book = Book(tmp_path, "TERM").set(
        {"Age at Policy Start": {1: "31.5", 6: "40.5"}, "Premium Amount": {4: "-1"}}
    )

    def facts(found):
        return {(item["code"], item["column"], item["count"], item["total"]) for item in found}

    before = facts(book.one_verdict((2,)))
    book.frame = book.frame.reverse()
    assert facts(book.one_verdict((2,))) == before


def test_a_passing_book_is_prepared_alike(tmp_path):
    book = Book(tmp_path, "TERM")
    whole = check(book.write("csv")).points
    for batch in (1, 3, 8192):
        points = check(book.write("parquet", batch)).points
        assert points.fields == whole.fields
        for name in whole.fields:
            assert points.frame[name].cast(pl.Float64).equals(whole.frame[name].cast(pl.Float64))


def test_rows_of_a_shared_file_count_from_its_first_row(tmp_path):
    """Two products in one file: the rider's third row is the file's seventh."""
    riders = ("ACCIDENTAL_DEATH_RIDER", "CRITICAL_ILLNESS_RIDER")
    path = generate(tmp_path, riders[0], 4, 209)
    other = generate(tmp_path / "other", riders[1], 4, 209)
    config = json.loads(path.read_text())
    frames = [
        pl.read_csv(source.parent / "policies.csv", infer_schema_length=0)
        for source in (path, other)
    ]
    first, second = (
        frame.with_columns(
            pl.lit(code).alias("Product Code"),
            (pl.lit(code[0]) + pl.col("Policy Number")).alias("Policy Number"),
        )
        for code, frame in zip(riders, frames, strict=True)
    )
    second = second.with_columns(
        pl.when(pl.int_range(pl.len()) == 2)
        .then(pl.lit("31.5"))
        .otherwise(pl.col("Age at Policy Start"))
        .alias("Age at Policy Start")
    )
    shared = pl.concat([first.head(2), second, first.tail(2)], how="diagonal_relaxed")
    shared.write_csv(tmp_path / "shared.csv")
    replaced = config["Inputs"]["Replace"]
    for name, entry in json.loads(other.read_text())["Inputs"]["Replace"].items():
        replaced.setdefault(name, entry)
    for name, entry in replaced.items():
        if Path(entry["Path"]).name == "policies.csv":
            replaced[name] = {"Path": str(tmp_path / "shared.csv")}
    config["Products_to_run"] = list(riders)
    path.write_text(json.dumps(config))
    result = diagnose(path)
    [found] = [item for item in result.findings if item.severity == "error"]
    assert (found.product, found.column, found.row) == (riders[1], "Age at Policy Start", 5)
    assert found.policy_id == "C" + frames[1]["Policy Number"][2]
    assert "first at data row 5" in found.message
    assert Path(found.file).name == "shared.csv"


# Dates and column names -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("written", "flagged"),
    [
        (["05/03/2020", "01/01/2021", "7-8-2021"], [1, 3]),
        (["05/03/2020", "25/03/2020", "07/08/2021"], []),
        (["2020-03-05", "2020-08-07", None], []),
        (["05/05/2020", "bad", ""], []),
    ],
)
@pytest.mark.parametrize("size", [1, 2, 3])
def test_dates_readable_either_way(written, flagged, size):
    frame = pl.DataFrame({"Policy Number": ["a", "b", "c"], START: written})
    rule = DayMonthRule(START)
    for first in range(0, 3, size):
        rule.observe(frame.slice(first, size), first + 1)
    found = rule.issues()
    assert [item.row for finding in found for item in finding.sample] == flagged
    assert all(finding.severity == "warning" and finding.total == 3 for finding in found)


def test_real_dates_are_never_ambiguous():
    frame = pl.DataFrame({START: ["2020-03-05"]}).with_columns(pl.col(START).str.to_date())
    rule = DayMonthRule(START)
    rule.observe(frame, 1)
    assert rule.issues() == []


def test_an_ambiguous_start_date_is_a_warning_of_the_check(tmp_path):
    book = Book(tmp_path, "TERM", 4)
    book.frame = book.frame.with_columns(pl.lit("05/03/2022").alias(START))
    result = book.verdict("parquet", 2)
    assert result["ok"] and result == book.verdict("csv")
    [found] = [item for item in result["findings"] if item["code"] == "value.ambiguous_date"]
    assert (found["count"], found["total"], found["row"]) == (4, 4, 1)


@pytest.mark.parametrize("source", ["csv", "parquet"])
@pytest.mark.parametrize("name", ["Gender ", "Gender"])
def test_a_repeated_column_is_refused(tmp_path, source, name):
    book = Book(tmp_path, "TERM", 4)
    path = book.write(source)
    if source == "csv":
        text = (tmp_path / "book.csv").read_text().splitlines()
        lines = [f"{text[0]},{name}", *(f"{line},M" for line in text[1:])]
        (tmp_path / "book.csv").write_text("\n".join(lines))
    else:
        if name == "Gender":
            pytest.skip("a Parquet writer cannot repeat a name exactly")
        book.frame.with_columns(pl.lit("M").alias(name)).write_parquet(tmp_path / "book.parquet")
    with pytest.raises(InputError, match="'Gender'") as caught:
        check(path)
    [found] = [item for item in caught.value.findings if item.severity == "error"]
    assert (found.code, found.column) == ("policy.repeated_column", "Gender")


def test_a_near_miss_of_a_column_name_is_pointed_out(tmp_path):
    book = Book(tmp_path, "TERM", 4)
    book.frame = book.frame.rename({"Premium Amount": "premium_amount"})
    result = diagnose(book.write("csv"))
    [found] = [item for item in result.findings if item.severity == "error"]
    assert (found.code, found.column) == ("policy.missing_column", "Premium Amount")
    assert "Found 'premium_amount'" in found.action


def test_near_names():
    assert near_names(["Policy Number"], ["policy_number", "Policy No", "Policy  Number"]) == [
        "policy_number",
        "Policy  Number",
    ]


# The identifier index ---------------------------------------------------------------------


@pytest.mark.parametrize("size", [1, 2, 5, 20])
def test_identifiers_are_compared_as_written(size):
    values = ["0001", "1", None, " ", " ", "1 ", "0001", "2", "1", "1", "0001"]
    frame = pl.DataFrame({"Policy Number": values})
    rule = UniqueIdentifierRule("Policy Number", "{count} of {total}, first at {row}")
    try:
        for first in range(0, frame.height, size):
            rule.observe(frame.slice(first, size), first + 1)
        [found] = rule.issues()
        assert found.count == 4
        assert [item.row for item in found.sample] == [7, 9, 10, 11]
        probe = pl.Series(["1", "01", None, "2"])
        assert rule.contains(probe).to_list() == [True, False, False, True]
    finally:
        rule.close()


def test_the_index_holds_more_numbers_than_one_lookup():
    frame = pl.DataFrame({"Policy Number": [f"P{number}" for number in range(5000)]})
    rule = UniqueIdentifierRule("Policy Number", "duplicate")
    try:
        rule.observe(frame, 1)
        rule.observe(frame.slice(100, 2500), 5001)
        [found] = rule.issues()
        assert (found.count, found.row) == (2500, 5001)
        assert rule.contains(frame["Policy Number"]).all()
    finally:
        rule.close()


class Untouched:
    """A shard's partition that no run may reach."""

    def product(self, *_):
        raise AssertionError("nothing may be projected")

    projection = product


def test_every_shard_checks_the_whole_book(tmp_path):
    """A shard projects some blocks, but its run passes the same gate over every row."""
    path = Book(tmp_path, "TERM", 4).set({"Premium Amount": {3: "-5"}}).write("parquet", 1)
    with partitioned(Untouched()), pytest.raises(InputError, match="'Premium Amount'"):
        run(path)
