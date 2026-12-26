"""The compiled kernel borrows mathematical functions that Numba keeps to itself."""

import importlib

import pytest

NEEDED = ("pow", "exp", "log", "fmod")  # the functions formulas can call


def missing_functions(helpers, names) -> str:
    """What the kernel needs from this Numba and does not find, in words; else nothing."""
    if helpers is None:
        return "numba._helperlib.c_helpers, the table of Numba's own mathematical functions"
    if names is None:
        return "numba.core.intrinsics.INTR_MATH, the names of those functions"
    lost = sorted({name for name in {*names, *NEEDED} if not helpers.get(name)})
    lost += [f"{name} in INTR_MATH" for name in NEEDED if name not in names]
    return ", ".join(lost)


def test_numba_still_offers_the_functions_the_kernel_borrows():
    numba = importlib.import_module("numba")
    helpers = vars(importlib.import_module("numba._helperlib")).get("c_helpers")
    names = vars(importlib.import_module("numba.core.intrinsics")).get("INTR_MATH")
    missing = missing_functions(helpers, names)
    assert not missing, (
        f"Numba {numba.__version__} on this system no longer offers: {missing}. AVK's compiled "
        "kernel takes pow, exp, log and fmod from Numba so that its results equal the scalar "
        "formulas to the last bit. No product can run until `Loaded` in avk/model/native.py "
        "finds these functions elsewhere. Keep the previous Numba version until then."
    )


ALL = dict.fromkeys(NEEDED, 1)


@pytest.mark.parametrize(
    ("helpers", "names", "expected"),
    [
        (ALL, NEEDED, ""),
        (None, NEEDED, "c_helpers"),
        (ALL, None, "INTR_MATH"),
        ({**ALL, "pow": 0}, NEEDED, "pow"),
        (ALL, NEEDED[:-1], "fmod in INTR_MATH"),
    ],
)
def test_the_message_names_what_is_missing(helpers, names, expected):
    found = missing_functions(helpers, names)
    assert expected in found if expected else found == ""
