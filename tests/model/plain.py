"""The scalar kernel run as plain Python: an oracle for the lane kernel that needs no compiler.

The generated source is executed with a stand-in for Numba. Compiled code calls the C
library Numba links for `pow`, `exp` and `log`, which can differ from Python's in the last bit,
so the stand-in calls that library too.
"""

import ctypes
import types

import numpy as np
from numba import _helperlib

from avk.model.kernel import Kernel


def _library(name, arguments):
    kind = ctypes.CFUNCTYPE(ctypes.c_double, *[ctypes.c_double] * arguments)
    return kind(_helperlib.c_helpers[name])


_POW, _EXP, _LOG = _library("pow", 2), _library("exp", 1), _library("log", 1)


def _power(a, b):
    return a * a if b == 2.0 else _POW(a, b)  # LLVM squares for an exponent of 2


def plain_rows(kernel: Kernel):
    """`kernel.run_rows` as interpreted scalar code."""
    source = kernel.source
    for old, new in (
        ("import numba\n", ""),
        ("return a ** b", "return _power(a, b)"),
        ("abs(a) ** (0.5 * b)", "_power(abs(a), 0.5 * b)"),
        ("math.exp(", "_exponential("),
        ("math.log(", "_logarithm("),
    ):
        source = source.replace(old, new)
    source = source.split("from llvmlite import ir as llvm_ir")[0] + (
        "_div =" + source.split("\n_div =", 1)[1] if "from llvmlite" in source else ""
    )
    numba = types.SimpleNamespace(njit=lambda **_: lambda function: function, prange=range)
    names = {"numba": numba, "_power": _power, "_exponential": _EXP, "_logarithm": _LOG}
    exec(compile(source, "<scalar kernel>", "exec"), names)

    def rows(lo, hi, *arguments):
        with np.errstate(all="ignore"):
            names["run_rows"](lo, hi, *arguments)

    return rows


def assert_same_bits(left, right, label=""):
    """Equal in every bit, except that any NaN equals any NaN."""
    a, b = (np.ascontiguousarray(x).view(np.uint64) for x in (left, right))
    same = (a == b) | (np.isnan(left) & np.isnan(right))
    assert same.all(), f"{label}: {int((~same).sum())} of {same.size} differ"
