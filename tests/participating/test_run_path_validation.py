import json

import pytest

from avk.api import ConfigError, check


@pytest.mark.parametrize(
    ("config", "run_type"), [("measurement", "IFRS17"), ("capital", "StressCapital")]
)
def test_non_valuation_runs_reject_ambiguous_multiple_paths(par_run, config, run_type):
    static = json.loads(par_run.with_name("participating_static_paths.json").read_text())
    path = par_run.with_name(f"{config}.json")
    settings = json.loads(path.read_text())
    settings["Inputs"]["Scenarios"] = static["Inputs"]["Scenarios"]
    supplied = path.with_name(f"{config}-with-paths.json")
    supplied.write_text(json.dumps(settings), encoding="utf-8")
    with pytest.raises(ConfigError, match=f"{run_type} requires a single scenario path"):
        check(supplied)
