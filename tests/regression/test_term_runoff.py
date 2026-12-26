"""A TERM projection shorter than the runoff is labelled, and refused when governed.

Reserves and present values accumulate backwards from the last projected step with zero
continuation. A 20-year policy issued in December 2025 (age 45, male non-smoker, channel 0,
sum assured 100,000, annual premium 50) held 76.67 at step 1 on a 1-year projection and
1,763.11 on a 21-year one. Term pays deaths in the month of death and holds no claim stock,
so its runoff ends at the maturity month: step Policy_Term x 12 - Duration_in_Months. Here
that is step 239, so 20 years suffice.

A shorter research projection still runs, with a warning in check, preflight and the run
notes naming the count, the first row and the required Projection_Term. A governed job
refuses it. The tail method itself is unchanged.
"""

import json
from datetime import date

import polars as pl
import pytest

from avk.api import InputError, check, preflight, run
from avk.demo.generate import generate
from avk.runs.check import complete_runoff

NOTE = "TERM: truncated projection: Projection_Term {years} years ends before the maturity"


def _policy(tmp_path, years, start="2025-12-01", term=20):
    path = generate(tmp_path, "TERM", 1, 209)
    book = tmp_path / "policies.csv"
    pl.read_csv(book, infer_schema_length=0).with_columns(
        pl.lit(start).alias("Policy Start Date"),
        pl.lit("45").alias("Age at Policy Start"),
        pl.lit("M").alias("Gender"),
        pl.lit("NS").alias("Smoking Status"),
        pl.lit("0").alias("Distribution Channel"),
        pl.lit("100000").alias("Sum Assured"),
        pl.lit("50").alias("Premium Amount"),
        pl.lit("1").alias("Premium Frequency"),
        pl.lit(str(term)).alias("Policy Term (Years)"),
        pl.lit(str(term)).alias("Premium Payment Term"),
    ).write_csv(book)
    cfg = json.loads(path.read_text())
    cfg["Projection_Term"] = years
    path.write_text(json.dumps(cfg))
    return path


def _truncation(notes):
    return [note for note in notes if "truncated projection" in note]


def test_short_projection_is_labelled_everywhere(tmp_path):
    path = _policy(tmp_path, 1)
    [note] = _truncation(check(path).notes)
    assert note.startswith(NOTE.format(years=1))
    assert "1 of 1 policies (first at data row 1)" in note
    assert "after projection step 11 are excluded" in note
    assert "not a complete reserve" in note
    assert "at least 20 years" in note
    assert any(c.message == note for c in preflight(path) if c.name == "note")
    assert note in run(path).notes


@pytest.mark.parametrize(
    ("years", "start", "term", "truncated"),
    [
        (20, "2025-12-01", 20, False),
        (19, "2025-12-01", 20, True),
        # Starts 1 Apr 2026: policy month 1 at step 4, maturity at step 123.
        (11, "2026-04-01", 10, False),
        (10, "2026-04-01", 10, True),
        # In force since Feb 2016 with a 10-year term: maturity at step 1.
        (1, "2016-02-01", 10, False),
    ],
)
def test_required_projection_term(tmp_path, years, start, term, truncated):
    notes = _truncation(check(_policy(tmp_path, years, start, term)).notes)
    assert bool(notes) is truncated, notes


def test_full_runoff_reserve_matches_the_long_projection(tmp_path):
    """The step-1 reserve of the required horizon equals that of a longer one."""
    held = {}
    for years in (20, 21):
        folder = tmp_path / str(years)
        run(_policy(folder, years))
        table = pl.read_csv(folder / "output/valuation/TERM_Base_aggregate_output.csv")
        held[years] = table["CASHFLOWS_NET_RESERVE_PP_RESERVING"][1]
    assert held[20] == pytest.approx(held[21], rel=1e-12)
    # 1,763.1054 by the independent calculator in tests/validation/term.py (`reserves`, net reserve
    # of month 1). It cedes 0.75 of the cover above the retention and the reserve: 28,629.28 of
    # 100,000 in month 1. With a share of 1 the same calculator gives 1,742.63.
    assert held[20] == pytest.approx(1763.1054, abs=0.01)


def test_governed_check_refuses_truncation(tmp_path):
    path = _policy(tmp_path, 1)
    with complete_runoff(), pytest.raises(InputError) as caught:
        check(path)
    message = str(caught.value)
    assert message.startswith(NOTE.format(years=1))
    assert "A governed run requires the full runoff" in message
    check(_policy(tmp_path / "full", 20))
    with complete_runoff():
        check(_policy(tmp_path / "governed", 20))


def test_governed_job_fails_and_research_job_runs(tmp_path):
    from avk.api import approve_assumption_set, job_manifest, submit_governed_job

    path = _policy(tmp_path / "book", 1)
    register, store = tmp_path / "approvals", tmp_path / "store"
    approve_assumption_set(
        path,
        name="term-basis",
        by="A. Approver",
        products=["TERM"],
        bases=["be"],
        effective_from=date(2025, 1, 1),
        register=register,
    )
    governed = submit_governed_job(path, basis="be", register=register, store=store)
    assert governed.status.state == "failed"
    assert "A governed run requires the full runoff" in (governed.status.error or "")
    research = submit_governed_job(
        path, basis="be", mode="research", register=register, store=store
    )
    assert research.status.state == "succeeded"
    assert job_manifest(research.status.job_id, store=store)["governance"]["mode"] == "research"
