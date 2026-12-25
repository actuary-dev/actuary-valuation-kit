"""Studio lists, edits and writes run files of either version, for every product's own
policy identifier, and selects over the whole book."""

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest
import yaml  # type: ignore[import-untyped]

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from avk import api  # noqa: E402
from avk.ui.studio.compose import (  # noqa: E402
    ComposeError,
    Setup,
    TableEdit,
    _short,
    compose,
    valuation_basis,
)
from avk.ui.studio.server import create_app  # noqa: E402
from avk.ui.studio.store import Store  # noqa: E402

pytestmark = pytest.mark.ui

EXTRA = ("IMMEDIATE_ANNUITY", "DEFERRED_ANNUITY", "NONPAR_SAVINGS", "UNIVERSAL_LIFE")


def v2(source: Path) -> Path:
    target = source.with_name(source.stem + "-v2" + source.suffix)
    api.migrate_run_file(source, target)
    return target


@pytest.fixture(scope="module")
def books(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("books")
    found = {}
    for code in (*api.demo_products(), *EXTRA):
        config = api.generate_demo(root / code, code, 12, 209)
        v2(config)
        found[code] = config
    return found


@pytest.fixture(scope="module")
def client(
    books: dict[str, Path], tmp_path_factory: pytest.TempPathFactory
) -> Iterator[TestClient]:
    with TestClient(create_app(tmp_path_factory.mktemp("home"))) as client:
        response = client.post(
            "/api/workspaces", json={"name": "Term", "folder": str(books["TERM"].parent)}
        )
        assert response.status_code == 200, response.text
        yield client


def listed(store: Store, folder: Path) -> dict[str, dict[str, Any]]:
    workspace = store.add_workspace(folder.name, folder)
    return {item["file"]: item for item in store.run_files(workspace)}


def test_both_versions_yaml_and_nested_files_are_listed_and_a_broken_one_says_why(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "book"
    config = api.generate_demo(folder, "TERM", 4, 209)
    v2(config)
    data = json.loads(config.read_text(encoding="utf-8"))
    (folder / "inner").mkdir()
    (folder / "inner" / "run.yml").write_text(yaml.safe_dump(data), encoding="utf-8")
    (folder / "broken.json").write_text(
        json.dumps(data)[:-1] + ', "Run_Type": "Valuation"}', encoding="utf-8"
    )
    (folder / "cut.json").write_text('{\n  "Run_Type": "Valuation",\n', encoding="utf-8")
    (folder / "wrong.yaml").write_text(
        yaml.safe_dump({**data, "Projection_Term": -1}), encoding="utf-8"
    )
    (folder / "notes.json").write_text('{"Title": "not a run"}', encoding="utf-8")
    files = listed(Store(tmp_path / "home"), folder)
    assert files["valuation.json"]["version"] == 1
    assert files["valuation-v2.json"] == files["valuation.json"] | {
        "file": "valuation-v2.json",
        "version": 2,
    }
    assert files["valuation-v2.json"]["products"] == ["TERM"]
    assert files["valuation-v2.json"]["problem"] is None
    assert files["inner/run.yml"]["version"] == 1
    assert "Run_Type" in files["broken.json"]["problem"]
    assert "twice" in files["broken.json"]["problem"]
    assert files["cut.json"]["run_type"] is None and files["cut.json"]["problem"]
    assert "Projection_Term" in files["wrong.yaml"]["problem"]
    assert files["wrong.yaml"]["run_type"] == "Valuation"
    assert "notes.json" not in files
    assert str(folder) not in json.dumps(files) and folder.as_posix() not in json.dumps(files)


@pytest.mark.parametrize("code", (*api.demo_products(), *EXTRA))
def test_every_product_selects_by_its_own_identifier_in_both_versions(
    books: dict[str, Path], tmp_path: Path, code: str
) -> None:
    config = books[code]
    info = api.catalog((code,))[0]
    store = Store(tmp_path / "home")
    workspace = store.add_workspace(code, config.parent)
    book = api.read_input(config, info.policy_table)
    key = api.identifier_column(book.columns)
    assert key is not None
    chosen = book[key].cast(pl.String).to_list()[2:4]
    for number, name in enumerate((config.name, f"{config.stem}-v2.json"), 1):
        setup = Setup(
            workspace=workspace.id,
            run_file=name,
            settings={"Batch_Size": 512, "fiscal_start_month": 7},
            policies=chosen,
        )
        folder = tmp_path / str(number)
        data, changes = compose(store, setup, folder)
        assert data["Products_to_run"] == [code]
        written = api.read_run_file_content(folder / "run.json")
        assert written.version == number
        assert written.settings == data
        loaded = api.load_run_config(folder / "run.json")
        assert (loaded.batch_size, loaded.fiscal_start_month) == (512, 7)
        assert {c["name"] for c in changes if c["kind"] == "setting"} <= {
            "Batch_Size",
            "fiscal_start_month",
        }
        present = {item.name for item in api.describe_run(config).inputs}
        for table in (info.policy_table, *info.companion_tables, *info.optional_companion_tables):
            if table not in present:
                continue
            kept = api.read_input(folder / "run.json", table)
            column = api.identifier_column(kept.columns)
            if column is None:
                continue
            assert set(kept[column].cast(pl.String)) <= set(chosen), table
            assert kept.schema == api.read_input(config, table).schema, table
        kept = api.read_input(folder / "run.json", info.policy_table)
        assert kept[key].cast(pl.String).to_list() == chosen


@pytest.mark.parametrize("source", ["csv", "parquet"])
def test_identifiers_are_compared_as_written_text(tmp_path: Path, source: str) -> None:
    folder = tmp_path / "book"
    config = api.generate_demo(folder, "TERM", 5, 209)
    book = api.read_input(config, "policies_term").with_columns(
        pl.Series("Policy Number", ["0001", "1", "01", "A-7", "9"])
    )
    data = json.loads(config.read_text(encoding="utf-8"))
    path = folder / f"renamed.{source}"
    if source == "csv":
        book.write_csv(path)
        entry: dict[str, Any] = {"Path": path.name}
    else:
        book.write_parquet(path)
        entry = {"Path": path.name, "Source": "parquet"}
    data["Inputs"].setdefault("Replace", {})["policies_term"] = entry
    config.write_text(json.dumps(data), encoding="utf-8")
    store = Store(tmp_path / "home")
    workspace = store.add_workspace("Term", folder)
    setup = Setup(workspace=workspace.id, run_file=config.name, policies=["0001", "A-7", "7", "8"])
    _, changes = compose(store, setup, tmp_path / "run")
    kept = api.read_input(tmp_path / "run" / "run.json", "policies_term")
    assert kept["Policy Number"].to_list() == ["0001", "A-7"]
    assert kept.schema == book.schema
    missing = next(c for c in changes if c["name"] == "not found")
    assert missing["detail"] == "2 selected policies are not in the book: 7, 8"


def test_a_setting_is_accepted_in_either_spelling_but_only_once(
    books: dict[str, Path], tmp_path: Path
) -> None:
    store = Store(tmp_path / "home")
    workspace = store.add_workspace("Term", books["TERM"].parent)

    def setup(name: str, settings: dict[str, Any]) -> Setup:
        return Setup(workspace=workspace.id, run_file=name, settings=settings)

    for number, name in enumerate(("valuation.json", "valuation-v2.json")):
        data, _ = compose(
            store, setup(name, {"Output_Seriatim_Cashflows": 1}), tmp_path / str(number)
        )
        assert data["Output_seriatim_cf_flag"] == 1
        for managed in ("Output_path", "Output_Path", "Root_Folder", "Version", "Scope_Digest"):
            with pytest.raises(ComposeError, match="The studio sets"):
                compose(store, setup(name, {managed: "x"}), tmp_path / "x")
        with pytest.raises(ComposeError, match="the same setting"):
            compose(
                store,
                setup(name, {"Products_to_run": ["TERM"], "Products_To_Run": ["CREDIT_LIFE"]}),
                tmp_path / "y",
            )


def test_a_value_the_column_cannot_hold_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "book"
    config = api.generate_demo(folder, "TERM", 4, 209)
    book = api.read_input(config, "policies_term")
    typed = book.with_columns(pl.Series("Seen", ["2025-01-31"] * 4).str.to_date())
    typed.write_parquet(folder / "typed.parquet")
    data = json.loads(config.read_text(encoding="utf-8"))
    data["Inputs"].setdefault("Replace", {})["policies_term"] = {
        "Path": "typed.parquet",
        "Source": "parquet",
    }
    config.write_text(json.dumps(data), encoding="utf-8")
    store = Store(tmp_path / "home")
    workspace = store.add_workspace("Term", folder)
    rows = [[str(v) if c == "Seen" else v for c, v in r.items()] for r in typed.to_dicts()]
    rows = [[None if v is None else v for v in row] for row in rows]
    good = TableEdit(columns=typed.columns, rows=json.loads(json.dumps(rows, default=str)))
    setup = Setup(workspace=workspace.id, run_file=config.name, tables={"policies_term": good})
    compose(store, setup, tmp_path / "good")
    assert api.read_input(tmp_path / "good" / "run.json", "policies_term").schema == typed.schema
    good.rows[2][typed.columns.index("Seen")] = "soon"
    with pytest.raises(ComposeError, match=r"'Seen' row 3: 'soon' is not a date"):
        compose(store, setup, tmp_path / "bad")


def test_selecting_every_match_covers_the_whole_book(tmp_path: Path) -> None:
    folder = tmp_path / "book"
    config = api.generate_demo(folder, "CREDIT_LIFE", 2, 209)
    seed = api.read_input(config, "policies_credit_life")
    count = 20_050
    book = pl.concat([seed.head(1)] * count).with_columns(
        pl.Series("Policy ID", [f"{n:06d}" for n in range(count)]),
        pl.Series("Gender", ["M" if n % 3 else "F" for n in range(count)]),
    )
    book.write_csv(folder / "large.csv")
    data = json.loads(config.read_text(encoding="utf-8"))
    data["Inputs"].setdefault("Replace", {})["policies_credit_life"] = "large.csv"
    config.write_text(json.dumps(data), encoding="utf-8")
    with TestClient(create_app(tmp_path / "home")) as client:
        client.post("/api/workspaces", json={"name": "Credit", "folder": str(folder)})
        at = {"file": config.name, "name": "policies_credit_life"}
        ids, table = "/api/workspaces/credit/policy-ids", "/api/workspaces/credit/table"
        everything = client.get(ids, params=at).json()
        assert everything["identifier"] == "Policy ID"
        assert everything["matched"] == everything["total"] == count
        assert everything["ids"][-1] == f"{count - 1:06d}" and not everything["sample"]
        narrowed = at | {"q": "0012", "column": "Gender", "value": "F"}
        page = client.get(table, params=narrowed | {"limit": 5}).json()
        found = client.get(ids, params=narrowed).json()
        assert page["identifier"] == "Policy ID"
        assert found["matched"] == page["total"] == len(found["ids"]) > 5
        assert found["ids"][:5] == [r[page["columns"].index("Policy ID")] for r in page["rows"]]
        sample = client.get(ids, params=narrowed | {"sample": 5}).json()
        assert sample == found | {"ids": found["ids"][:5], "sample": True}
        none = client.get(ids, params=at | {"name": "product_parameters"})
        assert none.status_code == 422 and "no column of policy numbers" in none.json()["detail"]


def test_an_audit_of_a_version_2_capital_run_reads_its_valuation_basis(
    books: dict[str, Path], tmp_path: Path
) -> None:
    capital = v2(books["TERM"].with_name("capital.json"))
    basis = tmp_path / "basis.json"
    basis.write_text(json.dumps(valuation_basis(capital, tmp_path / "out")), encoding="utf-8")
    assert json.loads(basis.read_text(encoding="utf-8"))["Version"] == 2
    config = api.load_run_config(basis)
    assert config.run_type == "Valuation" and config.stress_set is None


def test_a_version_2_run_matches_the_engine(
    client: TestClient, books: dict[str, Path], tmp_path: Path
) -> None:
    described = client.get(
        "/api/workspaces/term/describe", params={"file": "valuation-v2.json"}
    ).json()
    assert described["version"] == 2
    assert described["declared"]["Products_to_run"] == ["TERM"]
    started = client.post(
        "/api/runs", json={"setup": {"workspace": "term", "run_file": "valuation-v2.json"}}
    )
    assert started.status_code == 200, started.text
    assert started.json()["run"]["products"] == ["TERM"]
    job = started.json()["job"]["id"]
    for _ in range(200):
        state = client.get(f"/api/jobs/{job}").json()
        if state["status"] not in ("queued", "running"):
            break
        time.sleep(0.5)
    assert state["status"] == "completed", state
    detail = client.get(f"/api/runs/{started.json()['run']['id']}").json()
    api.run(books["TERM"], output=tmp_path / "direct")
    name = "TERM_Base_aggregate_output.csv"
    output = Path(detail["run_file"]["Output_Path"])
    assert (output / name).read_bytes() == (tmp_path / "direct" / name).read_bytes()


def test_a_change_of_cases_reads_by_name() -> None:
    cases = [{"Name": f"Case {n}", "Shocks": {"lapse": {"Multiplicative": n}}} for n in range(1, 6)]
    assert _short(None) == "not set"
    assert _short(cases[:2]) == "Case 1, Case 2"
    assert _short(cases) == "Case 1, Case 2, Case 3 and 2 more"
    assert _short([1, 2]) == "[1, 2]"
