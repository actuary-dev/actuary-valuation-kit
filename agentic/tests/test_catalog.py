"""Run store, ingester and DuckDB catalogue on the saved demo and on engine output folders."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import avk.api
import polars as pl
import pytest

from avk_agents.analytics.parity_bridge import reproduces
from avk_agents.catalog.duckdb_catalog import Catalog, CatalogError
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.ingest import (
    DeclaredRun,
    IngestError,
    ingest_run,
    ingest_saved,
    read_table,
)
from avk_agents.catalog.run_store import RunStore, file_sha256
from avk_agents.config import Settings
from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
from avk_agents.schemas.provenance import RunRef
from avk_agents.schemas.tools import Principal, RunDescription, ToolError
from tests.conftest import MANIFEST, REPOSITORY, SAVED, SavedStore

FAKE_BUILD = EngineBuild(
    version=avk.api.version(), wheel="avk.whl", wheel_sha256="b" * 64, commit="abc123"
)


# Saved demo (exit criterion: ingested, and reproduces under avk.testing.parity) ----------------


def _saved_entries() -> dict[str, dict[str, object]]:
    """Manifest entries of the catalogued count folder, e.g. "10000/TERM/valuation/...". The
    expected numbers of runs and tables always come from here, never from constants."""
    manifest: dict[str, dict[str, object]] = json.loads(MANIFEST.read_text())["files"]
    prefix = SAVED.name + "/"
    return {path: entry for path, entry in manifest.items() if path.startswith(prefix)}


def _saved_folders() -> set[str]:
    return {"/".join(path.split("/")[:3]) for path in _saved_entries()}


# Table layouts of a saved run folder, by mode ({sub} is a case or a roll-forward stage).
LAYOUTS = {
    "valuation": {"{product}_Base_aggregate_output", "{product}_Base_seriatim_output"},
    "cases": {
        "cases_impact",
        "{product}_Base_aggregate_output",
        "{sub}/{product}_{sub}_aggregate_output",
    },
    "capital": {
        "cases_impact",
        "{product}_StressCapital_aggregate_output",
        "{product}_StressCapital_seriatim_output",
    },
    "measurement": {
        "cases_impact",
        "{product}_Base_aggregate_output",
        "{product}_Base_seriatim_output",
        "{product}_IFRS17_group_output",
        "{product}_IFRS17_policy_output",
    },
    "rollforward": {
        "cases_impact",
        "IFRS17_rollforward",
        "{product}_Base_aggregate_output",
        "{product}_IFRS17_group_output",
        "{sub}/{product}_Base_aggregate_output",
        "{sub}/{product}_IFRS17_group_output",
    },
}


def _layout(product: str, name: str) -> str:
    if "/" in name:
        sub, rest = name.split("/", 1)
        return "{sub}/" + rest.replace(product, "{product}").replace(sub, "{sub}")
    return name.replace(product, "{product}")


def test_every_saved_run_is_catalogued(saved_store: SavedStore) -> None:
    entries, folders = _saved_entries(), _saved_folders()
    assert len(saved_store.refs) == len(folders)
    assert {ref.source for ref in saved_store.refs} == {
        f"tests/saved/demo/{folder}" for folder in folders
    }
    tables = saved_store.catalog.query("SELECT count(*) AS n FROM run_tables")["n"][0]
    assert tables == len(entries)
    for ref in saved_store.refs:
        assert saved_store.store.verify(ref.run_id) == []
    # Every product folder of the saved demo, new products included, is catalogued.
    assert {ref.products[0] for ref in saved_store.refs} == {
        p.name for p in SAVED.iterdir() if p.is_dir()
    }


def test_saved_tables_follow_the_known_layouts(saved_store: SavedStore) -> None:
    """Each saved run's tables have the names its mode writes, each registers its own view,
    and the cases of a Cases run are the cases its impact table reports."""
    for ref in saved_store.refs:
        (product,) = ref.products
        tables = saved_store.store.files(ref.run_id).tables
        names = {table.name for table in tables}
        assert {_layout(product, name) for name in names} <= LAYOUTS[ref.mode], ref.source
        assert f"{product}_Base_aggregate_output" in names or ref.mode == "capital"
        assert len({table.view for table in tables}) == len(tables)
        for table in tables:
            view = saved_store.catalog.view(ref.run_id, table.name)
            rows = saved_store.catalog.query(f'SELECT count(*) AS n FROM "{view}"')["n"][0]
            assert rows == table.rows, table.source
        if ref.mode == "cases":
            impact = pl.read_parquet(REPOSITORY / ref.source / "cases_impact.parquet")
            assert set(ref.cases) == set(impact["Case"]), ref.source
            assert len(ref.cases) >= 2


def test_stored_tables_reproduce_the_saved_references(saved_store: SavedStore) -> None:
    verdicts = {}
    for ref in saved_store.refs:
        for table in saved_store.store.files(ref.run_id).tables:
            golden = REPOSITORY / ref.source / table.source
            result = reproduces(saved_store.store.run_dir(ref.run_id) / table.parquet, golden)
            assert result.verdict != "different", result.report
            verdicts[f"{ref.source}/{table.source}"] = result.verdict
    assert len(verdicts) == len(_saved_entries())
    assert set(verdicts.values()) == {"bitwise"}


def test_identifier_columns_are_stored_as_text(saved_store: SavedStore) -> None:
    run = saved_store.run_id("UNIT_LINKED", "rollforward")
    schema = pl.read_parquet_schema(saved_store.store.table_path(run, "IFRS17_rollforward"))
    assert schema["cohort"] == pl.String and schema["Product"] == pl.String
    classes = saved_store.store.table(run, "IFRS17_rollforward").classes
    assert classes["cohort"] == "identifier" and classes["CSM_RELEASE"] == "value"


def test_ingesting_again_returns_the_same_runs(saved_store: SavedStore) -> None:
    before = saved_store.store.run_ids()
    folder = SAVED / "TERM" / "valuation"
    again = ingest_saved(
        saved_store.store, folder, MANIFEST, REPOSITORY, catalog=saved_store.catalog
    )
    assert again.run_id == saved_store.run_id("TERM", "valuation")
    assert saved_store.store.run_ids() == before


def test_saved_runs_have_content_addressed_ids(saved_store: SavedStore, tmp_path: Path) -> None:
    store = RunStore(tmp_path / "store")
    folder = tmp_path / "repo" / "tests" / "saved" / "demo" / "10000" / "TERM" / "valuation"
    shutil.copytree(SAVED / "TERM" / "valuation", folder)
    shutil.copy(MANIFEST, folder.parents[2] / "MANIFEST.json")
    first = ingest_saved(store, folder, folder.parents[2] / "MANIFEST.json", tmp_path / "repo")
    # The same files from another checkout get the same id ...
    assert first.source == "tests/saved/demo/10000/TERM/valuation"
    assert first.run_id == saved_store.run_id("TERM", "valuation")
    # ... and a changed file is refused: the manifest no longer matches the folder.
    (folder / "extra.parquet").write_bytes(b"")
    with pytest.raises(IngestError, match="differ from the manifest"):
        ingest_saved(store, folder, folder.parents[2] / "MANIFEST.json", tmp_path / "repo")


# Catalogue hardening -------------------------------------------------------------------------


def test_readonly_connection_cannot_write_or_escape(
    saved_store: SavedStore, tmp_path: Path
) -> None:
    run = saved_store.run_id("UNIT_LINKED", "rollforward")
    inside = saved_store.store.run_dir(run) / "tables" / "copy.parquet"
    attempts = [
        f"COPY (SELECT 1) TO '{tmp_path / 'x.csv'}'",
        f"COPY (SELECT 1) TO '{inside}'",
        "SELECT * FROM read_csv('/etc/hostname')",
        "INSERT INTO runs (run_id) VALUES ('x')",
        "SET enable_external_access = true",
        "SET allowed_paths = ['/']",
        "ATTACH ':memory:' AS other",
    ]
    with saved_store.catalog.connect_readonly() as connection:
        for sql in attempts:
            with pytest.raises(Exception):  # noqa: B017 - DuckDB raises several error types
                connection.execute(sql)
        view = saved_store.catalog.view(run, "IFRS17_rollforward")
        assert connection.execute(f'SELECT count(*) FROM "{view}"').fetchone() == (240,)
    assert not inside.exists() and not (tmp_path / "x.csv").exists()


def test_queries_returning_rows_must_be_ordered(saved_store: SavedStore) -> None:
    with pytest.raises(CatalogError, match="ORDER BY"):
        saved_store.catalog.query("SELECT run_id FROM runs")
    ordered = saved_store.catalog.query("SELECT run_id FROM runs ORDER BY run_id")
    assert ordered.height == len(_saved_folders())


def test_parallel_readers_in_one_process_each_get_a_locked_connection(
    saved_store: SavedStore,
) -> None:
    """Tools called in parallel (the service's in-process servers) read the catalogue at once.

    DuckDB shares one database instance per file within a process, and the allow-list and the
    configuration lock are instance settings, so unserialised readers failed with "the
    configuration has been locked". Sixteen concurrent queries all succeed, each one seeing
    every saved run (one row per saved folder)."""
    from concurrent.futures import ThreadPoolExecutor

    def count() -> int:
        frame = saved_store.catalog.query("SELECT count(*) AS n FROM runs")
        return int(frame["n"][0])

    with ThreadPoolExecutor(max_workers=8) as pool:
        counts = list(pool.map(lambda _: count(), range(16)))
    assert counts == [len(_saved_folders())] * 16


def test_catalogue_is_rebuilt_from_the_store(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "store")
    catalog = Catalog(store)
    ref = ingest_saved(store, SAVED / "UNIT_LINKED" / "rollforward", MANIFEST, REPOSITORY)
    catalog.path.unlink()
    with pytest.raises(CatalogError):
        catalog.query("SELECT 1")
    catalog.rebuild()
    assert catalog.query("SELECT count(*) AS n FROM run_tables")["n"][0] == 8
    # A tampered table fails verification and is not registered.
    table = store.run_dir(ref.run_id) / store.table(ref.run_id, "IFRS17_rollforward").parquet
    table.write_bytes(table.read_bytes() + b"\0")
    assert store.verify(ref.run_id) == ["tables/IFRS17_rollforward.parquet changed or missing"]
    with pytest.raises(CatalogError, match="verification"):
        catalog.register(ref.run_id)


# Engine output folders -------------------------------------------------------------------------


def _engine_folder(tmp_path: Path) -> tuple[Path, Path]:
    """A minimal completed output folder as the engine writes it (no projection needed)."""
    book = tmp_path / "book"
    output = tmp_path / "out"
    book.mkdir(parents=True)
    output.mkdir(parents=True)
    policies = book / "policies.csv"
    policies.write_text("Policy_Number,Age\n001,40\n002,41\n", encoding="utf-8")
    settings = {
        "Valuation_Date": "2025-12-31",
        "Run_Type": "Valuation",
        "Products_to_run": ["TERM"],
        "Output_path": str(output),
        "Batch_Size": 8192,
        "Inputs": {"Tables": {"policies": {"Path": str(policies), "Format": "avk_policies_v1"}}},
    }
    run_file = book / "valuation.json"
    run_file.write_text(json.dumps(settings), encoding="utf-8")
    inputs = {str(p): {"path": str(p), "sha256": file_sha256(p)} for p in (policies, run_file)}
    pl.DataFrame(
        {"Projection_Step": [0, 1], "cashflows_gross_reserve_reserving": [100.0, 90.5]}
    ).write_csv(output / "TERM_Base_aggregate_output.csv")
    pl.DataFrame(
        {"Policy_Number": ["001", "002"], "cashflows_gross_reserve_reserving": [40.0, 60.0]}
    ).write_csv(output / "TERM_Base_seriatim_output.csv")
    (output / "main.log").write_text("ok\n", encoding="utf-8")
    record = {
        "cases": ["Base"],
        "diagnostics_path": None,
        "engine_version": avk.api.version(),
        "finished_at": "2026-01-01T00:00:01+00:00",
        "inputs": inputs,
        "kernel_identities": {"TERM": "c" * 64},
        "output_path": str(output),
        "product_summaries": ["TERM: 2 policies"],
        "resolved_root": str(book),
        "settings": settings,
        "started_at": "2026-01-01T00:00:00+00:00",
        "status": "completed",
        "stresses": [],
        "timings": {"wall": 1.0},
    }
    (output / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    return book, output


def test_engine_run_ingest(tmp_path: Path) -> None:
    book, output = _engine_folder(tmp_path)
    store = RunStore(tmp_path / "store")
    ref = ingest_run(store, output, FAKE_BUILD, purpose="test")
    assert ref.engine_build == "b" * 64 and ref.engine_commit == "abc123"
    assert ref.run_type == "Valuation" and ref.products == ("TERM",)
    assert ref.valuation_date == date(2025, 12, 31)
    assert ref.config_sha256 == file_sha256(book / "valuation.json")
    names = {item.logical_name: item for item in ref.inputs}
    assert set(names) == {"policies", None}
    assert names["policies"].path.startswith("artefacts/")  # captured, not a user path
    assert (store.root / names["policies"].path).read_bytes() == (
        book / "policies.csv"
    ).read_bytes()
    stored = store.files(ref.run_id)
    assert {f.path for f in stored.files} == {
        "TERM_Base_aggregate_output.csv",
        "TERM_Base_seriatim_output.csv",
        "main.log",
        "run_record.json",
    }
    seriatim = read_table(store.table_path(ref.run_id, "TERM_Base_seriatim_output"))[0]
    assert seriatim["Policy_Number"].to_list() == ["001", "002"]  # text, never 1 and 2
    original = output / "TERM_Base_aggregate_output.csv"
    copy = store.table_path(ref.run_id, "TERM_Base_aggregate_output.csv")
    assert (
        reproduces(
            copy,
            original,
            classes={"Projection_Step": "identifier", "cashflows_gross_reserve_reserving": "value"},
        ).verdict
        == "bitwise"
    )
    rows = Catalog(store).query("SELECT product, identity FROM run_kernels ORDER BY product")
    assert rows.rows() == [("TERM", "c" * 64)]


def test_a_described_run_gives_the_recorded_currency_of_each_product_and_case(
    tmp_path: Path,
) -> None:
    _, output = _engine_folder(tmp_path)
    path = output / "run_record.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    who = Principal(user_id="test", products=("TERM",))

    def currencies(home: str) -> dict[str, dict[str, str | None]]:
        path.write_text(json.dumps(record), encoding="utf-8")
        settings = Settings(tmp_path / home, REPOSITORY, who, "offline")
        service = ActuarialDataService(settings, who)
        ref = ingest_run(service.store, output, FAKE_BUILD, purpose="test")
        described = service.describe_run(ref.run_id)
        assert isinstance(described, RunDescription), described
        return described.currencies

    assert currencies("one") == {"Base": {"TERM": None}}
    record["scope"] = {
        "currencies": {"TERM": "INR", "PARTICIPATING": "GBP"},
        "case_inputs": {"other": {"currencies": {"TERM": "USD"}}},
    }
    assert currencies("two") == {"Base": {"TERM": "INR"}, "other": {"TERM": "USD"}}


def test_long_form_provisions_measure_filters_item_and_total_rows(tmp_path: Path) -> None:
    """Plan 6.2. The two term group margins are 12 + 8 = 20. Exclude the All row and BEL."""
    _, output = _engine_folder(tmp_path)
    record_path = output / "run_record.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["settings"]["Run_Type"] = "TechnicalProvisions"
    record_path.write_text(json.dumps(record), encoding="utf-8")
    (output / "technical_provisions.csv").write_text(
        "Basis_Version,Currency,As_Of,Capital_Pooling,Product,Group,Policies,Item,Amount\n"
        "illustrative,INR,2025-12-31,group,TERM,A,1,risk_margin,12\n"
        "illustrative,INR,2025-12-31,group,TERM,B,1,risk_margin,8\n"
        "illustrative,INR,2025-12-31,group,All,Total,2,risk_margin,20\n"
        "illustrative,INR,2025-12-31,group,TERM,A,1,gross_best_estimate,70\n",
        encoding="utf-8",
    )
    principal = Principal(user_id="reader", products=("TERM",))
    settings = Settings(tmp_path / "home", REPOSITORY, principal, "offline")
    service = ActuarialDataService(settings, principal)
    ref = ingest_run(service.store, output, FAKE_BUILD, purpose="Test", catalog=service.catalog)
    key = "sii.risk_margin"
    result = service.get_measure(ref.run_id, key)
    assert isinstance(result, list), result
    (item,) = result
    assert item.value == 20 and item.filters["Item"] == "risk_margin"
    grouped = service.get_measure(ref.run_id, key, group_by=["Group"])
    assert isinstance(grouped, list), grouped
    assert {item.filters["Group"]: item.value for item in grouped} == {"A": 12, "B": 8}
    conflict = service.get_measure(ref.run_id, key, filters={"Item": "gross_best_estimate"})
    assert isinstance(conflict, ToolError)


def test_engine_run_identity_ignores_location_but_not_content(tmp_path: Path) -> None:
    _, output = _engine_folder(tmp_path / "a")
    _, moved = _engine_folder(tmp_path / "b")
    store = RunStore(tmp_path / "store")
    first = ingest_run(store, output, FAKE_BUILD, purpose="test")
    assert ingest_run(store, moved, FAKE_BUILD, purpose="again").run_id == first.run_id
    other_build = FAKE_BUILD.model_copy(update={"wheel_sha256": "d" * 64})
    assert ingest_run(store, output, other_build, purpose="test").run_id != first.run_id


def test_engine_run_ingest_refuses_changed_inputs_and_other_builds(tmp_path: Path) -> None:
    book, output = _engine_folder(tmp_path)
    store = RunStore(tmp_path / "store")
    newer = FAKE_BUILD.model_copy(update={"version": "99.0"})
    with pytest.raises(IngestError, match="engine"):
        ingest_run(store, output, newer, purpose="test")
    (book / "policies.csv").write_text("Policy_Number,Age\n001,99\n", encoding="utf-8")
    with pytest.raises(Exception, match="SHA-256"):
        ingest_run(store, output, FAKE_BUILD, purpose="test")
    assert store.run_ids() == []


def _demo_book(tmp_path: Path, product: str) -> Path:
    """An invented demo book from the engine's own generator (20 policies)."""
    cli = Path(sys.executable).with_name("avk")
    book = tmp_path / product
    subprocess.run(
        [
            str(cli),
            "demo",
            "generate",
            str(book),
            "--product",
            product,
            "--count",
            "20",
            "--seed",
            "209",
        ],
        check=True,
        capture_output=True,
    )
    return book


def test_failed_engine_run_is_ingested_with_its_record(tmp_path: Path) -> None:
    # PR #5 fix 2: a run rejected at settings validation still writes run_record.json, with
    # status "failed", an empty settings map and the run file's fingerprint.
    book = _demo_book(tmp_path, "TERM")
    settings = json.loads((book / "valuation.json").read_text())
    settings["Batch_Size"] = 0
    bad = book / "bad.json"
    bad.write_text(json.dumps(settings), encoding="utf-8")
    output = tmp_path / "failed"
    with pytest.raises(avk.api.ConfigError):
        avk.api.run(bad, output=output)
    store = RunStore(tmp_path / "store")
    with pytest.raises(IngestError, match="declared"):
        ingest_run(store, output, FAKE_BUILD, purpose="test")
    ref = ingest_run(
        store,
        output,
        FAKE_BUILD,
        purpose="test",
        declared=DeclaredRun("Valuation", ("TERM",), date(2025, 12, 31)),
    )
    assert isinstance(ref, RunRef)
    assert ref.status == "failed" and ref.kernel_identities == {}
    assert ref.config_sha256 == file_sha256(bad)
    assert [i.logical_name for i in ref.inputs] == [None]
    assert "error.log" in {f.path for f in store.files(ref.run_id).files}
    # Another rejected run file is another run, though both leave empty settings.
    settings["Batch_Size"] = -1
    bad.write_text(json.dumps(settings), encoding="utf-8")
    with pytest.raises(avk.api.ConfigError):
        avk.api.run(bad, output=tmp_path / "failed2")
    other = ingest_run(
        store,
        tmp_path / "failed2",
        FAKE_BUILD,
        purpose="test",
        declared=DeclaredRun("Valuation", ("TERM",), date(2025, 12, 31)),
    )
    assert other.run_id != ref.run_id
