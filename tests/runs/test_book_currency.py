"""S03 · F04: one Currency per run is a book-wide rule, whatever the batch size or format.

PARTICIPATING and UNIT_LINKED checked Currency inside each validated frame. A Parquet book
is validated batch by batch, so INR, INR, USD, USD passed with Batch_Size 1 or 2 and failed
with 4: a tuning setting changed the population that could be valued. The rule now folds
every batch into bounded state (the first value, a mismatch count, the first mismatching
data row and at most a few distinct values) and decides once the book has been read, with
no second read of the source. CSV, Parquet, every batch size, row order and row-group
layout give the same verdict and the same message, which names the rule, the field, the
affected count, the first data row and the remedy, and echoes no policy value.
"""

import json
from pathlib import Path

import polars as pl
import pytest

from avk.api import InputError, check, preflight, run
from avk.demo.generate import generate
from avk.inputs.validation import SingleValueRule

PRODUCTS = ("UNIT_LINKED", "PARTICIPATING")
TABLES = {"UNIT_LINKED": "policies_ul", "PARTICIPATING": "policies_par"}
MIXED = ["INR", "INR", "USD", "USD"]


def _books(tmp_path, product, currencies, *, row_group=None):
    """The demo run file with its policy table as CSV and as Parquet, currencies replaced."""
    path = generate(tmp_path, product, len(currencies), 209)
    cfg = json.loads(path.read_text())
    entry = next(
        v for v in cfg["Inputs"]["Replace"].values() if Path(v["Path"]).name == "policies.csv"
    )
    frame = pl.read_csv(entry["Path"], infer_schema_length=None).with_columns(
        pl.Series("Currency", currencies)
    )
    csv, parquet = tmp_path / "book.csv", tmp_path / "book.parquet"
    frame.write_csv(csv)
    frame.write_parquet(parquet, row_group_size=row_group)

    def config(source, batch):
        entry.update(Path=str(csv if source == "csv" else parquet), Source=source)
        cfg["Batch_Size"] = batch
        target = tmp_path / f"{source}-{batch}.json"
        target.write_text(json.dumps(cfg))
        return target

    return config


def _message(path) -> str:
    with pytest.raises(InputError) as caught:
        check(path)
    return str(caught.value)


@pytest.mark.parametrize("product", PRODUCTS)
@pytest.mark.parametrize("currencies", [MIXED, MIXED[::-1]], ids=["inr-first", "usd-first"])
def test_mixed_currency_fails_for_every_source_and_batch(tmp_path, product, currencies):
    config = _books(tmp_path, product, currencies)
    messages = {
        (source, batch): _message(config(source, batch))
        for source in ("csv", "parquet")
        for batch in (1, 2, 4)
    }
    assert len(set(messages.values())) == 1, messages
    message = next(iter(messages.values()))
    table = TABLES[product]
    assert message.startswith(f"{table}: a run holds a single Currency;")
    assert "2 of 4 row(s) differ from the Currency of data row 1, first at data row 3" in message
    assert "2 distinct values" in message
    assert "Split the book by Currency" in message
    for value in ("INR", "USD", "UL", "PAR0"):
        assert value not in message.split(";", 1)[1]


@pytest.mark.parametrize("product", PRODUCTS)
@pytest.mark.parametrize("row_group", [1, 3])
def test_row_groups_do_not_change_the_verdict(tmp_path, product, row_group):
    config = _books(tmp_path, product, MIXED, row_group=row_group)
    for batch in (1, 2, 4, 8192):
        assert "a run holds a single Currency" in _message(config("parquet", batch))


@pytest.mark.parametrize("product", PRODUCTS)
def test_one_currency_passes_for_every_source_and_batch(tmp_path, product):
    config = _books(tmp_path, product, ["INR"] * 4, row_group=1)
    for source in ("csv", "parquet"):
        for batch in (1, 2, 4):
            assert check(config(source, batch)).points.frame.height == 4


@pytest.mark.parametrize("product", PRODUCTS)
def test_execution_and_preflight_agree(tmp_path, product):
    config = _books(tmp_path, product, MIXED)
    path = config("parquet", 1)
    expected = _message(path)
    [failed] = preflight(path)
    assert not failed.ok and failed.message == expected
    with pytest.raises(InputError) as caught:
        run(path)
    assert str(caught.value) == expected


def test_a_folder_of_parquet_files_is_refused(tmp_path):
    """Partitioned (folder) Parquet sources are not supported: refused, never half-read."""
    config = _books(tmp_path, "UNIT_LINKED", MIXED)
    path = config("parquet", 2)
    folder = tmp_path / "partitioned"
    folder.mkdir()
    book = pl.read_parquet(tmp_path / "book.parquet")
    book.head(2).write_parquet(folder / "part-0.parquet")
    book.tail(2).write_parquet(folder / "part-1.parquet")
    cfg = json.loads(path.read_text())
    for entry in cfg["Inputs"]["Replace"].values():
        if entry.get("Path") == str(tmp_path / "book.parquet"):
            entry["Path"] = str(folder)
    path.write_text(json.dumps(cfg))
    with pytest.raises(InputError, match="policies_ul"):
        check(path)


def test_rule_state_is_bounded():
    rule = SingleValueRule("policies", "Currency", "Split the book.")
    first = 1
    for batch in range(200):
        frame = pl.DataFrame({"Currency": [f"C{batch:03}{i}" for i in range(50)]})
        rule.observe(frame, first)
        first += frame.height
    assert len(rule.distinct) <= SingleValueRule.LIMIT
    [issue] = rule.issues()
    assert issue.severity == "error"
    assert "9999 of 10000 row(s) differ" in issue.message
    assert f"at least {SingleValueRule.LIMIT} distinct values" in issue.message
