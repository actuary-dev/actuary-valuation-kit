"""The bounded executor route reproduces the reference route bit for bit.

`reference_project` holds the partial sums of every logical block of the book and adds them
at the end; `project` holds a bounded window of blocks and adds each path's blocks in
ascending block order as they complete. Threads, physical batches, windows, path tiles and
the order in which blocks complete must not change a bit, including for a book whose block
sums are deliberately sensitive to the order of addition.
"""

import json
from dataclasses import dataclass, replace

import numpy as np
import polars as pl
import pytest
from numba import get_num_threads, set_num_threads

from avk.api import check
from avk.assumptions.lowering import lower
from avk.demo.generate import generate
from avk.model.data import ModelPoints, ScenarioSet
from avk.model.emit.common import BLOCK
from avk.model.executor import (
    Batch,
    KernelInputs,
    LogicalBlock,
    OrderedReduction,
    OutputRequest,
    PathTile,
    Projection,
    logical_blocks,
    path_tiles,
    project,
    reference_project,
)
from avk.model.kernel import Kernel
from avk.runs.cases import case_parameters
from avk.runs.check import CheckReport, run_factory
from avk.runs.compile import product_kernel
from avk.runs.measurement import group_sum
from avk.runs.valuation import Valuation

POLICIES = 2049
PATHS = 3
YEARS = 5


@dataclass
class Book:
    report: CheckReport
    kernel: Kernel
    scenarios: dict[int, ScenarioSet]
    request: OutputRequest
    ratios: dict[str, tuple[str, str, float]]

    def inputs(self, policies: int, paths: int, start: int = 0) -> KernelInputs:
        assert self.report.points is not None
        points = ModelPoints(
            self.report.points.frame.slice(start, policies), self.report.points.fields
        )
        months = self.report.config.projection_term * 12
        parameters = {
            **Valuation.parameters,
            **case_parameters(None, months, dynamic_lapse=None),
        }
        return lower(self.report.contexts, points, self.scenarios[paths], self.kernel, parameters)


def _label(kernel: Kernel, column: str, basis: str | None) -> str:
    for key in ((column, basis), (column, None)):
        if key in kernel.layout.keys:
            return kernel.columns[kernel.layout.keys.index(key)]
    raise KeyError(column)


@pytest.fixture(scope="module")
def book(tmp_path_factory):
    folder = tmp_path_factory.mktemp("ordered")
    config = generate(folder, "TERM", POLICIES, 209)
    # The order in which blocks are added does not depend on how far they are projected.
    settings = json.loads(config.read_text())
    config.write_text(json.dumps(settings | {"Projection_Term": YEARS}))
    policies = folder / "policies.csv"
    frame = pl.read_csv(policies)
    # Alternate logical blocks differ by 2**40 in size, so adding block sums in another
    # order rounds differently.
    scale = np.where(np.arange(frame.height) // BLOCK % 2 == 0, 2.0**40, 1.0)
    frame.with_columns(pl.col("Sum Assured") * pl.Series(scale)).write_csv(policies)
    report = check(config)
    factory = run_factory(report.config)
    kernel = product_kernel(factory.definition())
    base = report.scenarios
    variables = {name: np.repeat(values, PATHS, axis=0) for name, values in base.variables.items()}
    for path in range(1, PATHS):
        variables["roi"][path, 1:] *= 1 + 0.5 * path
    paths = replace(
        base,
        variables=variables,
        ids=tuple(str(10 + path) for path in range(PATHS)),
        weights=np.full(PATHS, 1 / PATHS),
        measure="real_world",
        seeds=tuple(range(PATHS)),
    )
    schema = factory.valuation_output_schema("Valuation", report.points.frame)
    entries = tuple(_label(kernel, column, basis) for _, column, basis in schema.entries)
    ratios = {
        output: (_label(kernel, num, basis), _label(kernel, den, basis), sign)
        for output, (num, den, basis, sign) in factory.aggregate_ratios(schema).items()
    }
    aggregate = tuple(
        dict.fromkeys((*entries, *(label for n, d, _ in ratios.values() for label in (n, d))))
    )
    slices = tuple((_label(kernel, c, b), step) for _, c, b, step in schema.seriatim)
    numerators = tuple(dict.fromkeys(label for n, d, _ in ratios.values() for label in (n, d)))
    request = OutputRequest(aggregate=aggregate, slices=slices, grids=(entries[0], *numerators))
    return Book(report, kernel, {1: base, PATHS: paths}, request, ratios)


def _same(expected: Projection, actual: Projection) -> None:
    np.testing.assert_array_equal(actual.aggregate, expected.aggregate, strict=True)
    np.testing.assert_array_equal(actual.slices, expected.slices, strict=True)
    assert actual.grid_columns == expected.grid_columns
    assert expected.grids is not None and actual.grids is not None
    np.testing.assert_array_equal(actual.grids, expected.grids, strict=True)


@pytest.fixture
def threads():
    previous = get_num_threads()
    yield
    set_num_threads(previous)


@pytest.mark.parametrize("policies", [1023, 1024, 1025, 2049])
@pytest.mark.parametrize("paths", [1, PATHS])
def test_project_matches_the_reference_route(book, threads, policies, paths):
    inputs = book.inputs(policies, paths)
    set_num_threads(1)
    expected = reference_project(book.kernel, inputs, book.request)
    for workers in (1, 2):
        set_num_threads(workers)
        for batch in (None, 1023, 1024, 1025, 700):
            request = replace(book.request, batch_size=batch)
            assert_reference = reference_project(book.kernel, inputs, request)
            _same(expected, assert_reference)
            for window in (None, 1, 2):
                _same(expected, project(book.kernel, inputs, request, window=window))


def test_single_policy_batches_match(book):
    inputs = book.inputs(1025, PATHS)
    expected = reference_project(book.kernel, inputs, book.request)
    request = replace(book.request, batch_size=1)
    _same(expected, project(book.kernel, inputs, request, window=1))


@pytest.mark.parametrize("size", [1, 2])
def test_path_tiles_join_to_the_whole_run(book, size):
    inputs = book.inputs(POLICIES, PATHS)
    expected = reference_project(book.kernel, inputs, book.request)
    tiles = path_tiles(PATHS, size)
    assert tiles[-1].size == PATHS - (len(tiles) - 1) * size  # an uneven last tile at 2
    seen: list[tuple[PathTile | None, int, int]] = []

    def on_batch(batch: Batch) -> None:
        seen.append((batch.tile, batch.start, batch.grids.shape[0]))

    parts = [
        project(book.kernel, inputs, replace(book.request, batch_size=1500), paths=tile)
        for tile in tiles
    ]
    for tile, part in zip(tiles, parts, strict=True):
        assert part.tile == tile
        project(
            book.kernel,
            inputs,
            replace(book.request, batch_size=1500),
            paths=tile,
            on_batch=on_batch,
        )
    joined = Projection(
        np.concatenate([part.aggregate for part in parts]),
        np.concatenate([part.slices for part in parts]),
        parts[0].grid_columns,
        np.concatenate([part.grids for part in parts if part.grids is not None]),
    )
    _same(expected, joined)
    assert seen == [(tile, start, tile.size) for tile in tiles for start in (0, 1500)]


def test_identical_paths_keep_their_own_starting_totals(book, threads):
    inputs = book.inputs(POLICIES, PATHS)
    rates = inputs.scenarios["roi"].copy()
    rates[2] = rates[1]
    inputs = replace(inputs, scenarios={**inputs.scenarios, "roi": rates})
    request = replace(book.request, grids=(), slices=())
    opening = np.zeros((PATHS, len(request.aggregate), inputs.months))
    opening[2] = 1e16
    set_num_threads(1)
    expected = reference_project(book.kernel, inputs, request, aggregate=opening.copy())
    set_num_threads(2)
    tile = PathTile(1, 1, PATHS)
    actual = project(
        book.kernel, inputs, request, paths=tile, aggregate=opening[1:], completion=reversed
    )
    assert actual.aggregate.tobytes() == expected.aggregate[1:].tobytes()


def test_identical_paths_budget_and_queue_only_one_partial(book, monkeypatch):
    inputs = book.inputs(POLICIES, PATHS)
    inputs = replace(
        inputs, scenarios={k: np.repeat(v[:1], PATHS, axis=0) for k, v in inputs.scenarios.items()}
    )
    request = replace(book.request, slices=(), grids=())
    expected = reference_project(book.kernel, inputs, request)
    monkeypatch.setattr("avk.model.executor.PARTIAL_BYTES", expected.aggregate[0].nbytes * 3)
    calls = []
    add = OrderedReduction.add

    def record(self, block, partial):
        calls.append((block, partial.shape[0], self.total.shape[0]))
        add(self, block, partial)

    monkeypatch.setattr(OrderedReduction, "add", record)
    result = project(book.kernel, inputs, request, completion=reversed)
    assert calls == [(2, 1, 1), (1, 1, 1), (0, 1, 1)]
    assert result.aggregate.tobytes() == expected.aggregate.tobytes()


def test_shuffled_completion_keeps_the_block_order(book):
    inputs = book.inputs(POLICIES, PATHS)
    request = replace(book.request, slices=(), grids=())
    expected = reference_project(book.kernel, inputs, request)
    # The fixture is order-sensitive: the blocks' own totals, added in reverse, differ.
    blocks = logical_blocks(POLICIES)
    partials = [
        project(book.kernel, book.inputs(b.stop - b.start, PATHS, b.start), request).aggregate
        for b in blocks
    ]
    ordered = np.zeros_like(expected.aggregate)
    for partial in partials:
        ordered += partial
    np.testing.assert_array_equal(ordered, expected.aggregate, strict=True)
    backwards = np.zeros_like(expected.aggregate)
    for partial in reversed(partials):
        backwards += partial
    assert not np.array_equal(backwards, ordered)

    generator = np.random.default_rng(2)
    orders = [
        lambda done: tuple(reversed(done)),
        lambda done: tuple(int(b) for b in generator.permutation(done)),
    ]
    for completion in orders:
        for window in (None, 2, 3):
            actual = project(book.kernel, inputs, request, window=window, completion=completion)
            np.testing.assert_array_equal(actual.aggregate, expected.aggregate, strict=True)
    with pytest.raises(ValueError, match="permutation"):
        project(book.kernel, inputs, request, completion=lambda done: done[:-1])


def test_book_ratios_reconcile_with_their_sums(book):
    """Each ratio is its summed numerator over its summed denominator, and each sum is the
    policies' values added in input order within each block, blocks in order."""
    inputs = book.inputs(POLICIES, PATHS)
    request = replace(book.request, batch_size=1023)
    projection = project(book.kernel, inputs, request, window=1)
    assert projection.grids is not None and book.ratios
    for num, den, sign in book.ratios.values():
        for label in (num, den):
            grid = projection.grids[:, projection.grid_columns.index(label)]
            total = np.zeros((PATHS, inputs.months))
            for block in logical_blocks(POLICIES):
                partial = np.zeros((PATHS, inputs.months))
                for policy in range(block.start, block.stop):
                    values = grid[:, policy]
                    partial += np.where(np.isnan(values), 0.0, values)
                total += partial
            row = request.aggregate.index(label)
            np.testing.assert_array_equal(projection.aggregate[:, row], total, strict=True)
        numerator = projection.aggregate[:, request.aggregate.index(num)]
        denominator = projection.aggregate[:, request.aggregate.index(den)]
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = sign * numerator / denominator
        assert np.isfinite(ratio[:, 0]).all()


def test_ordered_reduction_holds_a_bounded_window():
    values = [1e16, 1.0, -1e16, 1.0]  # in order: 1.0; in reverse: 0.0
    total = np.zeros((1, 1, 1))
    reduction = OrderedReduction(total, window=4)
    for block in (3, 1, 2):
        reduction.add(block, np.full((1, 1, 1), values[block]))
    assert reduction.waiting == (1, 2, 3) and total[0, 0, 0] == 0.0
    reduction.add(0, np.full((1, 1, 1), values[0]))
    assert reduction.waiting == () and reduction.next == 4
    assert total[0, 0, 0] == 1.0
    backwards = 0.0
    for value in reversed(values):
        backwards += value
    assert backwards != total[0, 0, 0]

    narrow = OrderedReduction(np.zeros((1, 1, 1)), first=5, window=2)
    with pytest.raises(ValueError, match="outside the window"):
        narrow.add(7, np.zeros((1, 1, 1)))
    narrow.add(5, np.zeros((1, 1, 1)))
    with pytest.raises(ValueError, match="already added"):
        narrow.add(5, np.zeros((1, 1, 1)))
    with pytest.raises(ValueError, match="shape"):
        narrow.add(6, np.zeros((2, 1, 1)))
    with pytest.raises(ValueError, match="at least one block"):
        OrderedReduction(np.zeros((1, 1, 1)), window=0)


def test_block_and_tile_identities():
    assert logical_blocks(2049) == (
        LogicalBlock(0, 0, 1024),
        LogicalBlock(1, 1024, 2048),
        LogicalBlock(2, 2048, 2049),
    )
    assert logical_blocks(1025, offset=2048) == (
        LogicalBlock(2, 2048, 3072),
        LogicalBlock(3, 3072, 3073),
    )
    assert logical_blocks(0) == ()
    with pytest.raises(ValueError, match="block boundary"):
        logical_blocks(10, offset=7)
    assert path_tiles(5, 2) == (PathTile(0, 0, 2), PathTile(1, 2, 4), PathTile(2, 4, 5))
    assert path_tiles(3) == (PathTile(0, 0, 3),)
    with pytest.raises(ValueError):
        path_tiles(0)


def test_project_rejects_paths_outside_the_set(book):
    inputs = book.inputs(8, PATHS)
    with pytest.raises(ValueError, match="outside the scenario set"):
        project(book.kernel, inputs, book.request, paths=PathTile(0, 2, 4))
    with pytest.raises(ValueError, match="window"):
        project(book.kernel, inputs, book.request, window=0)


def test_group_totals_add_the_policies_in_row_order():
    """Threads must not change the order: the totals of 60,000 policies are exact equals."""
    draw = np.random.default_rng(5)
    cohort, paid = draw.integers(0, 7, 60_000), draw.normal(0, 1e6, 60_000)
    book = pl.DataFrame({"cohort": cohort, "paid": paid, "policies": np.ones(60_000)})
    expected = dict.fromkeys(cohort.tolist(), 0.0)
    for key, value in zip(cohort.tolist(), paid.tolist(), strict=True):
        expected[key] += value
    totals = group_sum(book, ["cohort"], ["paid", "policies"], count="rows")
    assert dict(totals.select("cohort", "paid").iter_rows()) == expected
    assert totals["cohort"].to_list() == list(expected)  # the order in which they first appear
    assert totals["policies"].to_list() == totals["rows"].to_list()
