"""Results, differences and the policy movement, on runs written by hand."""

import math
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from avk.review.controls import run_controls
from avk.review.figures import differences, movements, results
from avk.review.findings import open_decisions, ordered, pair_findings, run_findings
from avk.review.finished import FinishedRun
from avk.review.report import number
from avk.runs.pairing import pair_checks
from avk.runtime.errors import InputError

STEP = "Projection_Step"
RATIO = "CASHFLOWS_NET_RESERVE_PP_RESERVING"
PATHS = {"TERM": {"ids": ["p1", "p2"], "weights": [0.25, 0.75], "measure": "risk neutral"}}


def test_missing_zero_and_undefined_stay_three_things(written_run: Callable[..., Path]) -> None:
    folder = written_run(
        "run",
        {
            STEP: [0, 1],
            "MCEV_BEL_BE": [1.0, 0.0],
            "MCEV_PVFP_BE": [1.0, None],
            RATIO: ["1", "NaN"],
            "not_in_the_dictionary": [1.0, 2.0],
        },
    )
    figures = {f.measure: f for f in results(FinishedRun(folder))}
    assert (figures["MCEV_BEL_BE"].value, figures["MCEV_BEL_BE"].reason) == (0.0, "")
    for name in ("MCEV_PVFP_BE", RATIO):
        assert figures[name].value is None and "no defined value" in figures[name].reason
    assert figures["MCEV_BEL_BE"].headline and figures["MCEV_BEL_BE"].step == 1
    assert figures[RATIO].combine.startswith("ratio:")
    unknown = figures["NOT_IN_THE_DICTIONARY"]
    assert (unknown.headline, unknown.definition) == (False, "No definition is recorded.")
    messages = [f.message for f in run_findings(FinishedRun(folder), list(figures.values()))]
    assert any(m.startswith("2 headline measure(s) have no value") for m in messages)


def test_paths_are_weighted_only_with_matching_probabilities(
    written_run: Callable[..., Path],
) -> None:
    table = {
        STEP: [0, 1, 0, 1],
        "Scenario": ["p1", "p1", "p2", "p2"],
        "MCEV_BEL_BE": [0.0, 100.0, 0.0, 200.0],
        RATIO: [0.0, 1.0, 0.0, 2.0],
    }
    good = {
        f.measure: f for f in results(FinishedRun(written_run("good", table, scenario_sets=PATHS)))
    }
    assert good["MCEV_BEL_BE"].value == 175.0
    assert good["MCEV_BEL_BE"].statistic == "mean of 2 weighted paths"
    assert good[RATIO].value is None and "not averaged" in good[RATIO].reason
    for name, sets in {
        "none": None,
        "other": {"TERM": PATHS["TERM"] | {"ids": ["p1", "p3"]}},
        "twice": {"TERM": PATHS["TERM"] | {"ids": ["p1", "p1"]}},
        "sum": {"TERM": PATHS["TERM"] | {"weights": [0.5, 0.6]}},
    }.items():
        figures = results(FinishedRun(written_run(name, table, scenario_sets=sets)))
        assert all(f.value is None and f.reason for f in figures), name
    # What is left of two paths is not one path.
    half = {name: column[:2] for name, column in table.items()}
    figures = results(FinishedRun(written_run("half", half, scenario_sets=PATHS)))
    assert all(f.value is None and "exactly the recorded" in f.reason for f in figures)
    alone = {"TERM": {"ids": ["p1"], "weights": [1.0], "measure": "real world"}}
    figures = results(FinishedRun(written_run("one", half, scenario_sets=alone)))
    figure = next(f for f in figures if f.measure == "MCEV_BEL_BE")
    assert (figure.value, figure.statistic) == (100.0, "one path")


def test_amounts_in_two_currencies_are_never_subtracted(written_run: Callable[..., Path]) -> None:
    book = {STEP: [1], "MCEV_BEL_BE": [120.0], "LIVES_BOY_BE": [3.0]}
    policies = {"Policy_Number": ["P1", "P2"], "MCEV_BEL_BE": [60.0, 60.0]}
    a, b, c = (
        FinishedRun(written_run(name, book, policies, currency=currency))
        for name, currency in (("a", "USD"), ("b", "EUR"), ("c", None))
    )
    found = {d.measure: d for d in differences(results(a), results(b))}
    assert (found["MCEV_BEL_BE"].status, found["MCEV_BEL_BE"].change) == (
        "different currency",
        None,
    )
    assert (found["LIVES_BOY_BE"].status, found["LIVES_BOY_BE"].change) == ("ok", 0.0)
    counts, moves = movements(a, b)
    assert (counts[0].continuing, moves) == (2, [])
    blocked = pair_findings(pair_checks(a.record, b.record), found.values(), currency=True)
    assert {f.rule: f.severity for f in blocked}["pair: currency"] == "blocker"
    # One side without a currency is subtracted, with a point to confirm it.
    found = {d.measure: d for d in differences(results(c), results(b))}
    assert (found["MCEV_BEL_BE"].status, found["MCEV_BEL_BE"].units) == ("ok", "EUR")
    assert movements(c, b)[1][0].units == "EUR"


def test_a_case_without_its_tables_is_a_blocker(written_run: Callable[..., Path]) -> None:
    book = {STEP: [1], "MCEV_BEL_BE": [120.0]}
    folder = written_run("run", book, cases=["Base", "Shock"])
    (found,) = [f for f in run_findings(FinishedRun(folder), []) if f.rule == "output missing"]
    assert found.severity == "blocker" and "Term, Shock (aggregate)" in found.message
    shutil.copyfile(
        folder / "TERM_Base_aggregate_output.csv", folder / "TERM_Shock_aggregate_output.csv"
    )
    (folder / "cases_impact.csv").write_text("Product,Case\nTERM,Base\nTERM,Shock\n")
    rules = {f.rule for f in run_findings(FinishedRun(folder), [])}
    assert "output missing" not in rules


def test_differences_name_what_cannot_be_subtracted(written_run: Callable[..., Path]) -> None:
    a = written_run(
        "a", {STEP: [1], "MCEV_BEL_BE": [-50.0], "MCEV_PVFP_BE": [0.0], "MCEV_FCC_BE": [1.0]}
    )
    b = written_run(
        "b", {STEP: [1], "MCEV_BEL_BE": [25.0], "MCEV_PVFP_BE": [5.0], "MCEV_PV_PREMIUM_BE": [2.0]}
    )
    rows = {d.measure: d for d in differences(results(FinishedRun(a)), results(FinishedRun(b)))}
    assert (rows["MCEV_BEL_BE"].change, rows["MCEV_BEL_BE"].relative) == (75.0, 1.5)
    assert (rows["MCEV_PVFP_BE"].status, rows["MCEV_PVFP_BE"].relative) == ("zero reference", None)
    assert (rows["MCEV_FCC_BE"].status, rows["MCEV_PV_PREMIUM_BE"].status) == ("gone", "new")
    (finding,) = pair_findings((), rows.values(), currency=True)
    assert "2 headline measure(s) cannot be subtracted" in finding.message


def test_movement_splits_by_policy_and_adds_up(written_run: Callable[..., Path]) -> None:
    book = {STEP: [0, 1], "MCEV_BEL_BE": [60.0, 60.0]}
    a = written_run(
        "a", book, {"Policy_Number": ["0001", "1", "stay"], "MCEV_BEL_BE": [10, 20, 30]}
    )
    b = written_run("b", book, {"Policy_Number": ["1", "stay", "new"], "MCEV_BEL_BE": [21, 33, 5]})
    (counts,), (move,) = movements(FinishedRun(a), FinishedRun(b))
    assert (counts.a, counts.left, counts.entered, counts.continuing, counts.b) == (3, 1, 1, 2, 3)
    assert (move.a, move.left, move.entered, move.continuing_change, move.b) == (60, 10, 5, 4, 59)
    assert math.isclose(move.a - move.left + move.entered + move.continuing_change, move.b)


def test_controls_tie_and_then_do_not(written_run: Callable[..., Path]) -> None:
    policies = {"Policy_Number": ["1", "2", "3"], "MCEV_BEL_BE": [10.0, 20.0, 30.0]}
    good = FinishedRun(written_run("good", {STEP: [0, 1], "MCEV_BEL_BE": [60.0, 9.0]}, policies))
    assert [c.status for c in run_controls(good)] == ["not available", "ties", "ties"]
    bad = FinishedRun(written_run("bad", {STEP: [0, 1], "MCEV_BEL_BE": [60.1, 9.0]}, policies))
    last = run_controls(bad)[-1]
    assert last.status == "does not tie" and last.difference == pytest.approx(0.1)


def test_a_projection_that_stops_too_early_is_a_finding(written_run: Callable[..., Path]) -> None:
    folder = written_run("run", {STEP: [0, 1], "DECREMENTS_LIVES_SO_END_BE": [3.0, 2.5]})
    run = FinishedRun(folder)
    (finding,) = (f for f in run_findings(run, results(run)) if f.rule == "projection horizon")
    assert "2.5000 lives are still in force" in finding.message


def test_every_decision_is_open_and_unsigned(written_run: Callable[..., Path]) -> None:
    run = FinishedRun(written_run("run", {STEP: [1], "MCEV_BEL_BE": [None]}))
    decisions = open_decisions(ordered(run_findings(run, results(run))))
    assert len(decisions) == 4
    assert {(d.state, d.by, d.at, d.note) for d in decisions} == {("open", None, None, None)}


def test_only_a_completed_run_with_results_is_read(
    written_run: Callable[..., Path], tmp_path: Path
) -> None:
    with pytest.raises(InputError, match="did not complete"):
        FinishedRun(written_run("failed", {STEP: [1]}, status="failed"))
    empty = written_run("empty", {STEP: [1]})
    (empty / "TERM_Base_aggregate_output.csv").unlink()
    with pytest.raises(InputError, match="no book-level results"):
        FinishedRun(empty)
    with pytest.raises(InputError, match="no run record"):
        FinishedRun(tmp_path)


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (1234567.891, "1,234,567.89"),
        (0.25, "0.250000"),
        (-1e-14, "0.00"),
        (0.0, "0.00"),
        (12, "12"),
        (None, ""),
        (-5.5, "-5.50"),
    ],
)
def test_figures_are_shown_in_full(value: float | None, text: str) -> None:
    assert number(value) == text
