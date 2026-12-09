"""Policy numbers are identifiers. A CSV book keeps them exactly as written, like Parquet.

`0001` and `1` are two policies, and `000123` is reported as `000123`, in checks, joins
with companion and roll-forward tables, and every output.
"""

import csv
import json
from pathlib import Path

import polars as pl
import pytest

from avk.api import check, run
from avk.demo.generate import generate

# Leading zeros, a quoted-looking number and a plain number that differs only by zeros.
NUMBERS = ["0001", "1", "000123", "0042", "42.0", "7", "007", "1e3"]
IDENTIFIER = {
    "TERM": "Policy Number",
    "ACCIDENTAL_DEATH_RIDER": "Policy Number",
    "CREDIT_LIFE": "Policy ID",
    "PARTICIPATING": "Policy Number",
    "UNIT_LINKED": "Policy Number",
    "NONPAR_SAVINGS": "Policy Number",
    "UNIVERSAL_LIFE": "Policy Number",
}


def _renumber(folder: Path, column: str) -> dict[str, str]:
    """Give every book in the folder the same new numbers, keeping all other text as written.

    A table sharing no number with the policy table, such as a demo's invalid book, keeps its own.
    """
    old = pl.read_csv(folder / "policies.csv", infer_schema_length=0)[column].to_list()
    mapping = dict(zip(old, NUMBERS[: len(old)], strict=True))
    for path in folder.glob("*.csv"):
        frame = pl.read_csv(path, infer_schema_length=0)
        if column in frame.columns and frame[column].is_in(old).any():
            frame.with_columns(pl.col(column).replace_strict(mapping)).write_csv(path)
    return mapping


def _seriatim_numbers(output: Path, product: str) -> list[str]:
    path = output / f"{product}_Base_seriatim_output.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        return [row["Policy_Number"] for row in csv.DictReader(handle)]


# Products that refuse a projection ending before maturity keep their demo horizon.
FULL_HORIZON = {"UNIVERSAL_LIFE"}


def _short(path: Path, product: str = "TERM") -> dict:
    cfg = json.loads(path.read_text())
    if product not in FULL_HORIZON:
        cfg["Projection_Term"] = 2
    path.write_text(json.dumps(cfg))
    return cfg


@pytest.mark.parametrize("product", sorted(IDENTIFIER))
def test_csv_book_keeps_policy_numbers_as_written(tmp_path, product):
    path = generate(tmp_path, product, 8, 209)
    cfg = _short(path, product)
    mapping = _renumber(tmp_path, IDENTIFIER[product])

    check(path)  # "0001" and "1" are distinct policies, so the book is not a duplicate
    run(path)

    output = Path(cfg["Output_path"])
    assert sorted(_seriatim_numbers(output, product)) == sorted(mapping.values())


def test_parquet_and_csv_books_give_identical_outputs(tmp_path):
    path = generate(tmp_path, "TERM", 8, 209)
    cfg = _short(path)
    _renumber(tmp_path, "Policy Number")
    book = tmp_path / "policies.csv"
    parquet = tmp_path / "policies.parquet"
    pl.read_csv(book, schema_overrides={"Policy Number": pl.String}).write_parquet(parquet)

    outputs = {}
    for source, policies in (("csv", book), ("parquet", parquet)):
        cfg["Inputs"]["Replace"]["policies_term"] = {"Source": source, "Path": str(policies)}
        cfg["Output_path"] = str(tmp_path / f"output-{source}")
        path.write_text(json.dumps(cfg))
        run(path)
        outputs[source] = {
            p.name: p.read_bytes() for p in Path(cfg["Output_path"]).glob("*_output.csv")
        }
    assert outputs["csv"] and outputs["csv"] == outputs["parquet"]
    assert "000123" in outputs["csv"]["TERM_Base_seriatim_output.csv"].decode()


def test_roll_forward_matches_policies_by_number_as_written(tmp_path):
    """Opening and closing books are joined on policy numbers; 0001 is not policy 1."""
    generate(tmp_path, "TERM", 8, 209)
    path = tmp_path / "rollforward.json"
    cfg = json.loads(path.read_text())
    _renumber(tmp_path, "Policy Number")

    run(path)

    output = Path(cfg["Output_path"])
    record = json.loads((output / "run_record.json").read_text())
    assert record["status"] == "completed"
    assert (output / "IFRS17_rollforward.csv").is_file()
