"""The valuation exports are byte-identical across batch and thread settings."""

import hashlib
import json

import numba

from avk.api import run


def test_valuation_outputs_are_batch_and_thread_invariant(par_case, parity_rows, par_run, tmp_path):
    par_case(parity_rows)
    base = json.loads(par_run.with_name("core.json").read_text())
    previous_threads = numba.get_num_threads()
    expected = None
    try:
        for threads in (1, 4):
            numba.set_num_threads(threads)
            for size in (1, 7, 40):
                folder = tmp_path / f"batch-{size}-threads-{threads}"
                config = par_run.with_name("invariance.json")
                config.write_text(
                    json.dumps({**base, "Batch_Size": size, "Output_seriatim_cf_flag": 1})
                )
                run(config, output=folder)
                actual = {}
                for path in folder.glob("PARTICIPATING_Base_*.csv"):
                    with path.open("rb") as data:
                        actual[path.name] = hashlib.file_digest(data, "sha256").hexdigest()
                assert len(actual) == 3
                if expected is None:
                    expected = actual
                assert actual == expected, (size, threads)
    finally:
        numba.set_num_threads(previous_threads)
