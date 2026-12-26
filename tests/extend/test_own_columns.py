"""Policy columns that a new product declares: the declaration, the check of the book, the import
and the formulas."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from avk import api
from avk.extend.column_file import parse_columns, read_columns
from avk.extend.create import BASES, new_package
from avk.extend.own_columns import PolicyColumn, column_issues
from avk.onboarding.contracts import policy_contract
from avk.onboarding.converting import convert
from avk.onboarding.mapping import answer
from avk.onboarding.proposal import propose
from avk.onboarding.reading import read_source
from avk.onboarding.tables import book_tables, has_tables, table_contract
from avk.runtime.errors import ConfigError, InputError

WAITING = PolicyColumn(
    "Waiting Months",
    "months",
    "Months from the policy start in which a death is not paid.",
    maximum=60,
    default=0,
)
GENDER = PolicyColumn(
    "Second Life Gender", "choice", "The gender of the second life.", {1: "Male", 2: "Female"}
)
SHARE = PolicyColumn("Second Life Share", "fraction", "The part of the cover for the second life.")
COLUMNS = (WAITING, GENDER, SHARE)


@pytest.mark.parametrize(
    ("given", "told"),
    [
        ({"name": "waiting"}, "words that start with a capital"),
        ({"type": "date"}, "the type is one of amount, number"),
        ({"description": " "}, "one sentence"),
        ({"type": "choice"}, "a choice needs its values"),
        ({"values": {"1": "Yes"}}, "only a choice has them"),
        ({"type": "choice", "values": {"one": "Yes"}}, "each value is a whole number"),
        ({"minimum": 5, "maximum": 1}, "above the maximum"),
        ({"default": 1.5}, "the default 1.5 is not a whole number of 0 or more"),
        ({"default": float("nan")}, "are numbers"),
        ({"unit": "days"}, "unit is not known"),
    ],
)
def test_a_faulty_description_is_refused_in_words(given: dict, told: str) -> None:
    usual = {"name": "Waiting Months", "type": "months", "description": "Months without cover."}
    with pytest.raises(ConfigError, match=told):
        parse_columns({"column": [usual | given]})


def test_a_description_is_read_from_its_file_and_written_as_code(tmp_path: Path, trial) -> None:
    file = tmp_path / "columns.toml"
    file.write_text(
        '[[column]]\nname = "Second Life Gender"\ntype = "choice"\n'
        'description = "The gender of the second life."\nvalues = { 1 = "Male", 2 = "Female" }\n',
        encoding="utf-8",
    )
    assert read_columns(file) == (GENDER,)
    folder = new_package(tmp_path, "two-lives", "TERM", columns=COLUMNS)
    factory = trial(folder)
    assert factory.own_columns == COLUMNS
    assert factory.definition().FIELDS[-3:] == (
        "Waiting_Months",
        "Second_Life_Gender",
        "Second_Life_Share",
    )


def test_a_name_of_the_starting_product_is_refused(tmp_path: Path, trial) -> None:
    taken = PolicyColumn("Sum Assured", "amount", "A second cover.")
    with pytest.raises(ConfigError, match="has a column like 'Sum Assured' already"):
        new_package(tmp_path, "twice", "TERM", columns=[taken])
    folder = new_package(tmp_path, "unread", "TERM", columns=[WAITING])
    formulas = next(folder.glob("src/*/formulas.py"))
    formulas.write_text(formulas.read_text("utf-8").replace("Waiting_Months", "Other"), "utf-8")
    with pytest.raises(ConfigError, match="add Waiting_Months to FIELDS of Unread"):
        trial(folder)


def test_every_row_is_checked_and_policy_numbers_stay_masked() -> None:
    frame = pl.DataFrame(
        {
            "Policy Number": ["P1", "P2", "P3", "P4", "P5", "P6"],
            "Waiting Months": ["6", "", "61", "2.5", "x", "1,5"],
            "Second Life Gender": ["1", "2", "3", "", "1", "1"],
        }
    )
    found = {
        (item.column, item.code): item
        for item in column_issues(frame, COLUMNS, "MADE", "Policy Number")
    }
    rows = {key: [place.policy_id for place in item.sample] for key, item in found.items()}
    assert rows == {
        ("Waiting Months", "value.defaulted"): ["P2"],
        ("Waiting Months", "value.out_of_range"): ["P3"],
        ("Waiting Months", "value.not_whole"): ["P4"],
        ("Waiting Months", "value.not_numeric"): ["P5"],
        ("Waiting Months", "value.ambiguous_grouping"): ["P6"],
        ("Second Life Gender", "value.not_accepted"): ["P3"],
        ("Second Life Gender", "value.missing"): ["P4"],
        ("Second Life Share", "policy.missing_column"): ["P1", "P2", "P3", "P4", "P5"],
    }
    assert found["Waiting Months", "value.defaulted"].severity == "warning"
    wrong = found["Second Life Gender", "value.not_accepted"]
    assert wrong.severity == "error"
    assert wrong.message == (
        "MADE: column 'Second Life Gender' must hold 1 (Male) or 2 (Female); "
        "1 row(s), first at data row 3, policies P3"
    )
    assert "P3" not in json.dumps(wrong.to_dict())
    lacking = found["Second Life Share", "policy.missing_column"]
    assert "missing column 'Second Life Share'" in lacking.message
    assert "a number from 0 to 1" in lacking.message


@pytest.mark.parametrize("base", BASES)
def test_every_starting_product_takes_columns(base: str, tmp_path: Path, trial) -> None:
    folder = new_package(tmp_path, "made", base, columns=COLUMNS)
    trial(folder)
    run_file, book = folder / "example" / "run.json", folder / "example" / "policies.csv"
    policies = pl.read_csv(book, infer_schema=False)
    policies = policies.with_columns(pl.lit("0.25").alias("Second Life Share"))
    policies.write_csv(book)
    points = api.check(run_file).points.frame
    assert points["Second_Life_Share"].to_list() == [0.25] * policies.height
    assert points["Waiting_Months"].to_list() == [0.0] * policies.height

    policies.drop("Waiting Months").write_csv(book)
    report = api.check(run_file)
    assert report.points.frame["Waiting_Months"].sum() == 0
    assert "0 is used for every policy" in " ".join(map(str, report.notes))

    policies.drop("Second Life Gender").write_csv(book)
    with pytest.raises(InputError, match="missing column 'Second Life Gender'"):
        api.check(run_file)


@pytest.mark.parametrize("base", BASES)
def test_the_import_asks_for_the_columns(base: str, tmp_path: Path, trial) -> None:
    trial(new_package(tmp_path, "made", base, columns=COLUMNS))
    if has_tables(base):
        first, *others = book_tables("MADE")
        assert not any(f.own for name in others for f in table_contract("MADE", name).fields)
        contract = table_contract("MADE", first)
    else:
        contract = policy_contract("MADE")
    own = {field.name: field for field in contract.fields if field.own}
    assert list(own) == [column.name for column in COLUMNS]
    assert [own[column.name].required for column in COLUMNS] == [False, True, True]
    assert own["Second Life Gender"].values == {1: "Male", 2: "Female"}
    assert own["Waiting Months"].note == (
        "It holds a whole number from 0 to 60. Where it is missing, 0 is used."
    )


def test_an_extract_in_its_own_words_and_units_is_imported(tmp_path: Path, trial) -> None:
    trial(new_package(tmp_path, "made", "TERM", columns=COLUMNS))
    extract = tmp_path / "extract.csv"
    extract.write_text(
        "Policy Number,WAITING_MONTHS,Second Life Gender,second life share\n"
        "P1,1,Female,50\nP2,,Male,25\nP3,2,male,150\n",
        encoding="utf-8",
    )
    source = read_source(extract)
    mapping, questions = propose(source, "MADE")
    assert {"Waiting Months", "Second Life Share"} <= {q.field for q in questions}
    mapping = answer(mapping, "Waiting Months", unit="years")
    mapping = answer(mapping, "Second Life Share", unit="percent")
    contract = policy_contract("MADE")
    wanted = tuple(f for f in contract.fields if f.own or f.name == "Policy Number")
    found = convert(source, mapping, replace(contract, fields=wanted), date(2026, 1, 31))
    assert found.rejected.is_empty(), found.rejections
    assert found.frame.to_dict(as_series=False) == {
        "Policy Number": ["P1", "P2", "P3"],
        "Waiting Months": [12, None, 24],
        "Second Life Gender": [2, 1, 1],
        "Second Life Share": [0.5, 0.25, 1.5],
    }
    # The check of the book, which an import ends with, knows what the product allows.
    issues = column_issues(found.frame, COLUMNS, "MADE", "Policy Number")
    assert [(i.column, i.severity, i.policy_id) for i in issues] == [
        ("Waiting Months", "warning", "P2"),
        ("Second Life Share", "error", "P3"),
    ]
