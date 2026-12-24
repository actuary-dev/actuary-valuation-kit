"""Present values and sums over policy/month grids, shared by every measure."""

from functools import lru_cache
from typing import Any

import numba
import numpy as np
import numpy.typing as npt
from numba import types

Array = npt.NDArray[np.float64]
LANES = 8  # policies discounted together; never changes a number


def _discount(flow: Array, rates: Array, start: bool, result: Array) -> None:
    policies, months = flow.shape
    shared = rates.shape[0] == 1
    carry, amount, growth = np.zeros(LANES), np.zeros(LANES), np.ones(LANES)
    for first in range(0, policies, LANES):
        count = min(LANES, policies - first)
        carry[:] = 0.0
        amount[:] = 0.0
        growth[:] = 1.0
        for t in range(months - 1, -1, -1):
            for i in range(count):
                growth[i] = 1.0 + rates[0 if shared else first + i, t]
                amount[i] = flow[first + i, t]
            if start:
                for i in range(LANES):
                    carry[i] = amount[i] + carry[i] / growth[i]
            else:
                for i in range(LANES):
                    carry[i] = (amount[i] + carry[i]) / growth[i]
            if t:
                for i in range(count):
                    result[first + i, t - 1] = carry[i]
        for i in range(count):
            result[first + i, months - 1] = 0.0


@lru_cache(maxsize=1)
def _compiled() -> Any:
    """`_discount`, compiled on first use and kept in the kernel cache."""
    grid = types.Array(types.float64, 2, "A", readonly=True)  # type: ignore[no-untyped-call]
    signature = types.void(grid, grid, types.boolean, types.float64[:, ::1])
    return numba.njit(signature, cache=True, nogil=True, error_model="numpy")(_discount)


def pv(cashflow: Array, rates: Array, *, start: bool = False) -> Array:
    """End-of-month remaining PV, with start- or end-of-month cashflow timing.

    Inputs contain the zero valuation instant. The last result is zero. Rates may be
    shared (M,) or policy-specific (N,M); no mutation of kernel-owned arrays.
    """
    result = np.empty(cashflow.shape)
    _compiled()(cashflow, rates[None] if rates.ndim == 1 else rates, start, result)
    return result


def _quadratic(stack: Array, matrix: Array, result: Array) -> None:
    rows, risks = stack.shape
    for row in range(rows):
        total = 0.0
        for i in range(risks):
            for j in range(risks):
                total += stack[row, i] * matrix[i, j] * stack[row, j]
        result[row] = total


@lru_cache(maxsize=1)
def _compiled_quadratic() -> Any:
    signature = types.void(types.float64[:, ::1], types.float64[:, ::1], types.float64[::1])
    return numba.njit(signature, cache=True, nogil=True)(_quadratic)


def quadratic(stack: Array, matrix: Array) -> Array:
    """`stack @ matrix @ stack` over the last axis, term by term in the order of
    `np.einsum("...i,ij,...j->...")`, so with its bits."""
    risks = stack.shape[-1]
    result = np.empty(stack.size // risks)
    rows = np.array(stack, dtype=np.float64, order="C", copy=None).reshape(-1, risks)
    _compiled_quadratic()(rows, np.array(matrix, dtype=np.float64, order="C"), result)
    return result.reshape(stack.shape[:-1])


def nansum(values: Array, axis: int) -> Array:
    """`np.nansum`, without copying a grid that has no NaN: any NaN shows in the plain sum."""
    with np.errstate(invalid="ignore"):
        total: Array = np.sum(values, axis=axis)
    return np.nansum(values, axis=axis) if np.isnan(total).any() else total
