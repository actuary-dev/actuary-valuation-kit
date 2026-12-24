"""Shared pieces of the measured runs: discounting, sums, and blocks side by side."""

import threading
import time

import numpy as np
import pytest

from avk.model.measures.reductions import nansum, pv, quadratic
from avk.runs.blocks import side_by_side


def _one_month_at_a_time(cashflow, rates, start):
    result, carry = np.zeros_like(cashflow), np.zeros(cashflow.shape[0])
    for t in range(cashflow.shape[1] - 1, -1, -1):
        growth = 1 + rates[..., t]
        carry = cashflow[:, t] + carry / growth if start else (cashflow[:, t] + carry) / growth
        if t:
            result[:, t - 1] = carry
    return result


@pytest.mark.parametrize("start", [False, True])
@pytest.mark.parametrize("policies", [1, 7, 8, 21])
def test_present_values_have_the_bits_of_the_monthly_recursion(policies, start):
    r = np.random.default_rng(3)
    cashflow = r.normal(size=(policies, 30)) * 1e5
    own = r.uniform(-0.01, 0.02, (policies, 30))
    shared = np.broadcast_to(own[0], own.shape)
    for rates in (own, own[0], shared):
        expected = _one_month_at_a_time(cashflow, rates, start)
        assert pv(cashflow, rates, start=start).tobytes() == expected.tobytes()


def test_sums_skip_what_nansum_skips():
    values = np.random.default_rng(4).normal(size=(50, 40))
    with_gaps = np.where(values > 1, np.nan, values)
    for grid in (values, with_gaps, np.full((3, 3), np.nan), np.array([[np.inf, -np.inf]] * 2).T):
        for axis in (0, 1):
            np.testing.assert_array_equal(nansum(grid, axis), np.nansum(grid, axis=axis))


@pytest.mark.parametrize("shape", [(40,), (1, 40), (30, 40)])
@pytest.mark.parametrize("risks", [1, 2, 5, 9])
def test_correlated_capital_has_the_bits_of_einsum(shape, risks):
    r = np.random.default_rng(5)
    stack = r.uniform(0, 1e5, (*shape, risks))
    stack[..., 3, 0] = np.nan
    matrix = r.uniform(-1, 1, (risks, risks))
    expected = np.einsum("...i,ij,...j->...", stack, matrix, stack)
    np.testing.assert_array_equal(quadratic(stack, matrix), expected)


def test_blocks_come_back_in_order_and_few_are_held():
    held = most = 0
    lock = threading.Lock()

    def work(item):
        nonlocal held, most
        with lock:
            held += 1
            most = max(most, held)
        time.sleep(0.002 * (item % 3))
        return item

    found = []
    for item in side_by_side(work, range(20), 3):
        found.append(item)
        with lock:
            held -= 1
    assert found == list(range(20))
    assert most <= 4


def test_the_first_failing_block_is_the_one_reported():
    def work(item):
        time.sleep(0.01 if item == 1 else 0)
        if item:
            raise ValueError(item)
        return item

    with pytest.raises(ValueError, match="^1$"):
        list(side_by_side(work, range(4), 4))
