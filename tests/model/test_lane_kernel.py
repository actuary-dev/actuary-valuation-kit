"""Every operator, lookup rule and storage class of the lane kernel, against scalar code."""

from dataclasses import replace

import llvmlite.binding as llvm
import numpy as np
import pytest
from numba import _helperlib, get_num_threads, set_num_threads

from avk.model.data import Axis, Table
from avk.model.emit import lanes
from avk.model.executor import KernelInputs, OutputRequest, PathTile, project
from avk.model.kernel import compile_product
from avk.model.lang import (
    Component,
    Product,
    clip,
    curve,
    exp,
    floor,
    fma,
    if_,
    int_axis,
    keymap,
    log,
    nxt,
    param,
    prev,
    run_param,
    scen,
    sqrt,
    table,
)
from avk.model.native import LaneRows
from tests.model.plain import assert_same_bits, plain_rows

MONTHS = 30
SPECIAL = [0.0, -0.0, 1.0, -1.0, 0.5, 2.0, -2.5, 12.0, 1e-310, 1e200, -1e200, np.inf, -np.inf]
SPECIAL += [np.nan, 709.5, -745.0, 3.0, 1000.0, 0.1, 2.0**45]


class Values(Component):
    rates = table(
        "rates",
        axes=(
            int_axis("row", below="zero_rows", above="zero"),
            keymap("k", unknown="error", above="zero"),
        ),
    )
    held = table("held", axes=(int_axis("place", below="clamp", above="clamp"),))
    annual = curve("annual", below="clamp", above="clamp")
    edge = param("edge")
    shift = run_param("shift")
    monthly = run_param("monthly", monthly=True)
    roi = scen("roi")

    def shared(self, t):
        """No policy and no path changes it."""
        return (1 + self.annual[t // 12]) ** (t / 12) * self.edge + self.monthly[t]

    def shared_path(self, t):
        """No policy changes it."""
        return prev(self.shared_path, 1.0) / (1 + self.roi[t])

    def divide(self, t):
        """Division by anything, zero included."""
        return self.policy.a / self.policy.b + (self.policy.a - t) / (self.policy.b - 1)

    def whole(self, t):
        """Whole division of anything."""
        return self.policy.a // self.policy.b

    def rest(self, t):
        """The remainder of anything."""
        return self.policy.a % self.policy.b

    def month(self, t):
        """The calendar month of a policy, from whole numbers."""
        return (self.policy.c + t) % 12

    def year(self, t):
        """A policy year, from whole numbers."""
        return (self.policy.c + t) // 12

    def power(self, t):
        """Any power, with a changing exponent."""
        return self.policy.a ** (self.policy.b + self.month(t))

    def root(self, t):
        """Fixed powers."""
        return abs(self.policy.a) ** (1 / 12) + self.policy.b**2 + self.policy.a**-1

    def functions(self, t):
        """Exponential, logarithm, square root and floor."""
        return (
            exp(self.policy.a - t) + log(self.policy.b) * sqrt(self.policy.a) + floor(self.policy.b)
        )

    def least(self, t):
        """NaN and ties in min, max and clip."""
        return min(self.policy.a, self.policy.b, t) + max(self.policy.b, self.policy.a, 0.0)

    def held_in(self, t):
        """A clipped value and its sign."""
        return -clip(self.policy.a, -1.0, self.policy.b)

    def fused(self, t):
        """One rounding."""
        return fma(clip(self.policy.a, -1e9, 1e9), 1.1, -clip(self.policy.b, -1e9, 1e9))

    def tests(self, t):
        """Comparisons, and, or, not, and a chosen branch."""
        return if_(self.policy.a > 0 and self.policy.b != t, self.policy.a, 2.0) + if_(
            self.policy.a <= self.policy.b or not self.policy.c >= t, 1.0, self.policy.b
        ) * (t == 3)

    def looked_up(self, t):
        """Integer axes that clamp or give zero, and a key a policy may not have."""
        return self.rates[self.row(t), self.policy.k] + self.held[self.place(t)]

    def row(self, t):
        """An index that leaves its axis at both ends."""
        return self.year(t) - 1

    def place(self, t):
        """An index that may be a fraction, NaN or infinite."""
        return self.policy.b + t

    def state(self, t):
        """A running balance, with a default that depends on the policy."""
        return prev(self.state, self.policy.c) * (1 + self.roi[t]) + self.month(t)

    def lagged(self, t):
        """Two readers of one column with different defaults."""
        return prev(self.state, 0.0) + prev(self.month, 7.0)

    def reserve(self, t):
        """A backward recursion over forward columns, path by path."""
        return (nxt(self.reserve, 0.0) + self.state(t)) / (1 + self.roi[t])

    def release(self, t):
        """A second forward pass over the backward one."""
        return prev(self.reserve, 0.0) - self.reserve(t) + nxt(self.state, 1.0) + self.shared(t)


class Everything(Values, Product):
    CODE, LABEL, BASES, FIELDS = "EVERYTHING", "Everything", ("be",), ("a", "b", "c", "k")


def _axis(name, kind, start, size, below, above, unknown=None):
    keys = tuple(range(size)) if kind == "keymap" else ()
    return Axis(name, kind, start, size, below, above, keys, unknown)


@pytest.fixture(scope="module")
def kernel():
    return compile_product(Everything, bases=("be",))


def _inputs(paths, policies=2049):
    rng = np.random.default_rng(5)
    pairs = np.array([(a, b) for a in SPECIAL for b in SPECIAL])
    ordinary = rng.normal(0.0, 30.0, (policies - len(pairs), 2))
    ordinary[::3] = np.round(ordinary[::3])
    a, b = np.concatenate([pairs, ordinary])[rng.permutation(policies)].T
    count = rng.integers(-20, 300, policies).astype(float)
    rates = Table(
        "rates",
        (
            _axis("row", "int", 2, 9, "zero_rows", "zero"),
            _axis("k", "keymap", None, 3, None, "zero", "error"),
        ),
        rng.uniform(0, 1, (9, 3)),
        {},
    )
    held = Table(
        "held", (_axis("place", "int", -3, 40, "clamp", "clamp"),), rng.uniform(0, 1, 40), {}
    )
    return KernelInputs(
        fields={"a": a, "b": b, "c": count, "k": np.zeros(policies)},
        keys={("rates", 1): rng.integers(-1, 3, policies)},
        tables={"rates": rates, "held": held},
        params={"be": np.array([1.5])},
        scenarios={"roi": rng.uniform(-0.01, 0.02, (paths, MONTHS))},
        policies=policies,
        paths=paths,
        months=MONTHS,
        run_params={"shift": 0.25},
        curves={"annual": np.array([0.01, 0.03]), "monthly": np.linspace(0, 1, MONTHS)},
    )


@pytest.mark.parametrize("paths", [1, 3])
def test_every_operation_matches_the_scalar_kernel(kernel, paths):
    few = _inputs(paths, 419)
    request = OutputRequest(
        aggregate=kernel.columns, slices=(("reserve", 0), ("shared", 4)), diagnostics=True
    )
    plain = project(replace(kernel, run_rows=plain_rows(kernel)), few, request)
    lanes = project(kernel, few, request)
    for k, name in enumerate(lanes.grid_columns):
        assert_same_bits(lanes.grids[:, k], plain.grids[:, k], name)
    for k, name in enumerate(request.aggregate):
        assert_same_bits(lanes.aggregate[:, k], plain.aggregate[:, k], f"total {name}")
    assert_same_bits(lanes.slices, plain.slices, "slices")
    assert np.isnan(plain.grids).any() and np.isinf(plain.grids).any()
    # A grid's NaN has the same bits in every run, whatever sign the arithmetic gave it.
    undefined = lanes.grids[np.isnan(lanes.grids)]
    assert (undefined.view(np.uint64) == np.array(np.nan).view(np.uint64)).all()


@pytest.mark.parametrize("paths", [1, 3])
def test_no_tile_batch_window_or_thread_count_changes_a_bit(kernel, paths):
    inputs = _inputs(paths)
    request = OutputRequest(
        aggregate=kernel.columns,
        slices=(("state", 7), ("shared_path", 2)),
        grids=("release", "shared"),
    )
    whole = project(kernel, inputs, request)
    before = get_num_threads()
    try:
        for threads, options, batch in (
            (1, {}, None),
            (2, {"scenario_tile": 1}, 700),
            (before, {"scenario_tile": 2, "window": 1}, 1024),
        ):
            set_num_threads(min(threads, before))
            again = project(kernel, inputs, replace(request, batch_size=batch), **options)
            assert_same_bits(again.aggregate, whole.aggregate)
            assert_same_bits(again.slices, whole.slices)
            assert_same_bits(again.grids, whole.grids)
            apart = project(kernel, inputs, replace(request, aggregate=(), batch_size=batch))
            assert_same_bits(apart.grids, whole.grids)
            assert_same_bits(apart.slices, whole.slices)
    finally:
        set_num_threads(before)
    last = project(kernel, inputs, request, paths=PathTile(0, paths - 1, paths))
    assert_same_bits(last.aggregate, whole.aggregate[-1:])


@pytest.mark.parametrize("paths", [1, 3])
def test_values_no_later_month_reads_can_share_a_small_buffer(kernel, monkeypatch, tmp_path, paths):
    inputs = _inputs(paths, 419)
    request = OutputRequest(kernel.columns, (("reserve", 0), ("shared", 4)), diagnostics=True)
    whole = project(kernel, inputs, request)
    monkeypatch.setattr(lanes, "BRIEF", 3)
    rows = LaneRows(kernel.run_rows.ir, kernel.layout, tmp_path)
    shared = project(replace(kernel, run_rows=rows), inputs, request)
    (form,) = rows._forms.values()
    assert len(form.groups) > len(form.plan.stages)
    for name in ("aggregate", "slices", "grids"):
        assert_same_bits(getattr(shared, name), getattr(whole, name), name)


@pytest.mark.parametrize("name", ["release", "lagged", "shared_path", "month"])
def test_many_paths_compute_only_what_a_request_needs(kernel, name):
    inputs = _inputs(3, 419)
    whole = project(kernel, inputs, OutputRequest(kernel.columns, diagnostics=True))
    row = kernel.columns.index(name)
    for request in (
        OutputRequest((name,)),
        OutputRequest(("reserve",), grids=(name,)),
        OutputRequest((), slices=((name, 4),)),
    ):
        part = project(kernel, inputs, request)
        if name in request.aggregate:
            assert_same_bits(part.aggregate[:, 0], whole.aggregate[:, row], name)
        elif request.grids:
            assert_same_bits(part.grids[:, 0], whole.grids[:, row], name)
        else:
            assert_same_bits(part.slices[:, 0], whole.grids[:, row, :, 4], name)
    form = kernel.run_rows._forms[frozenset({(name, None)})]
    computed = {key for stage in form.plan.stages for key in stage.members}
    assert (name, None) in computed and len(computed) < len(kernel.columns) / 2


def test_powers_come_from_the_scalar_kernels_library(kernel):
    # Another `pow` in the process may differ from Numba's in the last bit.
    kernel.run_rows.build()
    for name in ("pow", "exp", "log", "fmod"):
        assert llvm.address_of_symbol(name) == _helperlib.c_helpers[name]
