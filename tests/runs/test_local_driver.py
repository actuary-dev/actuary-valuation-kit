"""The default CPU driver reproduces the reference driver bit for bit.

The default (`local`) driver adds each policy into a buffer of its work item laid out like
the scenario-dependent scratch, and adds a scenario-independent output column once per
policy for all paths. The `reference` driver, the earlier one, adds into the partials
directly. Both must make the same additions in the same order, so every aggregate, slice
and grid agrees in every bit: across threads, physical batches, scenario tiles, path tiles,
NaN (skipped) and negative zero, for a book with pre-issue policies, maturity benefits,
backward reserves and months after maturity.
"""

import json
from dataclasses import dataclass, replace
from functools import partial

import numpy as np
import polars as pl
import pytest
from numba import get_num_threads, set_num_threads

import avk.runs.compile as compile_module
from avk.api import check, run
from avk.assumptions.lowering import lower
from avk.demo.generate import generate
from avk.model.data import ScenarioSet
from avk.model.emit import numba_cpu
from avk.model.executor import KernelInputs, OutputRequest, PathTile, Projection, project
from avk.model.kernel import Kernel, compile_product, emit_product
from avk.runs.cases import case_parameters
from avk.runs.check import CheckReport, run_factory
from avk.runs.valuation import Valuation

POLICIES = 2049
PATHS = 3


@dataclass
class Book:
    code: str
    report: CheckReport
    kernels: dict[str, Kernel]
    inputs: KernelInputs
    request: OutputRequest


def _label(kernel: Kernel, column: str, basis: str | None) -> str:
    for key in ((column, basis), (column, None)):
        if key in kernel.layout.keys:
            return kernel.columns[kernel.layout.keys.index(key)]
    raise KeyError(column)


def _shifted(base: ScenarioSet, paths: int) -> ScenarioSet:
    variables = {name: np.repeat(v, paths, axis=0) for name, v in base.variables.items()}
    shifts = np.linspace(0.0, 0.0004, paths)[:, None]
    for name in ("roi", "reference_forward"):
        if name in variables:
            variables[name] = variables[name] + shifts
    return replace(
        base,
        variables=variables,
        ids=tuple(str(path + 1) for path in range(paths)),
        weights=np.full(paths, 1 / paths),
        measure="real_world",
        seeds=tuple(range(paths)),
    )


def _book(folder, code: str) -> Book:
    config = generate(folder, code, POLICIES, 209)
    settings = json.loads(config.read_text())
    if code == "TERM":
        # Some policies start after the valuation date: their first months are pre-issue.
        policies = folder / "policies.csv"
        frame = pl.read_csv(policies, infer_schema_length=None)
        frame.with_columns(
            pl.when(pl.int_range(pl.len()) % 97 == 5)
            .then(pl.lit("2026-04-01"))
            .otherwise(pl.col("Policy Start Date"))
            .alias("Policy Start Date")
        ).write_csv(policies)
    report = check(config)
    assert report.points is not None and report.scenarios is not None
    factory = run_factory(report.config)
    definition = factory.definition()
    bases = tuple(getattr(definition, "BASES", ()))
    kernels = {
        driver: compile_product(definition, bases=bases, driver=driver)
        for driver in numba_cpu.DRIVERS
    }
    kernel = kernels["local"]
    schema = factory.valuation_output_schema(report.config.run_type, report.points.frame)
    labels = [_label(kernel, column, basis) for _, column, basis in schema.entries]
    for num, den, basis, _ in factory.aggregate_ratios(schema).values():
        labels += [_label(kernel, num, basis), _label(kernel, den, basis)]
    months = settings["Projection_Term"] * 12
    parameters = {
        **Valuation.parameters,
        **case_parameters(None, months, dynamic_lapse=report.config.dynamic_lapse),
    }
    inputs = lower(
        report.contexts, report.points, _shifted(report.scenarios, PATHS), kernel, parameters
    )
    request = OutputRequest(
        aggregate=tuple(dict.fromkeys(labels)),
        slices=tuple(
            (_label(kernel, column, basis), step) for _, column, basis, step in schema.seriatim
        ),
        grids=tuple(dict.fromkeys(labels))[:6],
        batch_size=700,
    )
    return Book(code, report, kernels, inputs, request)


@pytest.fixture(scope="module", params=["TERM", "NONPAR_SAVINGS"])
def book(request, tmp_path_factory):
    return _book(tmp_path_factory.mktemp(request.param.lower()), request.param)


def _bits(array: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(array).view(np.uint64)


def _same(left: Projection, right: Projection) -> None:
    assert left.aggregate.shape == right.aggregate.shape
    assert (_bits(left.aggregate) == _bits(right.aggregate)).all()
    assert (_bits(left.slices) == _bits(right.slices)).all()
    if left.grids is not None or right.grids is not None:
        assert left.grids is not None and right.grids is not None
        assert (_bits(left.grids) == _bits(right.grids)).all()


def _project(book: Book, driver: str, inputs: KernelInputs | None = None, **options):
    request = options.pop("request", book.request)
    return project(book.kernels[driver], inputs or book.inputs, request, **options)


def test_reference_driver_is_the_earlier_source(book):
    # The oracle is the earlier kernel itself: the reference source differs from the
    # default only in the driver, and the default adds a work-item buffer.
    definition = run_factory(book.report.config).definition()
    bases = tuple(getattr(definition, "BASES", ()))
    reference = emit_product(definition, bases=bases, driver="reference").source
    local = emit_product(definition, bases=bases).source
    head = reference.split("\ndef run_rows(")[0]
    assert local.split("\ndef run_rows(")[0] == head
    assert "acc = np.empty" in local and "acc = np.empty" not in reference
    with pytest.raises(ValueError, match="unknown driver"):
        emit_product(definition, bases=bases, driver="fast")


def test_book_covers_the_pruning_cases(book):
    # The request reads a backward-pass (reserve) column; the books hold policies before
    # issue (TERM), maturities inside the horizon and the months after them.
    kernel = book.kernels["local"]
    months = book.inputs.months
    backward = {
        kernel.columns[kernel.layout.keys.index(key)]
        for stage in kernel.ir.passes
        if stage.direction == "backward"
        for key in stage.members
    }
    assert backward & set(book.request.aggregate)
    result = _project(book, "local")
    assert result.aggregate.shape[2] == months
    if book.code == "TERM":
        duration = book.inputs.fields["Duration_in_Months"]
        remaining = book.inputs.fields["Policy_Term"] * 12 - duration
        assert (duration < 0).any()  # pre-issue months
        assert ((remaining > 0) & (remaining < months)).any()  # a tail after maturity
    else:
        index = next(
            k
            for k, label in enumerate(book.request.aggregate)
            if label.split("@")[0] == "maturity_benefits"
        )
        paid = result.aggregate[0, index]
        assert (paid > 0).any()  # maturity benefits inside the horizon
        assert paid[-1] == 0.0  # and months after the last maturity


@pytest.mark.parametrize("threads", [1, 2])
def test_drivers_agree_across_batches_and_tiles(book, threads):
    previous = get_num_threads()
    set_num_threads(min(threads, previous))
    try:
        reference = _project(book, "reference")
        for options in (
            {},
            {"scenario_tile": 1},
            {"scenario_tile": 2},
            {"request": replace(book.request, batch_size=1024)},
            {"request": replace(book.request, batch_size=None), "window": 1},
        ):
            local = _project(book, "local", **options)
            options.pop("window", None)
            _same(_project(book, "reference", **options), local)
            _same(reference, local)
    finally:
        set_num_threads(previous)


def test_a_book_without_grids_is_projected_in_one_call(book):
    kernel, calls = next(iter(book.kernels.values())), []

    def spy(lo, hi, *arguments):
        calls.append((lo, hi))
        kernel.run_rows(lo, hi, *arguments)

    request = replace(book.request, grids=(), diagnostics=False, batch_size=700)
    watched = project(replace(kernel, run_rows=spy), book.inputs, request)
    assert calls == [(0, POLICIES)]
    _same(watched, project(kernel, book.inputs, replace(request, batch_size=None)))


def test_drivers_agree_on_path_tiles(book):
    whole = _project(book, "reference")
    for tile in (PathTile(0, 0, 2), PathTile(1, 2, 3)):
        local = _project(book, "local", paths=tile)
        assert (_bits(local.aggregate) == _bits(whole.aggregate[tile.start : tile.stop])).all()
        _same(_project(book, "reference", paths=tile), local)


def test_a_projection_reuses_the_compiled_signature(book):
    # `compile_product` compiles one signature with writable arrays. The packed inputs
    # must match it: a read-only array (such as a frozen curve) makes Numba compile the
    # whole kernel again on the first call, which doubled the first-run compile time.
    assert book.kernels["local"].layout.curves
    for driver, kernel in book.kernels.items():
        _project(book, driver)
        signatures = getattr(kernel.run_rows, "signatures", None)
        if signatures is not None:  # absent under NUMBA_DISABLE_JIT=1
            assert len(signatures) == 1, driver


def test_drivers_agree_with_nan_and_negative_zero(book):
    # NaN fields make whole policies NaN (skipped in aggregates); negative-zero fields give
    # -0.0 cashflows. Both reach scenario-independent and scenario-dependent columns.
    fields = dict(book.inputs.fields)
    name = max(fields, key=lambda field: float(np.abs(fields[field]).max()))
    values = fields[name].copy()
    values[3::11] = np.nan
    values[7::13] = -0.0
    values[: 1024 + 5] = np.where(np.arange(1024 + 5) % 2 == 0, np.nan, values[: 1024 + 5])
    inputs = replace(book.inputs, fields={**fields, name: values})
    reference = _project(book, "reference", inputs)
    assert np.isnan(reference.slices).any()
    local = _project(book, "local", inputs)
    _same(reference, local)
    _same(_project(book, "reference", inputs, scenario_tile=1), local)


def test_valuation_files_are_byte_identical(tmp_path, monkeypatch):
    # A complete three-path valuation writes the same bytes with either driver.
    config = generate(tmp_path / "book", "TERM", 300, 209)
    base = check(config).scenarios
    assert base is not None
    from avk.esg.library import write_parquet

    scenarios = tmp_path / "paths.parquet"
    write_parquet(_shifted(base, PATHS), scenarios)
    settings = json.loads(config.read_text())
    settings["Inputs"]["Scenarios"] = {
        "Source": "parquet",
        "Path": str(scenarios),
        "Settings": {"Measure": "real_world"},
    }
    used: list[dict[str, str]] = []
    settings["Scenario_Summary"] = {"Percentiles": [0.5], "CTE_Levels": [0.9], "Tail": "upper"}
    outputs = {}
    for driver in ("reference", "local"):
        monkeypatch.setattr(
            compile_module, "compile_product", partial(compile_product, driver=driver)
        )
        monkeypatch.setattr(compile_module, "_KERNELS", {})  # a process keeps its kernels
        settings["Output_path"] = str(tmp_path / driver)
        file = tmp_path / f"{driver}.json"
        file.write_text(json.dumps(settings))
        result = run(file)
        assert dict(result.kernels) not in used
        used.append(dict(result.kernels))
        outputs[driver] = {path.name: path.read_bytes() for path in result.files}
    assert outputs["reference"] == outputs["local"]
    assert len(outputs["local"]) >= 3
