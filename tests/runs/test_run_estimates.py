"""Estimates come from recorded runs of the same kind, and say so when there are none."""

import json
from dataclasses import asdict, replace

import pytest

from avk.api import run
from avk.demo.generate import generate
from avk.runs import estimates
from avk.runs.estimates import Workload, estimate_run, predict, read_history

KERNELS = {"TERM": "k1"}
BASE = Workload(
    run_type="Valuation",
    products=("TERM",),
    policies=1000,
    paths=1,
    months=372,
    cases=0,
    stresses=0,
    detail=False,
    aggregate_only=False,
    summary=False,
    streamed=False,
    batch_size=1024,
    options="",
    threads=8,
    processor="here",
)


def record(work: Workload, seconds: float, *, compile: float = 0.0, kernels=KERNELS) -> dict:
    timings = {"wall": seconds + compile, "stage_compile": compile}
    return {"workload": asdict(work), "kernel_identities": kernels, "timings": timings}


def past(*sizes: int, fixed: float = 2.0, rate: float = 0.001) -> list[dict]:
    return [record(replace(BASE, policies=n), fixed + rate * n) for n in sizes]


def test_a_fixed_part_and_a_rate_are_recovered():
    seconds, low, high, runs, largest = predict(
        replace(BASE, policies=50_000), KERNELS, past(1000, 20_000, 40_000)
    )
    assert seconds == pytest.approx(52.0) and runs == 3 and largest == 40_000
    assert low == pytest.approx(52.0 / 1.15) and high == pytest.approx(52.0 * 1.15)


def test_policies_and_paths_are_one_size():
    target = replace(BASE, policies=500, paths=100)
    assert predict(target, KERNELS, past(1000, 40_000))[0] == pytest.approx(52.0)


def test_compiling_is_left_out_of_the_run():
    history = [record(BASE, 3.0, compile=30.0), record(replace(BASE, policies=3000), 5.0)]
    assert predict(replace(BASE, policies=2000), KERNELS, history)[0] == pytest.approx(4.0)


@pytest.mark.parametrize(
    "change",
    [
        {"threads": 4},
        {"processor": "elsewhere"},
        {"months": 120},
        {"detail": True},
        {"cases": 1},
        {"batch_size": 4096},
        {"options": "rollforward"},
        {"run_type": "IFRS17"},
    ],
)
def test_other_kinds_of_run_are_not_evidence(change):
    assert predict(replace(BASE, **change), KERNELS, past(1000, 2000)) is None


def test_another_kernel_is_not_evidence():
    assert predict(BASE, {"TERM": "k2"}, past(1000, 2000)) is None


def test_one_size_scales_up_but_never_down():
    history = past(1000) * 3
    assert predict(replace(BASE, policies=4000), KERNELS, history)[0] == pytest.approx(12.0)
    assert predict(replace(BASE, policies=10), KERNELS, history)[0] == pytest.approx(3.0)


def test_the_range_widens_with_noise_and_with_distance():
    noisy = [*past(1000, 20_000), record(replace(BASE, policies=40_000), 80.0)]
    _, low, high, *_ = predict(replace(BASE, policies=30_000), KERNELS, noisy)
    assert high / low > 1.15**2 + 0.5
    seconds, low, high, *_ = predict(
        replace(BASE, policies=900_000), KERNELS, past(1000, 2000, 3000)
    )
    assert high == pytest.approx(seconds * 1.5)


def test_more_time_is_never_predicted_as_less():
    falling = [record(replace(BASE, policies=n), t) for n, t in ((1000, 5.0), (2000, 4.0))]
    few, many = (predict(replace(BASE, policies=n), KERNELS, falling)[0] for n in (1000, 9000))
    assert 4.0 <= few <= many <= 5.0


def test_records_feed_the_next_estimate(tmp_path, monkeypatch):
    file = generate(tmp_path / "book", "TERM", 4, 209)
    config = json.loads(file.read_text()) | {"Projection_Term": 1}
    file.write_text(json.dumps(config))
    store = tmp_path / "runs"
    nothing = estimate_run(file, history=[store])
    assert nothing.seconds is None and nothing.runs == 0 and "no time estimate" in nothing.note
    run(file, output=store / "one")
    saved = json.loads((store / "one" / "run_record.json").read_text())
    assert saved["workload"]["policies"] == 4 and saved["workload"]["run_type"] == "Valuation"
    (build,) = saved["kernel_builds"]
    assert build["identity"] == saved["kernel_identities"]["TERM"]
    found = estimate_run(file, history=[store])
    wall = saved["timings"]["wall"] - saved["timings"]["stage_compile"]
    assert found.seconds == pytest.approx(wall) and found.low < found.seconds < found.high
    assert found.compiled and found.compile_seconds == 0.0
    listed = estimates.run_kernels(file)
    cold = [replace(info, compiled=False) for info in listed]
    monkeypatch.setattr(estimates, "run_kernels", lambda config, root=None: cold)
    assert estimate_run(file, history=[store]).compile_seconds is None or not build["cache_hit"]
    saved["kernel_builds"] = [{**build, "cache_hit": False, "seconds": 12.5}]
    (store / "one" / "run_record.json").write_text(json.dumps(saved))
    later = estimate_run(file, history=[store])
    assert not later.compiled and later.compile_seconds == 12.5
    assert "From 1 recorded run with the same options and formulas" in later.note
    assert "must also be compiled" in later.note


def test_unreadable_failed_and_older_records_are_skipped(tmp_path):
    good = json.loads(json.dumps({**record(BASE, 3.0), "status": "completed"}))
    for name, text in {
        "broken": "{",
        "failed": json.dumps({**good, "status": "failed"}),
        "older": json.dumps({"status": "completed", "timings": {"wall": 1}}),
        "good": json.dumps(good),
    }.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "run_record.json").write_text(text)
    assert read_history([tmp_path]) == [good]
    changed = {**good, "workload": {"run_type": "Valuation"}}
    assert predict(BASE, KERNELS, [changed, good])[3] == 1


def test_the_command_says_what_the_estimate_rests_on(tmp_path, capsys):
    from avk.cli import main

    file = generate(tmp_path / "book", "TERM", 4, 209)
    file.write_text(json.dumps(json.loads(file.read_text()) | {"Projection_Term": 1}))
    store = tmp_path / "runs"
    command = ["estimate", str(file), "--history", str(store)]
    assert main(command) == 0
    assert "no time estimate" in capsys.readouterr().out
    assert main(["compile", "--run", str(file)]) == 0
    assert capsys.readouterr().out.startswith("TERM: ")
    assert main(["run", str(file), "--output", str(store / "one")]) == 0
    capsys.readouterr()
    assert main(command) == 0
    shown = capsys.readouterr().out
    assert "about " in shown and "From 1 recorded run" in shown and "already compiled" in shown
    assert main([*command, "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    assert found["runs"] == 1 and found["compiled"] is True


def test_a_split_job_is_not_a_complete_run(tmp_path):
    from avk.api import combine_job, split_job, work_job

    file = generate(tmp_path / "book", "TERM", 1100, 209)
    file.write_text(json.dumps(json.loads(file.read_text()) | {"Projection_Term": 1}))
    store = tmp_path / "jobs"
    job = split_job(file, store=store, blocks_per_shard=1)
    work_job(job.job_id, store=store)
    assert combine_job(job.job_id, store=store).state == "succeeded"
    assert len(list(store.rglob("run_record.json"))) >= 3  # planning, a worker, combining
    assert read_history([store]) == []


def test_options_compare_what_is_asked_for_not_its_values():
    from avk.runs.estimates import _options

    opening = {"Opening": {"File": "2026-01/close.csv", "Rate": 0.03}, "Method": "GMM"}
    later = {"Opening": {"File": "2026-02/close.csv", "Rate": 0.04}, "Method": "GMM"}
    assert _options(opening) == _options(later)
    for other in ({"Method": "GMM"}, {**opening, "Method": "VFA"}, {**opening, "Detail": True}):
        assert _options(other) != _options(opening)


@pytest.mark.parametrize("override", [{"diagnostics_path": "dumps"}, {"engine_version": "0.0.0"}])
def test_incompatible_history_is_excluded(tmp_path, override):
    from importlib.metadata import version

    file = generate(tmp_path / "book", "TERM", 4, 209)
    target = estimates.workload(estimates.check(file))
    identities = {info.code: info.identity for info in estimates.run_kernels(file)}
    history = tmp_path / "history"
    history.mkdir()
    saved = record(target, 1.0, kernels=identities) | {
        "engine_version": version("actuary-valuation-kit"),
        "diagnostics_path": None,
        "status": "completed",
    }
    (history / "run_record.json").write_text(json.dumps(saved | override))
    assert estimate_run(file, history=[history]).runs == 0


def test_range_accounts_for_large_underprediction():
    history = [record(replace(BASE, policies=n), t) for n, t in [(1000, 1), (2000, 2), (3000, 30)]]
    _, _, high, *_ = predict(replace(BASE, policies=3000), KERNELS, history)
    assert high >= 30
