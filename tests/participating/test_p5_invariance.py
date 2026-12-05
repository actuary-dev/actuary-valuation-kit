"""Dynamic crash-path diagnostics are byte-identical across execution settings."""

from itertools import product

import numba

from .p5_fingerprint import hashes, single_path
from .test_p5_dynamic_lapses import ACTIONS_ON


def test_dynamic_crash_batch_and_thread_invariance(action_paths, parity_rows, par_projection):
    report = action_paths(parity_rows)
    crash = single_path(report.scenarios, "4")
    previous_threads = numba.get_num_threads()
    expected = None
    try:
        for batch, threads in product((1, 7, 40), (1, 4)):
            numba.set_num_threads(threads)
            current = hashes(
                par_projection(
                    report=report,
                    scenarios=crash,
                    fields=ACTIONS_ON,
                    batch_size=batch,
                )
            )
            if expected is None:
                expected = current
            assert current == expected, (batch, threads)
    finally:
        numba.set_num_threads(previous_threads)
