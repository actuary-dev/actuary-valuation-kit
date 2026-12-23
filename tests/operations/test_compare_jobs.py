"""Comparison and trace of real jobs, checked against the published CSV files read with the
standard library, and the checks made before reading: incomplete, stale and changed jobs."""

import math
import os

import pytest

from avk.api import (
    ComparisonError,
    compare_jobs,
    job_result,
    submit_job,
    trace_amount,
)
from avk.cli import main
from avk.runs.jobs.records import JobFile
from avk.runs.jobs.store import Job, now, store_folder, write_atomic

from .conftest import cases_book, csv_rows, scale_values

CASE = "mortality increase"
RESERVE = "CASHFLOWS_BE_RESERVES_BE"
DEATHS = "CASHFLOWS_BE_DEATH_BENEFITS_BE"


@pytest.fixture
def cases_job(book, tmp_path):
    store = tmp_path / "store"
    status = submit_job(cases_book(book), store=store)
    assert status.state == "succeeded", status.error
    return status.job_id, store


def step_row(path, step=1):
    return next(row for row in csv_rows(path) if row["Projection_Step"] == str(step))


def test_case_comparison_matches_the_published_files(cases_job):
    job_id, store = cases_job
    comparison = compare_jobs(job_id, store=store)
    assert (comparison.base.scenario, comparison.shock.scenario) == ("Base", CASE)
    assert comparison.step == 1 and not comparison.stale and comparison.warnings == ()
    assert comparison.base.kernel_identities == comparison.shock.kernel_identities
    assert comparison.base.inputs_digest == comparison.shock.inputs_digest

    result = job_result(job_id, store=store)
    base = step_row(result.csv("TERM_Base_aggregate_output"))
    shock = step_row(result.csv(f"TERM_{CASE}_aggregate_output"))
    for measure in (RESERVE, DEATHS, "MCEV_BEL_BE", "DECREMENTS_DEATHS_BE"):
        row = comparison.row("TERM", measure)
        b, s = float(base[measure]), float(shock[measure])
        assert row["Base"] == pytest.approx(b, rel=1e-12)
        assert row["Shock"] == pytest.approx(s, rel=1e-12)
        assert row["Change"] == pytest.approx(s - b, rel=1e-9, abs=1e-9)
        assert row["Relative_Change"] == pytest.approx((s - b) / abs(b), rel=1e-9)
    # More deaths raise the held reserve and the death benefits.
    assert comparison.row("TERM", RESERVE)["Change"] > 0
    assert comparison.row("TERM", DEATHS)["Change"] > 0

    # Under the signed-base metric the comparison agrees with the job's case impact table.
    signed = compare_jobs(job_id, store=store, change_metric="change_over_signed_base")
    assert signed.change_metric == "change_over_signed_base"
    impact = next(r for r in csv_rows(result.csv("cases_impact")) if r["Case"] == CASE)
    for measure in (RESERVE, "MCEV_BEL_BE"):
        percentage = signed.row("TERM", measure)["Relative_Change"] * 100
        assert percentage == pytest.approx(float(impact[f"{measure}_CHANGE_PCT"]), rel=1e-12)

    # A book ratio: the change splits into the numerator's and the denominator's effects.
    bel_pp = comparison.row("TERM", "MCEV_BEL_PP_BE")
    assert bel_pp["Base_Numerator"] == pytest.approx(float(base["MCEV_BEL_BE"]), rel=1e-12)
    lives = bel_pp["Base_Denominator"]
    assert lives == pytest.approx(-float(base["MCEV_BEL_BE"]) / float(base["MCEV_BEL_PP_BE"]))
    effects = bel_pp["Numerator_Effect"] + bel_pp["Denominator_Effect"]
    assert effects == pytest.approx(bel_pp["Change"], rel=1e-9)
    assert "ratio: not additive" in bel_pp["Status"]
    gross = comparison.row("TERM", "CASHFLOWS_GROSS_RESERVE_PP_RESERVING")
    assert "numerator and denominator not in the outputs" in gross["Status"]


def test_trace_reproduces_an_amount_from_its_policies(cases_job):
    job_id, store = cases_job
    trace = trace_amount(job_id, store=store, product="TERM", measure=DEATHS, top=3)
    assert trace.expression == "policy.Sum_Assured * deaths@be * (t > 0)"
    assert trace.dictionary["Owner"] == "TermCashflows" and trace.dictionary["Kind"] == "flow"
    assert "mortality" in trace.tables and "deaths@be" in trace.dependencies
    result = job_result(job_id, store=store)
    assert trace.tables["mortality"] == result.manifest.inputs["mortality"].sha256

    # Independently: the policy-month CSV rows of step 1, summed with math.fsum.
    rows = [r for r in csv_rows(result.csv("TERM_Base_output")) if r["Projection_Step"] == "1"]
    total = math.fsum(float(r[DEATHS]) for r in rows)
    assert trace.value == pytest.approx(total, rel=1e-12)
    assert trace.reproduced == pytest.approx(trace.value, rel=1e-12)
    assert trace.policy_count == len(rows) == 8
    assert trace.policies is not None and trace.policies.height == 3
    assert trace.policies.columns == [
        "Policy_Number",
        "Policy_Month",
        DEATHS,
        "DECREMENTS_DEATHS_BE",
    ]
    largest = max(rows, key=lambda r: abs(float(r[DEATHS])))
    assert trace.policies.row(0, named=True)["Policy_Number"] == largest["Policy_Number"]

    one = trace_amount(
        job_id, store=store, product="TERM", measure=DEATHS, policy=largest["Policy_Number"]
    )
    assert one.policies is not None and one.policies.height == 1
    hidden = trace_amount(
        job_id, store=store, product="TERM", measure=DEATHS, visibility="aggregate"
    )
    assert hidden.policies is None and hidden.policy_count == 8
    assert "aggregate visibility: policy rows are not shown" in hidden.notes

    ratio = trace_amount(job_id, store=store, product="TERM", measure="MCEV_BEL_PP_BE")
    assert ratio.reproduced is None
    assert any("policy values do not sum" in note for note in ratio.notes)


def test_two_jobs_and_a_changed_assumption(book, tmp_path):
    store = tmp_path / "store"
    first = submit_job(book, store=store)
    scale_values(book.parent / "basis" / "mortality.csv", 1.1)
    second = submit_job(book, store=store)
    comparison = compare_jobs(first.job_id, second.job_id, store=store)
    assert comparison.base.inputs_digest != comparison.shock.inputs_digest
    assert comparison.row("TERM", DEATHS)["Change"] != 0.0
    # The first job read the mortality table before the change: comparing it is stale.
    assert comparison.stale
    assert any("input mortality has changed" in w for w in comparison.warnings)


def test_incomplete_failed_and_changed_jobs_are_refused(book, tmp_path):
    store = tmp_path / "store"
    # An interrupted job: an attempt claimed by a process that no longer exists.
    folder = store_folder(store)
    job = Job(folder, "j20261209-000000-abcdef")
    write_atomic(
        job.file_path,
        JobFile(
            job_id=job.id,
            submitted_at=now(),
            engine_version="0",
            run_file=str(book),
            run_file_sha256="0" * 64,
            stale_after=300.0,
        ),
    )
    job.claim_next(pid=2**31 - 7)
    with pytest.raises(ComparisonError, match="is interrupted.*resume it"):
        compare_jobs(job.id, store=store, shock_scenario="Base")

    broken = book.with_name("broken.json")
    broken.write_text(book.read_text().replace('"Projection_Term": 31', '"Projection_Term": -1'))
    failed = submit_job(broken, store=store)
    assert failed.state == "failed"
    with pytest.raises(ComparisonError, match="is failed"):
        compare_jobs(failed.job_id, store=store)

    good = submit_job(cases_book(book), store=store)
    with pytest.raises(ComparisonError, match="no scenario 'missing'"):
        compare_jobs(good.job_id, store=store, shock_scenario="missing")
    with pytest.raises(ComparisonError, match="beyond the horizon"):
        compare_jobs(good.job_id, store=store, step=10_000)
    result = job_result(good.job_id, store=store)
    published = result.folder / result.entry("TERM_Base_aggregate_output").parquet.file
    os.chmod(published, 0o644)
    published.write_bytes(published.read_bytes() + b"x")
    with pytest.raises(ComparisonError, match="has changed since publication"):
        compare_jobs(good.job_id, store=store)


def test_compare_and_trace_commands(cases_job, tmp_path, capsys):
    job_id, store = cases_job
    rows = tmp_path / "rows.csv"
    code = main(
        ["compare", job_id, "--store", str(store), "--measure", RESERVE, "--csv", str(rows)]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert f"shock: job {job_id} scenario {CASE}" in out
    assert f"TERM Reserves (best estimate), {RESERVE} (closing stock):" in out and "[ok]" in out
    assert len(csv_rows(rows)) == 1
    assert "relative change: (value - base) / |base| (change_over_absolute_base)" in out
    signed = ["compare", job_id, "--store", str(store), "--measure", RESERVE]
    assert main([*signed, "--change-metric", "change_over_signed_base"]) == 0
    assert "(value - base) / base (change_over_signed_base)" in capsys.readouterr().out
    assert (
        main(
            [
                "trace",
                job_id,
                "--store",
                str(store),
                "--product",
                "TERM",
                "--measure",
                DEATHS,
                "--top",
                "2",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "policy.Sum_Assured * deaths@be * (t > 0)" in out
    assert "sum of 8 policy values" in out and "looks up table mortality" in out
