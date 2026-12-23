"""The next month's pack read against the last one, and requests for a correction."""

import json
import shutil
from pathlib import Path

import pytest

from avk.cli import main
from avk.review import (
    answer_correction,
    compare_review_packs,
    read_corrections,
    request_correction,
    verify_review_pack,
    write_review_pack,
)
from avk.runtime.errors import InputError

type Runs = tuple[Path, Path]


@pytest.fixture(scope="module")
def packs(runs: Runs, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """December's pack of run A and January's of run B, on higher lapses."""
    folder = tmp_path_factory.mktemp("months")
    december = write_review_pack(runs[0], folder / "december", title="December", archive=True)
    january = write_review_pack(runs[1], folder / "january", title="January")
    assert december.archive is not None
    return december.archive, january.folder


def test_only_what_changed_is_an_exception(packs: tuple[Path, Path]) -> None:
    changes = compare_review_packs(*packs)
    assert (changes.prior_title, changes.title) == ("December", "January")
    changed = {item.name: item.change for item in changes.inputs}
    assert changed == dict.fromkeys(("run file", "policies_term", "lapse_rates_term"), "changed")
    assert changes.unchanged_inputs > 8
    # The currency is still not recorded: known since December, and still open.
    assert "currency" in {point.rule for point in changes.repeated_points}
    assert not changes.new_points and not changes.failing_controls
    assert changes.exceptions == len(changes.changed_points)
    results = {row.measure: row for row in changes.results}
    row = results["MCEV_BEL_BE"]
    assert row.value is not None and row.prior is not None
    assert row.change == row.value - row.prior != 0


def test_a_pack_read_against_itself_has_no_exception(packs: tuple[Path, Path]) -> None:
    changes = compare_review_packs(packs[1], packs[1])
    assert (changes.exceptions, changes.inputs, changes.resolved_points) == (0, (), ())
    assert all(row.change in (0, None) for row in changes.results)


def reseal(pack: Path, name: str, value: object) -> None:
    from avk.review.pack import _seal

    (pack / name).write_text(json.dumps(value), encoding="utf-8")
    (pack / "manifest.json").unlink()
    _seal(pack)


def test_new_changed_and_resolved_points_are_told_apart(
    packs: tuple[Path, Path], tmp_path: Path
) -> None:
    def point(rule: str, message: str) -> dict[str, str]:
        return {
            "rule": rule,
            "severity": "review",
            "message": message,
            "remedy": "",
            "where": "policy import",
        }

    prior = Path(shutil.copytree(packs[1], tmp_path / "prior"))
    new = Path(shutil.copytree(packs[1], tmp_path / "new"))
    reseal(
        prior,
        "findings.json",
        [point("rejected", "3 rows"), point("stale", "x"), point("a", "same")],
    )
    reseal(
        new, "findings.json", [point("rejected", "9 rows"), point("fresh", "y"), point("a", "same")]
    )
    controls = [{"name": "Policies read", "status": "does not tie"}]
    reseal(new, "controls.json", controls)
    changes = compare_review_packs(prior, new)
    assert [p.message for p in changes.changed_points] == ["9 rows"]
    assert [p.rule for p in changes.new_points] == ["fresh"]
    assert [p.rule for p in changes.repeated_points] == ["a"]
    assert [p.rule for p in changes.resolved_points] == ["stale"]
    assert changes.failing_controls == ("Policies read",)
    assert changes.exceptions == 3


def test_a_changed_pack_is_not_compared(packs: tuple[Path, Path], tmp_path: Path) -> None:
    changed = Path(shutil.copytree(packs[1], tmp_path / "changed"))
    (changed / "results.csv").write_text("x", encoding="utf-8")
    with pytest.raises(InputError, match="not as recorded: results.csv was changed"):
        compare_review_packs(packs[0], changed)


def test_a_correction_is_asked_answered_and_kept(packs: tuple[Path, Path], tmp_path: Path) -> None:
    log = tmp_path / "log" / "review-log.json"
    sealed = verify_review_pack(packs[1])
    assert read_corrections(log) == ()
    first = request_correction(
        packs[1], log, by="B. Lee", text="Use the filed lapse table.", decision="D01"
    )
    assert first.id == "C01" and first.waiting and first.pack_digest == sealed.digest
    for wrong in ({"by": " "}, {"text": ""}, {"decision": "D99"}):
        with pytest.raises(InputError):
            request_correction(packs[1], log, **{"by": "B. Lee", "text": "x"} | wrong)
    with pytest.raises(InputError, match="is the pack the request is about"):
        answer_correction(log, "C01", by="A. Actuary", text="Done.", corrected=packs[1])
    answered = answer_correction(log, "C01", by="A. Actuary", text="Done.", corrected=packs[0])
    assert not answered.waiting and answered.corrected_digest != sealed.digest
    with pytest.raises(InputError, match="already has an answer"):
        answer_correction(log, "C01", by="A. Actuary", text="Again.")
    with pytest.raises(InputError, match="no request C07"):
        answer_correction(log, "C07", by="A. Actuary", text="Done.")
    assert read_corrections(log) == (answered,)
    assert verify_review_pack(packs[1]) == sealed  # the pack itself never changes
    log.write_text("{}", encoding="utf-8")
    with pytest.raises(InputError, match="cannot be read as a review log"):
        read_corrections(log)


def test_the_commands(
    packs: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    december, january = map(str, packs)
    log = str(tmp_path / "log.json")
    assert main(["pack", "compare", december, january]) == 0
    printed = capsys.readouterr().out
    assert (
        "since 'December'" in printed and "input changed: lapse_rates_term (assumption)" in printed
    )
    ask = ["pack", "request", january, "--log", log, "--by", "B. Lee", "--text", "Why higher?"]
    assert main([*ask, "--decision", "D01"]) == 0
    assert main(["pack", "log", log]) == 0
    assert "1 of 1 request(s) wait for an answer." in capsys.readouterr().out
    reply = ["pack", "answer", "C01", "--log", log, "--by", "A. Actuary", "--text", "New study."]
    assert main(reply) == 0
    assert main(["pack", "log", log, "--json"]) == 0
    (item,) = json.loads(capsys.readouterr().out.split("\n", 2)[2])
    assert item["answer"] == "New study."
