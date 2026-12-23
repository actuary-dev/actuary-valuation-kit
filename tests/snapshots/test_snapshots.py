"""Database snapshots, on small invented SQLite files."""

import json
import re
import shlex
import shutil
import sqlite3
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from avk.cli import main as avk
from avk.runtime.errors import InputError
from avk.snapshots import acknowledge, take_snapshot, verify_snapshot

pytest.importorskip("sqlalchemy", reason="snapshots need the sql extra")

GUIDE = Path(__file__).parents[2] / "docs" / "inputs" / "database-snapshots.md"
SECRET = "hunter2-very-secret"
ROWS = [
    ("P3", 300.25, "30.10", "2020-03-01", "2025-12-30 08:00:00", None),
    ("P1", 100.5, "10.10", "2020-01-01", "2025-12-01 08:00:00", "north"),
    ("P2", 200.0, "20.10", "2020-02-01", "2025-12-31 23:59:59", "south"),
    ("P4", 400.0, "40.10", "2020-04-01", "2026-01-01 00:00:00", "west"),
]

type Request = dict[str, Any]
type Take = Callable[..., Any]


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / f"{SECRET}.db"
    with sqlite3.connect(path) as made:
        made.execute(
            "CREATE TABLE policies (number TEXT, cover REAL, premium TEXT, "
            "start TEXT, changed TEXT, region TEXT)"
        )
        made.executemany("INSERT INTO policies VALUES (?,?,?,?,?,?)", ROWS)
        made.execute("CREATE TABLE funds (code INTEGER, active INTEGER)")
        made.executemany("INSERT INTO funds VALUES (?,?)", [(2, 0), (1, 1)])
    made.close()
    monkeypatch.setenv("POLICY_DATABASE", f"sqlite:///{path.as_posix()}")
    return path


@pytest.fixture
def request_() -> Request:
    return {
        "schema": "avk.snapshot-request/1",
        "name": "Invented policies",
        "connection": "POLICY_DATABASE",
        "tables": [
            {
                "name": "policies_term",
                "table": "policies",
                "key": ["number"],
                "columns": {
                    "number": {"type": "text"},
                    "cover": {"type": "number"},
                    "premium": {"type": "decimal", "scale": 2},
                    "start": {"type": "date"},
                    "changed": {"type": "timestamp"},
                    "region": {"type": "text", "nullable": True},
                },
                "watermark": {"column": "changed", "upto": "2025-12-31 23:59:59"},
                "expected_rows": 3,
                "totals": {"premium": "60.30", "cover": 600.75},
            }
        ],
    }


@pytest.fixture
def take(tmp_path: Path, database: Path) -> Take:
    def run(request: Request, out: str = "snapshot") -> Any:
        path = tmp_path / "request.json"
        path.write_text(json.dumps(request), encoding="utf-8")
        return take_snapshot(path, tmp_path / out)

    return run


def change(database: Path, statement: str) -> None:
    with sqlite3.connect(database) as open_database:
        open_database.execute(statement)
    open_database.close()


def receipt(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "receipt.json").read_text(encoding="utf-8"))


def test_a_snapshot_holds_the_rows_in_key_order_with_their_types(take, request_):
    taken = take(request_)
    frame = pl.read_parquet(taken.folder / "policies_term.parquet")
    assert frame["number"].to_list() == ["P1", "P2", "P3"]
    assert frame["premium"].to_list() == [Decimal("10.10"), Decimal("20.10"), Decimal("30.10")]
    assert frame["start"].to_list()[0] == date(2020, 1, 1)
    assert frame["changed"].to_list()[2] == datetime(2025, 12, 30, 8)
    assert frame["region"].to_list() == ["north", "south", None]
    assert frame.schema["cover"] == pl.Float64
    assert verify_snapshot(taken.folder).ok


def test_the_receipt_says_what_was_read_and_what_held(take, request_):
    found = receipt(take(request_).folder)
    (table,) = found["tables"]
    assert table["rows"] == 3
    assert table["watermark"] == {
        "column": "changed",
        "upto": "2025-12-31 23:59:59",
        "highest": "2025-12-31 23:59:59",
        "left_out": 1,
    }
    checks = {item["name"]: item for item in table["controls"]}
    assert checks["rows"]["result"] == checks["premium"]["result"] == "agrees"
    assert (checks["premium"]["found"], checks["premium"]["exact"]) == ("60.30", True)
    assert (checks["cover"]["found"], checks["cover"]["exact"]) == ("600.75", False)
    assert found["read_only"]["enforced"] is True
    assert found["one_view"]["held"] is True
    assert found["database"] == {"kind": "sqlite", "connection": "POLICY_DATABASE"}
    assert found["taken_at"].endswith("+00:00")
    assert re.fullmatch("[0-9a-f]{64}", found["request_sha256"])
    assert found["package_version"]


def test_a_control_that_is_not_given_is_never_shown_as_passed(take, request_):
    del request_["tables"][0]["expected_rows"], request_["tables"][0]["totals"]
    (table,) = receipt(take(request_).folder)["tables"]
    checks = {item["name"]: item for item in table["controls"]}
    assert {name: item["result"] for name, item in checks.items()} == {
        "rows": "not given",
        "premium": "not given",
        "cover": "not given",
    }
    assert checks["premium"]["found"] == "60.30"


def test_the_same_request_gives_the_same_bytes(take, request_, database):
    first = take(request_, "one")
    change(
        database, "INSERT INTO policies VALUES ('P5',1,'1','2020-01-01','2026-02-01 00:00:00','')"
    )
    second = take(request_, "two")
    name = "policies_term.parquet"
    assert (first.folder / name).read_bytes() == (second.folder / name).read_bytes()
    assert receipt(second.folder)["tables"][0]["watermark"]["left_out"] == 2
    assert first.content_sha256 == second.content_sha256


def test_no_table_is_changed_by_a_snapshot(take, request_, database):
    before = database.read_bytes()
    take(request_)
    assert database.read_bytes() == before


@pytest.mark.parametrize(
    "statement, message",
    [
        ("DELETE FROM policies", "one SELECT"),
        ("SELECT * FROM policies; DELETE FROM policies", "one SELECT"),
        ("WITH a AS (SELECT 1) INSERT INTO policies SELECT * FROM a", "INSERT"),
        ("SELECT * INTO copy FROM policies", "INTO"),
        ("SELECT * FROM policies -- all of them", "comment"),
        ("SELECT * FROM policies /*! , funds */", "comment"),
        (r"SELECT 'a\' FROM policies", "backslash"),
        ("SELECT * FROM policies FOR UPDATE", "UPDATE"),
        ("PRAGMA user_version", "one SELECT"),
        ("SELECT 'open FROM policies", "quote"),
    ],
)
def test_a_statement_that_is_not_one_select_is_refused(
    take, request_, tmp_path, statement, message
):
    request_["tables"][0]["select"] = statement
    del request_["tables"][0]["table"]
    with pytest.raises(InputError, match=message):
        take(request_)
    assert not (tmp_path / "snapshot").exists()


@pytest.mark.parametrize("quote", ["$$", "$a$"])
def test_a_text_in_dollar_signs_cannot_hide_a_second_statement(take, request_, quote):
    """PostgreSQL reads three statements here; with the plain quotes alone there is one."""
    table = request_["tables"][0]
    del table["table"]
    table["select"] = f"SELECT {quote}'{quote}; DELETE FROM policies; SELECT {quote}'{quote}"
    with pytest.raises(InputError, match="dollar signs"):
        take(request_)


def test_an_integer_watermark_over_other_values_is_named(take, request_, database):
    """SQLite sorts a text after every number, so it counts as above the limit."""
    with sqlite3.connect(database) as made:
        made.execute("INSERT INTO funds VALUES ('x7', 1)")
    made.close()
    request_["tables"] = [
        {
            "name": "funds",
            "table": "funds",
            "key": ["code"],
            "columns": {"code": {"type": "integer"}, "active": {"type": "boolean"}},
            "watermark": {"column": "code", "upto": 2},
        }
    ]
    with pytest.raises(InputError, match="above the limit that is not an integer"):
        take(request_)


def test_a_value_that_would_lose_digits_is_refused(take, request_, database):
    with sqlite3.connect(database) as made:
        made.execute("CREATE TABLE fine (id INTEGER, amount, at TEXT)")
        made.execute("INSERT INTO fine VALUES (1, ?, '2025-01-01 00:00:00.1234567')", (2**53 + 1,))
    made.close()
    columns = {"id": {"type": "integer"}, "amount": {"type": "number"}, "at": {"type": "timestamp"}}
    request_["tables"] = [{"name": "fine", "table": "fine", "key": ["id"], "columns": columns}]
    with pytest.raises(InputError) as info:
        take(request_)
    assert "cannot hold exactly" in str(info.value) and "microsecond" in str(info.value)


def test_a_decimal_column_without_any_value_has_a_total_of_zero(take, request_, database):
    with sqlite3.connect(database) as made:
        made.execute("CREATE TABLE bare (id INTEGER, amount TEXT)")
        made.execute("INSERT INTO bare VALUES (1, NULL)")
    made.close()
    amount = {"type": "decimal", "scale": 2, "nullable": True}
    request_["tables"] = [
        {
            "name": "bare",
            "table": "bare",
            "key": ["id"],
            "columns": {"id": {"type": "integer"}, "amount": amount},
            "totals": {"amount": "0"},
        }
    ]
    control = take(request_).receipt["tables"][0]["controls"][1]
    assert (control["result"], Decimal(control["found"])) == ("agrees", 0)


def test_a_select_may_name_quoted_words_and_end_with_a_semicolon(take, request_):
    table = request_["tables"][0]
    del table["table"]
    table["select"] = (
        "WITH mine AS (SELECT * FROM policies WHERE region IS NOT 'delete; update') "
        'SELECT number, cover, premium, start, changed, region AS "region" FROM mine;'
    )
    assert receipt(take(request_).folder)["tables"][0]["rows"] == 3


@pytest.mark.parametrize(
    "edit, message",
    [
        ("extra", "not in the contract: region"),
        ("missing", "does not return: agent"),
        ({"totals": {}, "columns.cover": {"type": "integer"}}, "cover.*integer"),
        ({"columns.cover": {"type": "decimal", "scale": 2}}, "cover.*binary"),
        ({"columns.premium": {"type": "decimal", "scale": 0}}, "premium.*0 decimal"),
        ({"columns.region": {"type": "text"}}, r"region.*1 row\(s\) without a value"),
        ({"columns.start": {"type": "timestamp"}}, "start.*timestamp"),
        ({"columns.number": {"type": "date"}}, "number.*date"),
        ({"expected_rows": 4}, "rows.*expected 4, found 3"),
        ({"totals": {"premium": "60.31"}}, "premium.*expected 60.31, found 60.30"),
        ({"totals": {"cover": 600.0}}, "cover.*expected 600.0, found 600.75"),
        ({"key": ["region"]}, "key"),
        ({"totals": {"region": 1}}, "region"),
        ({"watermark": {"column": "changed", "upto": "31/12/2025"}}, "changed.*timestamp"),
        ({"watermark": {"column": "changed", "upto": "2025-12-31T23:59:59"}}, "written"),
    ],
)
def test_what_breaks_the_contract_stops_the_snapshot(take, request_, tmp_path, edit, message):
    table = request_["tables"][0]
    if edit == "missing":
        table["columns"]["agent"] = {"type": "text"}
    elif edit == "extra":
        del table["columns"]["region"]
    else:
        for name, value in edit.items():
            outer, _, inner = name.partition(".")
            if inner:
                table[outer][inner] = value
            else:
                table[outer] = value
    with pytest.raises(InputError, match=message) as caught:
        take(request_)
    assert "policies_term" in str(caught.value)
    assert not {"P1", "north"} & set(re.findall(r"\w+", str(caught.value)))
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "hunter2-very-secret.db",
        "request.json",
    ]


@pytest.mark.parametrize(
    "statement, message",
    [
        ("INSERT INTO policies SELECT * FROM policies WHERE number = 'P1'", "2 row.* share a key"),
        ("UPDATE policies SET number = NULL WHERE number = 'P1'", "number.*without a value"),
        ("UPDATE policies SET number = '' WHERE number = 'P1'", "1 row.* without a key"),
        ("UPDATE policies SET changed = NULL WHERE number = 'P1'", "changed.*1 row"),
        ("UPDATE policies SET cover = 9e999 WHERE number = 'P1'", "cover.*number"),
    ],
)
def test_rows_that_cannot_be_trusted_stop_the_snapshot(
    take, request_, database, statement, message
):
    change(database, statement)
    with pytest.raises(InputError, match=message):
        take(request_)


def test_all_tables_are_read_from_one_view(take, request_, database, monkeypatch):
    from avk.snapshots import database as module

    change(database, "PRAGMA journal_mode=WAL")
    request_["tables"].append(
        {
            "name": "funds",
            "table": "funds",
            "key": ["code"],
            "columns": {"code": {"type": "integer"}, "active": {"type": "boolean"}},
        }
    )
    read = module.Database.read

    def interrupted(self, *arguments):
        found = read(self, *arguments)
        change(database, "INSERT INTO funds SELECT MAX(code) + 1, 1 FROM funds")
        return found

    monkeypatch.setattr(module.Database, "read", interrupted)
    taken = take(request_)
    frame = pl.read_parquet(taken.folder / "funds.parquet")
    assert frame.to_dict(as_series=False) == {"code": [1, 2], "active": [True, False]}


def test_the_database_cannot_be_written_through_the_connection(database):
    from avk.snapshots.database import Database

    with (
        Database("POLICY_DATABASE") as opened,
        pytest.raises(InputError, match="readonly|read-only"),
    ):
        opened.run("DELETE FROM policies")


def everything_written(folder: Path) -> str:
    return "\n".join(p.read_bytes().decode("latin-1") for p in folder.rglob("*") if p.is_file())


@pytest.mark.parametrize(
    "address",
    [
        f"sqlite:///C:/nowhere/{SECRET}.db",
        f"mysql+mysqlconnector://reader:{SECRET}@127.0.0.1:1/book",
        f"unknown://reader:{SECRET}@host/book",
        f"reader:{SECRET}",
    ],
)
def test_the_address_is_in_no_error(take, request_, monkeypatch, address):
    monkeypatch.setenv("POLICY_DATABASE", address)
    with pytest.raises(InputError, match="POLICY_DATABASE") as caught:
        take(request_)
    shown = "".join(traceback.format_exception(caught.value))
    assert SECRET not in shown
    assert "reader" not in str(caught.value)


def test_the_address_is_in_no_file_and_no_error_of_a_statement(take, request_):
    taken = take(request_)
    assert SECRET not in everything_written(taken.folder)
    request_["tables"][0]["table"] = "no_such_table"
    with pytest.raises(InputError, match="no_such_table") as caught:
        take(request_, "other")
    assert SECRET not in "".join(traceback.format_exception(caught.value))


def test_an_address_in_the_request_is_refused_without_repeating_it(take, request_):
    request_["connection"] = f"sqlite:///{SECRET}.db"
    with pytest.raises(InputError, match="connection") as caught:
        take(request_)
    assert SECRET not in "".join(traceback.format_exception(caught.value))


def test_a_missing_address_is_named(take, request_, monkeypatch):
    monkeypatch.delenv("POLICY_DATABASE")
    with pytest.raises(InputError, match="environment variable POLICY_DATABASE"):
        take(request_)


@pytest.mark.parametrize(
    "edit, message",
    [
        ({"tables": []}, "tables"),
        ({"schema": "avk.snapshot-request/9"}, "schema"),
        ({"password": "x"}, "password"),
    ],
)
def test_a_request_with_a_mistake_is_named(take, request_, edit, message):
    with pytest.raises(InputError, match=message):
        take(request_ | edit)


@pytest.mark.parametrize("name", ["../policies", "con", "a b", ""])
def test_a_table_name_must_be_a_plain_file_name(take, request_, name):
    request_["tables"][0]["name"] = name
    with pytest.raises(InputError, match="name"):
        take(request_)


def test_an_existing_folder_is_never_replaced(take, request_, tmp_path):
    (tmp_path / "snapshot").mkdir()
    with pytest.raises(InputError, match="already exists"):
        take(request_)


@pytest.mark.parametrize("change_", ["edit", "remove", "add", "receipt"])
def test_a_changed_snapshot_is_not_verified_or_acknowledged(take, request_, change_):
    folder = take(request_).folder
    file = folder / "policies_term.parquet"
    if change_ == "edit":
        file.write_bytes(file.read_bytes() + b"x")
    elif change_ == "remove":
        file.unlink()
    elif change_ == "add":
        (folder / "extra.parquet").write_bytes(b"x")
    else:
        text = (folder / "receipt.json").read_text(encoding="utf-8")
        (folder / "receipt.json").write_text(text.replace('"rows": 3', '"rows": 4'))
    assert not verify_snapshot(folder).ok
    with pytest.raises(InputError, match="not as the receipt says"):
        acknowledge(folder, "B. Lee")
    assert not (folder / "acknowledgement.json").exists()


def test_a_receipt_that_points_outside_the_folder_is_refused(take, request_):
    folder = take(request_).folder
    path = folder / "receipt.json"
    path.write_text(path.read_text().replace("policies_term.parquet", "../request.json"))
    assert not verify_snapshot(folder).ok


def test_the_receipt_digest_can_be_checked_against_the_one_sent_separately(take, request_):
    taken = take(request_)
    assert verify_snapshot(taken.folder, digest=taken.receipt_sha256).ok
    assert not verify_snapshot(taken.folder, digest="0" * 64).ok


def test_a_snapshot_is_acknowledged_once(take, request_):
    folder = take(request_).folder
    first = acknowledge(folder, "B. Lee")
    text = (folder / "acknowledgement.json").read_bytes()
    again = acknowledge(folder, "C. Moss")
    assert (first.new, again.new) == (True, False)
    assert (again.by, again.at) == ("B. Lee", first.at)
    assert (folder / "acknowledgement.json").read_bytes() == text
    assert verify_snapshot(folder).ok


def test_two_acknowledgements_at_once_give_one_record(take, request_):
    folder = take(request_).folder
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(lambda i: acknowledge(folder, f"Person {i}"), range(8)))
    assert sum(item.new for item in found) == 1
    assert len({(item.by, item.at) for item in found}) == 1
    assert sorted(p.name for p in folder.iterdir()) == [
        "acknowledgement.json",
        "policies_term.parquet",
        "receipt.json",
    ]


def test_an_acknowledgement_of_another_receipt_is_refused(take, request_):
    one = take(request_, "one").folder
    acknowledge(one, "B. Lee")
    request_["name"] = "Another"
    two = take(request_, "two").folder
    shutil.copy(one / "acknowledgement.json", two)
    with pytest.raises(InputError, match="another receipt"):
        acknowledge(two, "B. Lee")


def test_the_guide_works_as_written(tmp_path, monkeypatch, capsys):
    """Every code block of the guide, in order, in an empty folder."""
    monkeypatch.chdir(tmp_path)
    blocks = re.findall(
        r"```(\w+)(?: title=\"([^\"]+)\")?\n(.*?)```", GUIDE.read_text("utf-8"), re.S
    )
    assert [kind for kind, _, _ in blocks].count("sh") >= 3
    for kind, title, body in blocks:
        if kind == "json" and title:
            Path(title).write_text(body, encoding="utf-8")
        elif kind == "python":
            exec(compile(body, "guide", "exec"), {})
        elif kind == "sh":
            for command in body.replace("\\\n", " ").splitlines():
                words = shlex.split(command)
                if words[0] == "export":
                    monkeypatch.setenv(*words[1].split("=", 1))
                else:
                    assert words[0] == "avk"
                    assert avk(words[1:]) == 0, capsys.readouterr()
    assert Path("snapshot/acknowledgement.json").exists()
