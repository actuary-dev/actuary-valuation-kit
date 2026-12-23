"""Multi-path valuations written tile by tile keep the bytes of the one-tile run.

A supplied scenario set is projected in consecutive path tiles; each tile's aggregate,
seriatim and per-policy-month rows are written before the next tile starts, the detail
file path-major whatever the batch size. Aggregate-only requests allocate no policy slices
and no temporary file, and a declared budget stops an oversized request before projecting.
"""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest
from numba import get_num_threads, set_num_threads

import avk.model.executor as executor
import avk.outputs.sinks as sinks
import avk.runs.scratch as scratch
import avk.runs.valuation as valuation
from avk.api import ConfigError, InputError, check, load_run_config, run
from avk.demo.generate import generate
from avk.esg import supplied
from avk.esg.library import write_parquet
from avk.runs.resources import MIB, ValuationShape, plan_resources

SUMMARY = {"Percentiles": [0.9, 0.5], "CTE_Levels": [0.75], "Tail": "upper"}


def supplied_run(folder: Path, policies: int, paths: int, *, term: int = 2) -> tuple[Path, dict]:
    file = generate(folder, "TERM", policies, 209)
    config = json.loads(file.read_text())
    config["Projection_Term"] = term
    file.write_text(json.dumps(config))
    base = check(file).scenarios
    assert base is not None
    variables = {name: np.repeat(values, paths, axis=0) for name, values in base.variables.items()}
    for path in range(1, paths):
        variables["roi"][path, 1:] *= 1 + 0.25 * path
    path_set = replace(
        base,
        variables=variables,
        ids=tuple(str(10 + path) for path in range(paths)),
        weights=np.full(paths, 1 / paths),
        measure="real_world",
        seeds=tuple(range(paths)),
    )
    source = write_parquet(path_set, folder / "paths.parquet")
    config["Inputs"]["Scenarios"] = {
        "Source": "parquet",
        "Path": str(source),
        "Settings": {"Measure": "real_world"},
    }
    config["Output_seriatim_cf_flag"] = 1
    return file, config


def outputs(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(folder.glob("*.csv"))}


def valued(file: Path, config: dict, folder: Path) -> dict[str, bytes]:
    file.write_text(json.dumps(config))
    run(file, output=folder)
    return outputs(folder)


@pytest.fixture
def threads():
    previous = get_num_threads()
    yield
    set_num_threads(previous)


def force_tiles(monkeypatch: pytest.MonkeyPatch, size: int) -> None:
    monkeypatch.setattr(
        valuation, "path_tiles", lambda paths, _size=None: executor.path_tiles(paths, size)
    )


def test_tiled_outputs_keep_the_one_tile_bytes(tmp_path, monkeypatch, threads):
    file, config = supplied_run(tmp_path, 2049, 3)
    config["Scenario_Summary"] = SUMMARY
    set_num_threads(1)
    expected = valued(file, {**config, "Batch_Size": 4096}, tmp_path / "reference")
    assert set(expected) == {
        "TERM_Base_output.csv",
        "TERM_Base_aggregate_output.csv",
        "TERM_Base_scenario_summary.csv",
        "TERM_Base_seriatim_output.csv",
    }
    detail = pl.read_csv(tmp_path / "reference" / "TERM_Base_output.csv")
    assert detail["Scenario"].to_list() == [s for s in (10, 11, 12) for _ in range(2049 * 24)]
    for workers, batch, size in (
        (1, 1023, 2),
        (2, 1024, 2),
        (2, 1025, 1),
        (1, 2049, 3),
        (2, 700, 2),
    ):
        set_num_threads(workers)
        force_tiles(monkeypatch, size)
        folder = tmp_path / f"tiles-{workers}-{batch}-{size}"
        assert valued(file, {**config, "Batch_Size": batch}, folder) == expected, (
            workers,
            batch,
            size,
        )


@pytest.mark.parametrize("streamed", [False, True])
def test_two_paths_two_policies_are_path_major_at_any_batch(tmp_path, streamed):
    file, config = supplied_run(tmp_path, 2, 2, term=1)
    if streamed:
        location = next(v for k, v in config["Inputs"]["Replace"].items() if "polic" in k)
        source = Path(location["Path"])
        target = source.with_suffix(".parquet")
        pl.read_csv(source, infer_schema_length=None).write_parquet(target, row_group_size=1)
        location.update(Path=str(target), Source="parquet")
    whole = valued(file, {**config, "Batch_Size": 2}, tmp_path / "two")
    single = valued(file, {**config, "Batch_Size": 1}, tmp_path / "one")
    assert single == whole
    detail = pl.read_csv(tmp_path / "one" / "TERM_Base_output.csv")
    numbers = detail.columns[1]
    keys = list(zip(detail["Scenario"], detail[numbers], strict=True))
    assert keys == sorted(keys, key=lambda key: key[0]) and keys[0][0] == 10
    assert keys[: 2 * 12] == [(10, keys[0][1])] * 12 + [(10, keys[12][1])] * 12


@pytest.mark.parametrize("streamed", [False, True])
def test_aggregate_only_matches_the_full_run(tmp_path, monkeypatch, streamed):
    file, config = supplied_run(tmp_path, 1025, 3)
    config["Scenario_Summary"] = SUMMARY
    if streamed:
        location = next(v for k, v in config["Inputs"]["Replace"].items() if "polic" in k)
        source = Path(location["Path"])
        target = source.with_suffix(".parquet")
        pl.read_csv(source, infer_schema_length=None).write_parquet(target, row_group_size=300)
        location.update(Path=str(target), Source="parquet")
        config["Batch_Size"] = 1024
    full = valued(file, config, tmp_path / "full")

    seen = []
    original = valuation.project

    def spy(kernel, inputs, request, **options):
        projection = original(kernel, inputs, request, **options)
        seen.append((request, projection))
        return projection

    def refuse(*args, **kwargs):
        raise AssertionError("an aggregate-only run creates no temporary file")

    monkeypatch.setattr(valuation, "project", spy)
    monkeypatch.setattr(sinks, "tempfile", SimpleNamespace(TemporaryFile=refuse))
    monkeypatch.setattr(scratch, "TemporaryFile", refuse)
    lean = {
        **config,
        "Output_seriatim_cf_flag": 0,
        "Output_Request": {"Aggregate_Only": True},
    }
    folder = tmp_path / "lean"
    file.write_text(json.dumps(lean))
    notes = run(file, output=folder).notes
    result = outputs(folder)
    assert set(result) == {"TERM_Base_aggregate_output.csv", "TERM_Base_scenario_summary.csv"}
    for name, content in result.items():
        assert content == full[name], name
    assert seen
    for request, projection in seen:
        assert request.slices == () and request.grids == ()
        assert projection.slices.size == 0 and projection.grids is None
    assert any("Aggregate_Only" in note for note in notes)

    # The book ratios are their summed numerators over their summed denominators.
    aggregate = pl.read_csv(folder / "TERM_Base_aggregate_output.csv")
    report = check(file)
    factory = valuation.run_factory(report.config)
    schema = factory.valuation_output_schema("Valuation", report.points.frame)
    ratios = factory.aggregate_ratios(schema)
    assert ratios
    kernel = valuation.product_kernel(factory.definition())
    request, last = seen[-1]
    totals = last.aggregate  # one tile; a streamed book's chunks continue this total
    for output, (num, den, basis, sign) in ratios.items():
        rows = [
            request.aggregate.index(valuation.kernel_label(kernel, c, basis)) for c in (num, den)
        ]
        with np.errstate(divide="ignore", invalid="ignore"):
            expected = sign * totals[:, rows[0]] / totals[:, rows[1]]
        actual = aggregate[output].to_numpy().reshape(3, -1)
        np.testing.assert_array_equal(actual, expected)


def test_budgets_stop_a_request_before_projecting(tmp_path):
    file, config = supplied_run(tmp_path, 64, 3, term=1)
    folder = tmp_path / "small"
    small = {**config, "Output_Request": {"Memory_Budget_MiB": 1}}
    file.write_text(json.dumps(small))
    with pytest.raises(ConfigError, match="Memory_Budget_MiB is 1"):
        run(file, output=folder)
    assert not (folder / "TERM_Base_aggregate_output.csv").exists()
    # No temporary disk: one-path tiles write the detail file without fragments.
    reference = valued(file, config, tmp_path / "reference")
    file.write_text(json.dumps({**config, "Output_Request": {"Disk_Budget_MiB": 0}}))
    notes = run(file, output=tmp_path / "no-disk").notes
    assert outputs(tmp_path / "no-disk") == reference
    assert any("3 path tiles of up to 1 paths" in note for note in notes)
    # A streamed book spills its policy slices, which no tile can avoid.
    location = next(v for k, v in config["Inputs"]["Replace"].items() if "polic" in k)
    source = Path(location["Path"])
    target = source.with_suffix(".parquet")
    pl.read_csv(source, infer_schema_length=None).write_parquet(target)
    location.update(Path=str(target), Source="parquet")
    file.write_text(json.dumps({**config, "Output_Request": {"Disk_Budget_MiB": 0}}))
    with pytest.raises(ConfigError, match="temporary disk"):
        run(file, output=tmp_path / "disk")
    lean = {**config, "Output_seriatim_cf_flag": 0, "Output_Request": {"Aggregate_Only": True}}
    file.write_text(
        json.dumps({**lean, "Output_Request": {"Aggregate_Only": True, "Disk_Budget_MiB": 0}})
    )
    run(file, output=tmp_path / "fits")
    for setting, message in (
        ({**config, "Output_Request": {"Aggregate_Only": True}}, "Output_seriatim_cf_flag"),
        ({**config, "Output_Request": {"Memory_Budget_MiB": 0}}, "Memory_Budget_MiB"),
        ({**config, "Output_Request": {"Extra": 1}}, "Extra"),
        (
            {**config, "Run_Type": "StressCapital", "Output_Request": {}},
            "Valuation or Sensitivities",
        ),
    ):
        file.write_text(json.dumps(setting))
        with pytest.raises(ConfigError, match=message):
            load_run_config(file)


def shape(**changes) -> ValuationShape:
    base = ValuationShape(
        paths=1000,
        policies=100_000,
        months=372,
        aggregate=130,
        retained=0,
        slices=0,
        grids=0,
        detail_columns=0,
        batch=8192,
        chunk=8192,
        fields=20,
        scenario_variables=3,
        streamed=True,
        single_tile=False,
    )
    return replace(base, **changes)


def test_plans_size_path_tiles_to_the_budget():
    lean = plan_resources(shape())
    assert 1 < lean.path_tile < 1000 and lean.disk == 0 and lean.retained == 0
    budget = plan_resources(shape(), memory_budget=2000 * MIB)
    assert budget.path_tile > lean.path_tile and budget.memory <= 2000 * MIB
    retained = plan_resources(shape(retained=130), memory_budget=2000 * MIB)
    assert retained.retained == 1000 * 130 * 372 * 8
    assert retained.path_tile < budget.path_tile
    whole = plan_resources(shape(single_tile=True))
    assert whole.path_tile == 1000 and whole.tiles == 1
    with pytest.raises(ConfigError, match="Memory_Budget_MiB"):
        plan_resources(shape(single_tile=True), memory_budget=1024 * MIB)
    detail = plan_resources(shape(slices=10, grids=4, batch=1024, detail_columns=45, paths=4))
    assert detail.path_tile == 4
    # Spilled slices of the tile, and the rows of its three later paths as fragments.
    assert detail.disk == 4 * 10 * 100_000 * 8 + 3 * 100_000 * 372 * 45 * 24
    wide = plan_resources(shape(slices=10, grids=40, detail_columns=45, paths=4))
    assert wide.path_tile == 1 and wide.disk == 10 * 100_000 * 8
    with pytest.raises(ConfigError, match="temporary disk"):
        plan_resources(shape(slices=10, paths=4), disk_budget=MIB)


def test_path_fragments_write_rows_in_path_order(tmp_path):
    sink = sinks.CsvSink(tmp_path)
    frames = {
        path: pl.DataFrame({"Scenario": [str(path)] * 2, "Value": [path + 0.5, None]})
        for path in range(4)
    }
    with sink.open_stream("ordered") as stream:
        fragments = sinks.PathFragments(stream)
        for path in (0, 2, 1, 3, 0, 3, 2, 1):
            fragments.append_path(path, frames[path])
        assert fragments.disk_high_water > 0
        fragments.complete(4)
        fragments.close()
        with pytest.raises(Exception, match="after it was written"):
            fragments.append_path(1, frames[1])
    with sink.open_stream("whole") as stream:
        for path in range(4):
            stream.append(frames[path])
            stream.append(frames[path])
    assert sink.path("ordered").read_bytes() == sink.path("whole").read_bytes()


def test_supplied_paths_are_read_by_path_range(tmp_path, monkeypatch):
    file, config = supplied_run(tmp_path, 8, 5, term=1)
    file.write_text(json.dumps(config))
    source = Path(config["Inputs"]["Scenarios"]["Path"])
    rows = pl.read_parquet(source)
    rows.sample(fraction=1.0, shuffle=True, seed=3).write_parquet(source, row_group_size=7)
    whole = check(file).scenarios
    monkeypatch.setattr(supplied, "INGEST_BYTES", 1)
    reads = []
    original = supplied.SuppliedScenarios._read_paths

    def counted(self, source, name, first, last):
        reads.append((name, first, last))
        return original(self, source, name, first, last)

    monkeypatch.setattr(supplied.SuppliedScenarios, "_read_paths", counted)
    tiled = check(file).scenarios
    assert whole is not None and tiled is not None
    assert tiled.ids == whole.ids and tiled.seeds == whole.seeds
    assert tiled.provenance == whole.provenance
    np.testing.assert_array_equal(tiled.weights, whole.weights)
    for name, values in whole.variables.items():
        np.testing.assert_array_equal(tiled.variables[name], values, strict=True)
    assert {(first, last) for _, first, last in reads} == {(n, n) for n in range(10, 15)}

    bad = rows.with_columns(
        pl.when((pl.col("Scenario") == 13) & (pl.col("Month") == 4))
        .then(-2.0)
        .otherwise(pl.col("roi"))
        .alias("roi")
    )
    bad.write_parquet(source)
    with pytest.raises(InputError) as tiled_error:
        check(file)
    monkeypatch.setattr(supplied, "INGEST_BYTES", 64 * 2**20)
    with pytest.raises(InputError) as whole_error:
        check(file)
    assert str(tiled_error.value) == str(whole_error.value)
    assert "scenario 13, month 4" in str(tiled_error.value)
