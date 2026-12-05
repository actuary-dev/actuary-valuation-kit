"""Participating IFRS 17 and capital files are bitwise batch/thread invariant."""

import json
from itertools import product

import numba
import numpy as np

from avk.api import run
from avk.cli import main

from .parity_map import ifrs17_label
from .test_ifrs17_run import measurement_config
from .test_stress_capital import capital_config


def test_ifrs17_and_capital_batch_thread_bytes(par_run, par_projection, parity_rows, tmp_path):
    scenarios = tuple(product((1, 7, 40), (1, 4)))
    old_threads = numba.get_num_threads()
    try:
        baseline_columns = None
        for batch, threads in scenarios:
            numba.set_num_threads(threads)
            projected = par_projection(parity_rows, batch_size=batch)
            current = {
                name: np.ascontiguousarray(values).view(np.uint64)
                for name, values in projected.columns.items()
                if ifrs17_label(name)
            }
            if baseline_columns is None:
                baseline_columns = current
            assert current.keys() == baseline_columns.keys()
            for name, values in current.items():
                np.testing.assert_array_equal(values, baseline_columns[name])
        for mode, config in (
            ("measurement", measurement_config(par_run, parity_rows)),
            ("capital", capital_config(par_run, parity_rows)),
        ):
            baseline = None
            original = json.loads(config.read_text())
            for batch, threads in scenarios:
                numba.set_num_threads(threads)
                config.write_text(json.dumps({**original, "Batch_Size": batch}))
                folder = tmp_path / f"{mode}-{batch}-{threads}"
                if mode == "capital":
                    assert (
                        main(
                            ["run", str(config), "--output", str(folder), "--write-policy-capital"]
                        )
                        == 0
                    )
                else:
                    run(config, output=folder)
                actual = {path.name: path.read_bytes() for path in folder.glob("*.csv")}
                if baseline is None:
                    baseline = actual
                assert actual and actual == baseline
    finally:
        numba.set_num_threads(old_threads)
