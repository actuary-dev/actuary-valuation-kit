"""The IFRS 17 section of a pack, against two groups worked out by hand.

Group A (2024, other) was there at the start. Group B (2025, onerous) is new business.

    A  margin          100 +0 +2 -12 +10 = 100, release 20/(20+80) = 0.20, closing  80
    A  held margin     -50 +0 -1  +1  +0 = -50, release 0.20,              closing -40
    B  loss              0 +40 +1 +9 +0  =  50, release 30/(30+120) = 0.20, closing 40
    B  recovery          0 +10 +0.25 +2.25 = 12.5, release 0.20,           closing 10
    B  held margin       0 +6 +0.5 +1.5  =   8, release 10/(10+30) = 0.25, closing  6

B expects to recover 25 of every 100 of claims, so its recovery may be at most 40 x 0.25 = 10.
"""

import csv
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from avk.demo.generate import generate
from avk.review import pack as pack_module
from avk.review import report, verify_pack, verify_review_pack, write_review_pack
from avk.review.figures import results
from avk.review.finished import FinishedRun, classified
from avk.review.ifrs17 import Section, ifrs17_section
from avk.runs.registry import run

A = {"portfolio": "LIFE", "cohort": "2024", "profitability": "other"}
B = {"portfolio": "LIFE", "cohort": "2025", "profitability": "onerous"}
STEPS = ("opening", "new_business", "interest", "experience", "assumptions", "release", "closing")
CASES = ("Base", "Opening", "Prior assumptions")
NOTHING = (0.0,) * 7
SAVED = Path(__file__).parents[1] / "saved" / "demo" / "10000"

type Rows = list[dict[str, Any]]


def rolled(group: dict[str, str], release: tuple[float, ...], **balances: Any) -> dict[str, Any]:
    names = ("csm", "loss_component", "ri_csm", "loss_recovery_component")
    current = ("bel_current", "ra_current", "ri_bel_current", "ri_ra_current")
    row: dict[str, Any] = {"Product": "TERM", **group, **dict.fromkeys(current, 0.0)}
    for name in names:
        row |= {
            f"{name}_{step}": value
            for step, value in zip(STEPS, balances.get(name, NOTHING), strict=True)
        }
    facts = (
        "provided_coverage_units",
        "future_coverage_units",
        "release_fraction",
        "released_outflows",
        "future_outflows",
        "loss_release_fraction",
    )
    return row | dict(zip(facts, release, strict=True))


def group_row(group: dict[str, str], policies: int, **amounts: float) -> dict[str, Any]:
    names = (
        *(f"{held}{part}_{rate}" for held in ("", "ri_") for part in ("bel", "ra")
          for rate in ("current", "locked")),
        "recognition_bel", "recognition_ra", "recognition_fcf", "csm_at_recognition",
        "loss_component", "csm_interest", "ri_csm_at_recognition", "loss_recovery_component",
        "ri_csm_interest", "pv_claims", "pv_recoveries",
    )  # fmt: skip
    return {**group, **dict.fromkeys(names, 0.0), "policies": policies, **amounts}


@pytest.fixture
def tables() -> dict[str, Rows]:
    a_now = {"bel_current": 900.0, "bel_locked": 880.0, "ra_current": 45.0, "ra_locked": 44.0}
    a_held = {"ri_bel_current": -90.0, "ri_bel_locked": -88.0}
    b_now = {"bel_current": 300.0, "bel_locked": 310.0, "ra_current": 15.0, "ra_locked": 15.5}
    share = {"pv_claims": 100.0, "pv_recoveries": 25.0}
    movement = [
        rolled(
            A,
            (20.0, 80.0, 0.2, 0.0, 700.0, 0.0),
            csm=(100.0, 0.0, 2.0, -12.0, 10.0, -20.0, 80.0),
            ri_csm=(-50.0, 0.0, -1.0, 1.0, 0.0, 10.0, -40.0),
        ),
        rolled(
            B,
            (10.0, 30.0, 0.25, 30.0, 120.0, 0.2),
            loss_component=(0.0, 40.0, 1.0, 9.0, 0.0, -10.0, 40.0),
            ri_csm=(0.0, 6.0, 0.5, 1.5, 0.0, -2.0, 6.0),
            loss_recovery_component=(0.0, 10.0, 0.25, 2.25, 0.0, -2.5, 10.0),
        ),
    ]
    for row, now in zip(movement, ({**a_now, **a_held}, b_now), strict=True):
        row |= {name: value for name, value in now.items() if name.endswith("_current")}
    recognised = {
        "recognition_bel": 36.0,
        "recognition_ra": 4.0,
        "recognition_fcf": 40.0,
        "loss_component": 40.0,
        "ri_csm_at_recognition": 6.0,
        "loss_recovery_component": 10.0,
    }
    return {
        "IFRS17_rollforward": movement,
        "TERM_IFRS17_group_output": [
            group_row(A, 9, **a_now, **a_held, **share),
            group_row(B, 4, **b_now, **share),
        ],
        "Opening/TERM_IFRS17_group_output": [group_row(A, 10, **a_now, **share)],
        "Prior assumptions/TERM_IFRS17_group_output": [
            group_row(A, 9, **a_now, **share),
            group_row(B, 4, **b_now, **share, **recognised),
        ],
    }


@pytest.fixture
def section(tmp_path: Path) -> Callable[[dict[str, Rows]], Section]:
    def build(tables: dict[str, Rows]) -> Section:
        folder = tmp_path / "tables"
        for name, rows in tables.items():
            path = folder / f"{name}.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            pl.DataFrame(rows).write_csv(path)
        found = ifrs17_section(classified(folder, ("TERM",), CASES))
        assert found is not None
        return found

    return build


def line(section: Section, measure: str, cohort: str = "all") -> Any:
    (found,) = [x for x in section.lines if x.measure == measure and x.cohort == cohort]
    return found


def rules(section: Section) -> dict[str, str]:
    return {finding.rule: finding.severity for finding in section.findings if finding.severity}


def test_the_worked_example_ties_everywhere(tables, section):
    found = section(tables)
    assert not found.findings
    assert {x.result for x in found.lines} == {"ties", "", "continuing", "new"}
    assert line(found, "group", "2024").result == "continuing"
    assert line(found, "group", "2025").result == "new"
    closing = line(found, "csm closing", "2024")
    assert (closing.value, closing.against, closing.difference) == (80.0, 80.0, 0.0)
    assert closing.source == "IFRS17_rollforward:CSM_CLOSING"
    assert "CSM_OPENING" in closing.against_source
    assert closing.tolerance == pytest.approx(1e-6 * 80 + 1e-5)
    total = line(found, "ri_csm closing")
    assert (total.value, total.against) == (-34.0, -34.0)


def test_rates_and_release_are_shown_with_their_columns(tables, section):
    found = section(tables)
    best = line(found, "bel current less locked", "2024")
    assert (best.value, best.against, best.difference) == (900.0, 880.0, 20.0)
    assert best.source == "TERM_IFRS17_group_output:BEL_CURRENT"
    assert best.against_source == "TERM_IFRS17_group_output:BEL_LOCKED"
    assert line(found, "ri_bel current less locked").difference == -2.0
    fraction = line(found, "release_fraction", "2025")
    assert (fraction.value, fraction.against) == (0.25, 0.25)
    released = line(found, "loss_recovery_component release", "2025")
    recomputed = line(found, "loss_recovery_component release recalculated", "2025")
    assert (released.value, recomputed.against) == (-2.5, -2.5)
    limit = line(found, "loss recovery against its share of the loss", "2025")
    assert (limit.value, limit.against) == (10.0, 10.0)


def test_a_broken_closing_shows_the_exact_residual(tables, section):
    tables["IFRS17_rollforward"][0]["csm_closing"] = 83.5
    found = section(tables)
    assert line(found, "csm closing", "2024").difference == 3.5
    assert line(found, "csm closing").difference == 3.5
    (finding,) = found.findings
    assert (finding.rule, finding.severity) == ("IFRS 17 roll-forward", "blocker")
    assert "LIFE 2024 other" in finding.message
    assert "3.5" in finding.message


def test_breaks_that_offset_each_other_are_both_found(tables, section):
    tables["IFRS17_rollforward"][0]["ri_csm_closing"] = -39.0
    tables["IFRS17_rollforward"][1]["ri_csm_closing"] = 5.0
    found = section(tables)
    assert line(found, "ri_csm closing").result == "ties"
    (finding,) = found.findings
    assert "2 group(s)" in finding.message


def test_a_group_that_is_gone_needs_an_explanation(tables, section):
    gone = group_row(A | {"cohort": "2019"}, 1)
    tables["Opening/TERM_IFRS17_group_output"].append(gone)
    tables["IFRS17_rollforward"].append(
        rolled(
            A | {"cohort": "2019"},
            (5.0, 0.0, 1.0, 0.0, 0.0, 0.0),
            csm=(7.0, 0.0, 0.0, 0.0, 0.0, -7.0, 0.0),
        )
    )
    found = section(tables)
    assert line(found, "group", "2019").result == "gone"
    assert rules(found) == {"IFRS 17 group gone": "review"}
    tables["IFRS17_rollforward"][-1] |= {"csm_release": 0.0, "csm_closing": 7.0}
    assert rules(section(tables))["IFRS 17 group gone"] == "blocker"


def test_a_new_group_cannot_have_an_opening_balance(tables, section):
    tables["IFRS17_rollforward"][1] |= {
        "loss_component_opening": 5.0,
        "loss_component_new_business": 35.0,
    }
    tables["Prior assumptions/TERM_IFRS17_group_output"][1] |= {
        "loss_component": 35.0,
        "recognition_bel": 31.0,
        "recognition_fcf": 35.0,
    }
    found = section(tables)
    assert rules(found) == {"IFRS 17 new group": "blocker"}


def test_a_repeated_group_is_a_finding(tables, section):
    tables["TERM_IFRS17_group_output"].append(tables["TERM_IFRS17_group_output"][0])
    assert rules(section(tables)) == {"IFRS 17 repeated group": "blocker"}


@pytest.mark.parametrize("table", ["TERM_IFRS17_group_output", "IFRS17_rollforward"])
def test_a_group_missing_from_one_table_is_a_finding(tables, section, table):
    del tables[table][1]
    assert rules(section(tables))["IFRS 17 group missing"] == "blocker"


def test_a_margin_and_a_loss_in_one_group_is_a_finding(tables, section):
    tables["IFRS17_rollforward"][0] |= {
        "loss_component_experience": 3.0,
        "loss_component_closing": 3.0,
    }
    found = section(tables)
    assert rules(found) == {"IFRS 17 margin and loss together": "blocker"}


def test_a_recovery_above_its_share_of_the_loss_is_a_finding(tables, section):
    tables["TERM_IFRS17_group_output"][1]["pv_recoveries"] = 20.0
    found = section(tables)
    limit = line(found, "loss recovery against its share of the loss", "2025")
    assert (limit.value, limit.against, limit.difference) == (10.0, 8.0, 2.0)
    assert rules(found) == {"IFRS 17 loss recovery": "blocker"}


def test_a_recovery_below_zero_is_a_finding(tables, section):
    row = tables["IFRS17_rollforward"][1]
    row["loss_recovery_component_closing"] = -10.0
    row["loss_recovery_component_experience"] = -22.75
    row["loss_recovery_component_release"] = 2.5
    found = section(tables)
    assert line(found, "loss recovery against its share of the loss", "2025").result != "ties"
    assert rules(found) == {"IFRS 17 loss recovery": "blocker"}


def test_small_breaks_that_only_show_in_the_total_are_a_finding(tables, section):
    for row in tables["IFRS17_rollforward"]:
        row["loss_recovery_component_closing"] += 0.9e-5
    assert "IFRS 17 roll-forward" not in rules(section(tables))
    more = [row | {"cohort": f"20{n}"} for n in range(26, 34) for row in [
        rolled(A, NOTHING[:6], ri_csm=(*NOTHING[:6], 0.9e-5))
    ]]  # fmt: skip
    tables["IFRS17_rollforward"] += more
    found = section(tables)
    assert line(found, "ri_csm closing").result == "does not tie"
    assert "IFRS 17 roll-forward" in rules(found)


def test_a_release_that_does_not_follow_coverage_is_a_finding(tables, section):
    tables["IFRS17_rollforward"][0]["future_coverage_units"] = 60.0
    found = section(tables)
    assert line(found, "release_fraction", "2024").against == 0.25
    assert rules(found) == {"IFRS 17 release": "blocker"}


def test_new_business_must_agree_with_the_group_table(tables, section):
    tables["Prior assumptions/TERM_IFRS17_group_output"][1]["ri_csm_at_recognition"] = 5.0
    found = section(tables)
    check = line(found, "ri_csm new_business against the group table", "2025")
    assert (check.value, check.against, check.difference) == (6.0, 5.0, 1.0)
    assert check.against_source == (
        "Prior assumptions/TERM_IFRS17_group_output:ri_csm_at_recognition"
    )
    assert rules(found) == {"IFRS 17 group table": "blocker"}


def test_a_column_that_is_not_published_is_said_and_not_derived(tables, section):
    for row in tables["TERM_IFRS17_group_output"]:
        del row["ra_locked"]
    found = section(tables)
    missing = line(found, "ra current less locked", "2024")
    assert (missing.value, missing.against, missing.difference) == (45.0, None, None)
    assert missing.result == "not published"
    (finding,) = found.findings
    assert finding.severity == "review"
    assert "ra_locked" in finding.message


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), None])
def test_a_value_that_is_not_a_number_is_never_a_zero(tables, section, bad):
    tables["IFRS17_rollforward"][0]["csm_interest"] = bad
    found = section(tables)
    closing = line(found, "csm closing", "2024")
    assert (closing.against, closing.result) == (None, "not available")
    assert line(found, "csm interest").value is None
    assert line(found, "csm closing").result == "not available"
    assert rules(found)["IFRS 17 value missing"] == "blocker"


def test_the_opening_agrees_with_the_closing_of_the_earlier_run_when_it_is_there(tables, section):
    earlier = rolled(A, (0.0,) * 6, csm=(0.0,) * 6 + (99.0,), ri_csm=(0.0,) * 6 + (-50.0,))
    found = section(tables | {"Opening/IFRS17_rollforward": [earlier]})
    check = line(found, "csm opening against the earlier closing", "2024")
    assert (check.value, check.against, check.difference) == (100.0, 99.0, 1.0)
    assert rules(found) == {"IFRS 17 opening balance": "blocker"}


def test_a_measurement_without_a_roll_forward(tables, section):
    rows = tables["Prior assumptions/TERM_IFRS17_group_output"]
    found = section({"TERM_IFRS17_group_output": rows})
    assert not found.findings
    assert not [x for x in found.lines if x.part == "roll-forward"]
    check = line(found, "margin less loss at recognition", "2025")
    assert (check.value, check.against) == (-40.0, -40.0)
    rows[1]["csm_at_recognition"] = 1.0
    assert set(rules(section({"TERM_IFRS17_group_output": rows}))) == {
        "IFRS 17 margin and loss together",
        "IFRS 17 recognition",
    }


@pytest.mark.parametrize("folder", sorted(SAVED.glob("*/*/*IFRS17_group_output.parquet")), ids=str)
def test_the_saved_results_tie(folder):
    product, kind = folder.parts[-3:-1]
    found = ifrs17_section(classified(folder.parent, (product,), CASES))
    assert found is not None
    assert not found.findings
    parts = {x.part for x in found.lines}
    assert ("roll-forward" in parts) == (kind == "rollforward")


def test_the_report_lists_the_groups_only_when_they_are_few():
    folder = SAVED / "UNIT_LINKED" / "rollforward"
    found = ifrs17_section(classified(folder, ("UNIT_LINKED",), CASES))
    assert found is not None
    text = report._ifrs17(found, False)
    assert "240 groups: 240 continuing, 0 new, 0 gone. They are too many to list here" in text
    assert "Contractual service margin, all groups" in text
    assert len(text) < 20_000


@pytest.fixture(scope="module")
def finished(tmp_path_factory) -> Path:
    book = generate(tmp_path_factory.mktemp("ifrs17") / "book", "CREDIT_LIFE", 30, 3).parent
    run(book / "rollforward.json")
    return book / "output" / "rollforward"


def sealed_again(pack: Path) -> None:
    """What someone who changes a pack and its manifest would do."""
    (pack / verify_pack.MANIFEST).unlink()
    pack_module._seal(pack)


@pytest.mark.parametrize("archive", [False, True])
def test_a_pack_holds_the_section_and_verifies_it(finished, tmp_path, archive):
    pack = write_review_pack(finished, tmp_path / "pack", archive=archive)
    with (pack.folder / "ifrs17.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert {row["product"] for row in rows} == {"CREDIT_LIFE"}
    assert {row["part"] for row in rows} >= {"groups", "roll-forward", "rates", "release"}
    page = (pack.folder / "report.html").read_text(encoding="utf-8")
    assert "<h2>IFRS 17 measurement and roll-forward</h2>" in page
    assert "arithmetic, not compliance" in page
    assert verify_review_pack(pack.archive or pack.folder).ok


def test_a_changed_section_fails_even_when_the_pack_is_sealed_again(finished, tmp_path):
    pack = write_review_pack(finished, tmp_path / "pack").folder
    path = pack / "ifrs17.csv"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("continuing", "gone", 1), encoding="utf-8", newline="\n")
    assert not verify_review_pack(pack).ok
    sealed_again(pack)
    assert verify_review_pack(pack).problems == (
        "ifrs17.csv does not follow from the tables in this pack.",
    )
    path.write_text(text, encoding="utf-8", newline="\n")
    sealed_again(pack)
    assert verify_review_pack(pack).ok


def test_a_removed_finding_fails_too(finished, tmp_path):
    changed = Path(shutil.copytree(finished, tmp_path / "changed"))
    table = changed / "IFRS17_rollforward.csv"
    frame = pl.read_csv(table)
    frame.with_columns(pl.col("CSM_CLOSING") + 25.0).write_csv(table)
    pack = write_review_pack(changed, tmp_path / "pack").folder
    path = pack / "findings.json"
    findings = json.loads(path.read_text(encoding="utf-8"))
    kept = [item for item in findings if item["rule"] != "IFRS 17 roll-forward"]
    assert len(kept) == len(findings) - 1
    path.write_text(json.dumps(kept), encoding="utf-8")
    sealed_again(pack)
    assert verify_review_pack(pack).problems == (
        "findings.json leaves out a finding of the IFRS 17 section: IFRS 17 roll-forward.",
    )


def test_opening_and_closing_figures_have_their_own_names(finished):
    figures = results(FinishedRun(finished))
    assert len({figure.key for figure in figures}) == len(figures)
    assert {figure.case for figure in figures} == {"Base", "Opening", "Prior assumptions"}


def test_the_policies_at_the_start_are_not_held_against_those_at_the_end(finished, tmp_path):
    record = json.loads((finished / "run_record.json").read_text(encoding="utf-8"))
    counted = record["scope"]["case_inputs"]["Opening"]["policies"]["CREDIT_LIFE"]
    pack = write_review_pack(finished, tmp_path / "pack")
    (count,) = [c for c in pack.controls if c.name == "Credit life, Opening: policies written"]
    assert (count.expected, count.status) == (counted, "ties")
    older = tmp_path / "older"
    shutil.copytree(finished, older)
    del record["scope"]
    (older / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    pack = write_review_pack(older, tmp_path / "older pack")
    (count,) = [c for c in pack.controls if c.name == "Credit life, Opening: policies written"]
    assert (count.expected, count.status) == (None, "not available")
    assert not [finding for finding in pack.findings if finding.severity == "blocker"]


def test_a_pack_without_ifrs_17_has_no_trace_of_it(runs, tmp_path):
    pack = write_review_pack(runs[0], tmp_path / "pack")
    assert not (pack.folder / "ifrs17.csv").exists()
    assert "<h2>IFRS 17" not in (pack.folder / "report.html").read_text(encoding="utf-8")
    overview = json.loads((pack.folder / "review-pack.json").read_text(encoding="utf-8"))
    assert "ifrs17" not in overview
    assert "ifrs17.csv" not in overview["files"]
    assert not [finding for finding in pack.findings if finding.rule.startswith("IFRS 17")]


@pytest.mark.parametrize("closing", [0.0, 3.0])
def test_a_group_that_begins_and_ends_within_the_period(tables, section, closing):
    """It is recognised and released, so neither balance holds it: no table is missing."""
    group = {"portfolio": "LIFE", "cohort": "2025", "profitability": "other"}
    tables["IFRS17_rollforward"].append(
        rolled(group, (1.0, 0.0, 1.0, 0.0, 0.0, 0.0), csm=(0.0, 7.0, 0.0, 0.0, 0.0, -7.0, closing))
    )
    tables["Prior assumptions/TERM_IFRS17_group_output"].append(
        group_row(group, 1, csm_at_recognition=7.0)
    )
    found = section(tables)
    (state,) = [
        x.result
        for x in found.lines
        if x.measure == "group" and (x.cohort, x.profitability) == ("2025", "other")
    ]
    assert state == ("new" if closing else "began and ended")
    assert ("IFRS 17 group missing" in rules(found)) == bool(closing)


def test_a_group_with_business_left_has_not_ended(tables, section):
    """Balances of zero are not enough: the group still has an estimate and service to give."""
    group = {"portfolio": "LIFE", "cohort": "2025", "profitability": "other"}
    row = rolled(group, (1.0, 10.0, 0.0, 0.0, 100.0, 0.0)) | {"bel_current": 900.0}
    tables["IFRS17_rollforward"].append(row)
    tables["Prior assumptions/TERM_IFRS17_group_output"].append(group_row(group, 1))
    assert rules(section(tables))["IFRS 17 group missing"] == "blocker"
