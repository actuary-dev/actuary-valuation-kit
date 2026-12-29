"""The route of a build, its limits and its interface, with the engine's checks replaced."""

import json
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from avk_agents.builder import engine, loop, prompts
from avk_agents.builder.api import router
from avk_agents.builder.builds import Absent, BuildError, Builds
from avk_agents.builder.loop import Limits, kept
from avk_agents.builder.shapes import Call, Hand, LookUp
from avk_agents.connect import own_servers
from avk_agents.plugs.talk import ModelError

from ..connect.test_own_servers import SERVER, write
from .scripted import Scripted, code, second, spec

SOURCE = "src/avk_ext_decreasing_term/formulas.py"
POLICIES = "Policy Number,Sum Assured\nHAND,120000\n"
HAND = Hand.model_validate(
    {
        "inputs": [
            {
                "name": "cover",
                "meaning": "Sum assured",
                "table": "policies",
                "where": [{"column": "Policy Number", "value": "HAND"}],
                "column": "Sum Assured",
            }
        ],
        "steps": [{"name": "left", "meaning": "Three fifths are left", "formula": "cover * 3 / 5"}],
        "figures": [
            {
                "name": "left",
                "column": "CASHFLOWS_COVER_IN_FORCE_BE",
                "policy": "HAND",
                "step": 1,
            }
        ],
    }
)


class Checks:
    """What the engine answers, in order: the faults of each check, or none."""

    def __init__(self, *faults: str) -> None:
        self.faults = list(faults)
        self.compared: list[bool] = []

    def __call__(
        self, folder: Path, *, compare: bool, told: Any = lambda _: None, **_: Any
    ) -> engine.Report:
        self.compared.append(compare)
        fault = self.faults.pop(0) if self.faults else ""
        usual = engine.SECOND if compare else "The product loads"
        name, _bar, detail = fault.rpartition("|")
        status = "failed" if fault else "passed"
        item = {"name": name or usual, "status": status, "detail": detail}
        if detail.startswith(("checks/", "The second calculation ")):
            item["fault"] = "in checks/"  # the engine says so of files that cannot be used
        told(item)
        digest = engine.read_package(folder).digest
        report = engine.Report("DECREASING_TERM", digest, compare)
        report.checks = [item]
        report.added = ["CASHFLOWS_COVER_IN_FORCE_BE"]
        return report


def build(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    model: Scripted,
    checks: Checks | None = None,
    limits: Limits | None = None,
    seconds: list[Scripted] | None = None,
) -> tuple[Builds, str]:
    monkeypatch.setattr(engine, "check_package", checks or Checks())
    others = None if seconds is None else lambda: [*seconds]
    builds = Builds(tmp_path / "work", model=lambda: model, seconds=others, limits=limits)
    made = builds.start("A term policy whose cover falls each year.")
    builds.wait(60)
    return builds, made


def answers() -> list[Any]:
    files = {SOURCE: "# product\n", "example/policies.csv": POLICIES}
    return [spec(), code(files), second("# second\n", HAND)]


def test_a_brief_becomes_a_package_with_a_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(*answers())
    builds, made = build(tmp_path, monkeypatch, model)
    shown = builds.shown(made)
    assert (shown["status"], shown["stage"], shown["enabled"]) == ("ready", "ready", False)
    package = tmp_path / "work" / "extensions" / "decreasing-term"
    assert (package / SOURCE).read_text() == "# product\n"
    assert "CASHFLOWS_COVER_IN_FORCE_BE,1," in (package / "checks" / "hand.csv").read_text()
    assert "1.50 US dollars" in shown["report_md"]
    assert "The premium stays level." in shown["report_md"]
    assert {SOURCE, "checks/independent.py"} <= {item["path"] for item in shown["files"]}
    assert "+# product" in builds.diff(made)


WAITING: dict[str, object] = {
    "name": "Waiting Months",
    "type": "months",
    "description": "Months from the policy start in which a death is not paid.",
    "values": [],
    "minimum": None,
    "maximum": 60,
    "default": None,
}


def test_a_column_of_the_specification_is_declared_in_the_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    faulty = spec(columns=[WAITING | {"name": "waiting"}])
    model = Scripted(faulty, spec(columns=[WAITING]), *answers()[1:])
    builds, made = build(tmp_path, monkeypatch, model)
    shown = builds.shown(made)
    assert shown["status"] == "ready"
    assert "words that start with a capital" in str(model.asked[1])
    # Both authors read what the column is.
    for asked in (model.asked[2], model.asked[3]):
        assert "- Waiting Months (self.policy.Waiting_Months): Months from the policy" in str(asked)
        assert "It holds a whole number from 0 to 60. Unit: whole months." in str(asked)
    assert "Every policy needs it." in shown["report_md"]
    factory = tmp_path / "work/extensions/decreasing-term/src/avk_ext_decreasing_term/factory.py"
    assert 'PolicyColumn(\n            "Waiting Months"' in factory.read_text("utf-8")


def test_a_build_saved_before_policy_columns_can_still_be_read() -> None:
    saved = spec().model_dump()
    del saved["columns"]
    assert kept(saved) == spec()


def test_a_known_result_keeps_its_timing_whatever_the_specification_says_of_it() -> None:
    known = {
        "column": "CASHFLOWS_GROSS_RESERVE_PP_RESERVING",
        "meaning": "Gross reserve at the valuation date and each month after it.",
        "new": False,
    }
    own = known | {"column": "CASHFLOWS_COVER_IN_FORCE_BE", "new": True}
    assert prompts.KEPT in prompts.spec_text(spec(results=[known, own]))
    assert prompts.KEPT not in prompts.spec_text(spec(results=[own]))


def test_a_result_that_the_starting_product_does_not_have_goes_back_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    known = {"column": "CASHFLOWS_BE_DEATH_BENEFITS_BE", "meaning": "Deaths.", "new": False}
    wrong = known | {"column": "CASHFLOWS_DEATH_BENEFITS_BE"}
    own = {"column": "CASHFLOWS_COVER_IN_FORCE_BE", "meaning": "Cover", "new": True}
    model = Scripted(spec(results=[wrong, own]), spec(results=[known, own]), *answers()[1:])
    builds, made = build(tmp_path, monkeypatch, model)
    assert builds.shown(made)["status"] == "ready"
    assert "TERM has no result CASHFLOWS_DEATH_BENEFITS_BE" in str(model.asked[1])
    assert "CASHFLOWS_BE_DEATH_BENEFITS_BE" in str(model.asked[1]).rpartition("Do you mean")[2]


def test_a_basis_that_does_not_say_how_fast_expenses_rise_goes_back() -> None:
    basis = 'name = "Second"\nkey = "second"\nmethod = "gross premium"\n[interest]\nrate = 0.03\n'
    told = loop.unsaid(spec(basis=basis))
    assert "expenses of TERM itself rise by its input Inflation" in told
    for said in ("[expenses]\ninflation = 0.0", "[expenses]\ninclude = false"):
        assert not loop.unsaid(spec(basis=basis + said))
    assert not loop.unsaid(spec(basis=basis.replace("gross", "net")))
    assert not loop.unsaid(spec())


def test_the_second_author_never_sees_the_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(*answers())
    build(tmp_path, monkeypatch, model)
    assert "HAND,120000" in str(model.asked[-1])
    assert "# product" not in str(model.asked[-1])


def test_a_question_waits_for_the_person_and_is_asked_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    question = {"question": "Level premium?", "why": "The reserve", "usual": "Yes"}
    asking = spec(questions=[question])
    model = Scripted(asking, *answers())
    builds, made = build(tmp_path, monkeypatch, model)
    assert builds.shown(made)["status"] == "waiting"
    assert builds.shown(made)["questions"] == [question]
    builds.revise(made, "Yes, level.")
    builds.wait(60)
    assert builds.shown(made)["status"] == "ready"
    assert "Yes, level." in str(model.asked[1])


def test_faults_go_back_to_their_authors_in_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checks = Checks("It does not compile", "", "A differs", "A still differs", "")
    model = Scripted(*answers()[:2], code({SOURCE: "# 2\n"}), answers()[2])
    model.answers += [code({SOURCE: "# 3\n"}), second("# 2\n")]
    builds, made = build(tmp_path, monkeypatch, model, checks)
    assert builds.shown(made)["status"] == "ready"
    assert checks.compared == [False, False, True, True, True]
    assert "It does not compile" in str(model.asked[2][1][-1])
    assert "A differs" in str(model.asked[4][1][-1])
    assert "A still differs" in str(model.asked[5][1][-1])
    assert "Corrections: 3" in builds.shown(made)["report_md"]


def test_figures_left_out_go_to_the_author_of_the_second_calculation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(*answers(), second("# 2\n"))
    checks = Checks("", "The second calculation leaves out 4 values", "")
    builds, made = build(tmp_path, monkeypatch, model, checks)
    assert builds.shown(made)["status"] == "ready"
    assert "leaves out 4 values" in str(model.asked[3][1][-1])


def test_the_names_of_the_checks_are_those_of_the_engine() -> None:
    from avk.conformance import checks
    from avk.extend import child, label

    source = Path(child.__file__).read_text(encoding="utf-8")
    assert checks.FIGURES == child.FIGURES
    assert all(name in source for name in label.OPINIONS)


def label_of(builds: Builds, made: str) -> tuple[str, str]:
    shown = builds.shown(made)
    assert shown["status"] == "ready", shown["detail"]
    assert all(line in shown["report_md"] for line in shown["label"]["lines"][:3])
    return shown["label"]["headline"], " ".join(shown["label"]["lines"])


def test_a_difference_goes_on_the_label_and_does_not_hold_the_product_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(*answers(), code(stands=True, note="Year end."), second(stands=True, note="X"))
    checks = Checks("", "B differs", "A differs")
    builds, made = build(tmp_path, monkeypatch, model, checks)
    headline, told = label_of(builds, made)
    assert headline == "A second calculation differs"
    assert "do not agree. A differs" in told and "One says: Year end." in told
    assert engine.own_faults(builds.shown(made)["checks"]) == []


def test_without_a_second_check_nobody_is_asked_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model, checks = Scripted(*answers()[:2]), Checks()
    builds, made = build(tmp_path, monkeypatch, model, checks, seconds=[])
    headline, told = label_of(builds, made)
    assert headline == "No second calculation"
    assert "AVK's own checks passed on" in told and "written by scripted" in told
    assert checks.compared == [False] and not model.answers


def test_only_the_figures_are_worked_out_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    others: list[Scripted] = []
    writer = Scripted(*answers()[:2])
    builds, made = build(tmp_path, monkeypatch, writer, seconds=others)
    with pytest.raises(BuildError, match="nobody work the figures out again"):
        builds.check_again(made)
    others.append(other := Scripted(second("# one\n", HAND)))
    wrote, writer.label = writer.label, "Another AI"  # who asks this time
    builds.check_again(made)
    builds.wait(60)
    headline, told = label_of(builds, made)
    assert headline == "A second calculation agrees" and not other.answers
    assert f"written by {wrote}." in told
    assert "+# product" in builds.diff(made)  # as it was: its author was not asked again


def test_other_ais_check_too_and_new_formulas_are_compared_with_all_of_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = Scripted(*answers()[:2], code({SOURCE: "# 2\n"}))
    first, other = Scripted(second("# one\n", HAND)), Scripted(second("# two\n", HAND))
    first.label, other.label = "First AI", "Other AI"
    # The first agrees, the other does not; the product is corrected, and both agree with it.
    checks = Checks("", "", "A differs", "", "")
    builds, made = build(tmp_path, monkeypatch, writer, checks, seconds=[first, other])
    headline, told = label_of(builds, made)
    assert headline == "A second calculation agrees" and len(checks.compared) == 5
    assert "First AI worked the figures out again" in told and "Other AI worked" in told
    held = tmp_path / "work" / "builds" / made / "second"
    assert (held / "1" / "independent.py").read_text() == "# one\n"
    assert (held / "2" / "independent.py").read_text() == "# two\n"
    assert "# product" not in str(first.asked) + str(other.asked)


def test_a_second_ai_that_fails_does_not_stop_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = Scripted(ModelError("Its credit is used up."))
    other.label = "Other AI"
    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()[:2]), seconds=[other])
    headline, told = label_of(builds, made)
    assert headline == "The second calculation is not finished"
    assert "Other AI did not finish" in told and "credit is used up" in told


class Breaking(Scripted):
    """An AI whose program fails in a way nobody expected."""

    label = "Other AI"

    def ask(self, *_: Any) -> Any:
        raise KeyError("index")


@pytest.mark.parametrize(
    ("other", "why"),
    [(Breaking(), "It broke off"), (Absent("Other AI", "It needs its key."), "needs its key")],
)
def test_a_second_ai_that_breaks_or_is_missing_does_not_stop_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other: Any, why: str
) -> None:
    checks = Checks()
    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()[:2]), checks, seconds=[other])
    headline, told = label_of(builds, made)
    assert headline == "The second calculation is not finished"
    assert "Other AI did not finish" in told and why in told
    assert checks.compared == [False]


class Faulty(Checks):
    """Checks that themselves break off at the given turns, after a report was saved."""

    def __init__(self, at: dict[int, Exception], *faults: str) -> None:
        super().__init__(*faults)
        self.at = at

    def __call__(self, folder: Path, **given: Any) -> engine.Report:
        report = super().__call__(folder, **given)
        if error := self.at.get(len(self.compared)):
            raise error
        return report


@pytest.mark.parametrize(
    ("breaks", "headline", "compared"),
    [
        ([3], "A second calculation agrees", [False, True, True, True]),
        ([3, 4], "A second calculation differs", [False, True, True, True, False]),
    ],
)
def test_a_comparison_that_breaks_off_leaves_a_checked_product(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    breaks: list[int],
    headline: str,
    compared: list[bool],
) -> None:
    """The second author corrects its figures, and looking at those breaks off. The product is
    checked once more, with them or else without."""
    model = Scripted(*answers(), code(stands=True, note="Year end."), second("# 2\n", HAND))
    checks = Faulty(dict.fromkeys(breaks, OSError("the disk is full")), "", "A differs")
    builds, made = build(tmp_path, monkeypatch, model, checks)
    assert label_of(builds, made)[0] == headline
    assert checks.compared == compared


def test_the_last_look_at_a_comparison_may_break_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, other = Scripted(second("# one\n", HAND)), Scripted(second("import os\n"))
    first.label, other.label = "First AI", "Other AI"
    unusable = "checks/independent.py:1 imports os"
    checks = Faulty({4: OSError("the disk is full")}, "", "", unusable)
    writer, limits = Scripted(*answers()[:2]), Limits(repairs=0)
    builds, made = build(tmp_path, monkeypatch, writer, checks, limits, seconds=[first, other])
    headline, told = label_of(builds, made)
    assert headline == "The second calculation is not finished" and "First AI worked" in told
    assert checks.compared == [False, True, True, True, False]


def test_stopping_during_a_correction_brings_the_good_formulas_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(*answers(), code({SOURCE: "# unfinished\n"}))
    checks = Checks("", "A differs")
    held: dict[str, Any] = {}

    def stopping(folder: Path, *, stop: Any, **given: Any) -> engine.Report:
        report = checks(folder, **given)
        if len(checks.compared) == 3:
            held["source"] = (folder / SOURCE).read_text()
            stop.set()
        return report

    builds, made = build(tmp_path, monkeypatch, model, stopping)  # type: ignore[arg-type]
    assert held["source"] == "# unfinished\n"
    assert builds.shown(made)["status"] == "stopped"
    package = tmp_path / "work" / "extensions" / "decreasing-term"
    assert (package / SOURCE).read_text() == "# product\n"


def test_a_change_that_is_stopped_leaves_the_product_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also one that fails: the product may be in use."""
    broken = [code({SOURCE: "# broken\n", SOURCE[:-11] + "extra.py": "#\n"})] * 2
    model = Scripted(*answers(), spec(), *broken)
    checks = Checks("", "", *["The product loads|It does not compile"] * 2)

    def saved(folder: Path, **given: Any) -> engine.Report:
        report = checks(folder, **given)
        (folder / ".build").mkdir(exist_ok=True)
        (folder / ".build" / "report.json").write_text(json.dumps(report.as_dict()))
        return report

    monkeypatch.setattr(engine, "check_package", saved)
    builds = Builds(tmp_path / "work", model=lambda: model, limits=Limits(repairs=1))
    made = builds.start("A term policy whose cover falls each year.")
    builds.wait(60)
    builds.enable(made)
    package = tmp_path / "work" / "extensions" / "decreasing-term"
    held = {p: p.read_bytes() for p in package.rglob("*") if p.is_file()}
    builds.revise(made, "Let it fall faster.")
    builds.wait(60)
    shown = builds.shown(made)
    assert (shown["status"], shown["enabled"]) == ("stopped", True) and len(checks.compared) == 4
    assert {p: p.read_bytes() for p in package.rglob("*") if p.is_file()} == held

    model.answers = [*answers()]
    builds.revise(made, "Let it fall faster.")
    builds.wait(60)
    shown = builds.shown(made)  # a change that is ready waits for the person's yes again
    assert (shown["status"], shown["enabled"]) == ("ready", False)


def test_a_copy_that_cannot_be_kept_does_not_stop_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: Any) -> None:
        raise OSError("the disk is full")

    checks = Checks()

    def last(*args: Any, **given: Any) -> engine.Report:
        report = checks(*args, **given)
        if given["compare"]:
            monkeypatch.setattr(loop, "_write", full)
        return report

    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()), last)  # type: ignore[arg-type]
    assert label_of(builds, made)[0] == "A second calculation agrees"


def test_a_policy_column_that_no_formula_reads_goes_back_to_its_author(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checks = Checks()

    def idle(*args: Any, **given: Any) -> engine.Report:
        report = checks(*args, **given)
        if len(checks.compared) == 1:
            item = {"name": engine.COLUMNS, "status": "not checked", "detail": "No formula reads X"}
            report.checks.append(item)
        return report

    model = Scripted(*answers()[:2], code({SOURCE: "# 2\n"}))
    builds, made = build(tmp_path, monkeypatch, model, idle, seconds=[])  # type: ignore[arg-type]
    assert builds.shown(made)["status"] == "ready" and "No formula reads X" in str(model.asked[2])


def test_two_unusable_second_calculations_end_and_leave_the_product_usable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    others = [Scripted(second("import os\n")), Scripted(second("import os\n"))]
    refused = "checks/independent.py:1 imports os"
    checks = Checks("", refused, refused)
    builds, made = build(
        tmp_path, monkeypatch, Scripted(*answers()[:2]), checks, Limits(repairs=0), seconds=others
    )
    headline, told = label_of(builds, made)
    assert headline == "The second calculation is not finished" and "imports os" in told
    assert checks.compared == [False, True, True, False]  # the last one without their files
    package = tmp_path / "work" / "extensions" / "decreasing-term"
    assert not (package / "checks" / "independent.py").exists()


def test_nobody_agrees_with_the_figures_of_another_author(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wrong = HAND.model_copy(deep=True)
    wrong.steps[0].formula = "cover * unknown"
    first = Scripted(second("# one\n", HAND))
    other = Scripted(second("", wrong), second(stands=True), second("# two\n", HAND))
    checks = Checks()
    builds, made = build(
        tmp_path, monkeypatch, Scripted(*answers()[:2]), checks, seconds=[first, other]
    )
    assert label_of(builds, made)[0] == "A second calculation agrees"
    assert "no figures of yours" in str(other.asked[2][1][-1]) and not other.answers


def test_figures_of_an_earlier_attempt_are_not_used_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(*answers(), *answers()[:2])
    chosen = [model]
    monkeypatch.setattr(engine, "check_package", Checks())
    builds = Builds(tmp_path / "work", model=lambda: model, seconds=lambda: [*chosen])
    made = builds.start("A term policy whose cover falls each year.")
    builds.wait(60)
    held = tmp_path / "work" / "extensions" / "decreasing-term" / "checks" / "independent.py"
    assert held.exists()
    chosen.clear()  # from now on nobody works the figures out again
    builds.revise(made, "The same, please.")
    builds.wait(60)
    assert label_of(builds, made)[0] == "No second calculation" and not held.exists()


def test_the_label_says_what_avk_could_not_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checks = Checks()

    def unknown(*args: Any, **given: Any) -> engine.Report:
        report = checks(*args, **given)
        item = {"name": "Amounts and rates are not mixed", "status": "not checked"}
        report.checks.append(item | {"detail": "TERM reads fields whose units are not known."})
        return report

    monkeypatch.setattr(engine, "check_package", unknown)
    model = Scripted(*answers())
    builds = Builds(tmp_path / "work", model=lambda: model)
    made = builds.start("A term policy whose cover falls each year.")
    builds.wait(60)
    told = label_of(builds, made)[1]
    assert "AVK could not check this. Amounts and rates are not mixed: TERM reads" in told


def test_a_correction_that_breaks_the_product_is_undone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(*answers(), code({SOURCE: "# broken\n", SOURCE[:-11] + "extra.py": "#\n"}))
    checks = Checks("", "A differs", "The product loads|It does not compile", "A differs")
    builds, made = build(tmp_path, monkeypatch, model, checks, Limits(repairs=1))
    assert label_of(builds, made)[0] == "A second calculation differs"
    package = tmp_path / "work" / "extensions" / "decreasing-term"
    assert (package / SOURCE).read_text() == "# product\n"
    assert not (package / SOURCE).with_name("extra.py").exists()


def test_the_label_tells_when_the_formulas_were_changed_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()))
    package = tmp_path / "work" / "extensions" / "decreasing-term"
    assert label_of(builds, made)[0] == "A second calculation agrees"
    (package / SOURCE).write_text("# by hand\n")
    headline, told = label_of(builds, made)
    assert headline == "Changed since it was checked" and "Check the product again." in told


@pytest.mark.parametrize(
    ("limits", "told"),
    [
        (Limits(repairs=1), "limit of 1 corrections"),
        (Limits(dollars=1.2), "money limit"),
        (Limits(minutes=0), "time limit"),
    ],
)
def test_a_build_keeps_to_its_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limits: Limits, told: str
) -> None:
    model = Scripted(spec(), *[code({SOURCE: "# x\n"}) for _ in range(9)])
    builds, made = build(tmp_path, monkeypatch, model, Checks(*["Wrong"] * 9), limits)
    shown = builds.shown(made)
    assert shown["status"] == "stopped" and told in shown["detail"]
    assert shown["cost_usd"] <= limits.dollars


@pytest.mark.parametrize(
    "path",
    [
        "pyproject.toml",
        "../other/src/a.py",
        "src/avk_ext_decreasing_term/../../../x.py",
        "src/other/formulas.py",
        "checks/hand.csv",
        "example/basis/new.csv",
        "C:/x.py",
    ],
)
def test_the_model_writes_only_its_own_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    model = Scripted(spec(), code({SOURCE: "# partly\n", path: "x"}))
    builds, made = build(tmp_path, monkeypatch, model, limits=Limits(repairs=0))
    assert "may not be written" in builds.shown(made)["detail"]
    package = tmp_path / "work" / "extensions" / "decreasing-term"
    assert (package / SOURCE).read_text() != "# partly\n"


def test_a_failed_answer_is_asked_again_once_and_its_cost_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = ModelError("Cut off", "retry", cost=1.0)
    builds, made = build(tmp_path, monkeypatch, Scripted(broken, *answers()))
    assert builds.shown(made)["status"] == "ready"
    assert builds.shown(made)["cost_usd"] == 2.5


def test_an_impossible_product_says_why(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    builds, made = build(tmp_path, monkeypatch, Scripted(spec(cannot="It needs unit funds.")))
    assert builds.shown(made)["detail"] == "This cannot be built yet: It needs unit funds."


def test_a_package_changed_after_its_checks_cannot_be_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()))
    with pytest.raises(BuildError, match="as it is now. Ask for a change"):
        builds.enable(made)
    assert not builds.shown(made)["enabled"]


def test_discard_keeps_the_files_and_frees_the_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()))
    builds.discard(made)
    shown = builds.shown(made)
    assert shown["stage"] == "discarded"
    assert not (tmp_path / "work" / "extensions" / "decreasing-term").exists()
    assert (tmp_path / "work" / "builds" / made / "discarded" / SOURCE).is_file()
    with pytest.raises(BuildError, match="discarded"):
        builds.revise(made, "again")


def test_a_running_build_stops_after_its_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    going, release = threading.Event(), threading.Event()

    class Slow(Checks):
        def __call__(self, *given: Any, **named: Any) -> engine.Report:
            going.set()
            release.wait(30)
            return super().__call__(*given, **named)

    monkeypatch.setattr(engine, "check_package", Slow())
    monkeypatch.setattr("avk_agents.builder.builds.PATIENCE", 0.1)
    builds = Builds(tmp_path / "work", model=lambda: Scripted(*answers()))
    made = builds.start("A plan")
    assert going.wait(30)
    with pytest.raises(BuildError, match="Another build is running"):
        builds.start("Another plan")
    with pytest.raises(BuildError, match="after its current step"):
        builds.discard(made)
    release.set()
    builds.wait(30)
    assert builds.shown(made)["detail"] == "You stopped this build."
    builds.discard(made)
    assert builds.shown(made)["stage"] == "discarded"


def test_a_build_survives_a_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()))
    again = Builds(tmp_path / "work", model=lambda: Scripted())
    assert again.shown(made) == builds.shown(made)
    assert again.events(made) == builds.events(made)
    path = tmp_path / "work" / "builds" / made / "state.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"status": "running"}))
    assert Builds(tmp_path / "work").shown(made)["status"] == "stopped"


def test_the_author_of_the_specification_reads_from_the_persons_own_servers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "work" / "assistant"
    home.mkdir(parents=True)
    script = tmp_path / "invented.py"
    script.write_text(SERVER, encoding="utf-8")
    entry = {"command": sys.executable, "args": [str(script)], "env": {"KEY": "none"}}
    write(home, {"wording": entry, "gone": {"command": "no-such-program-here"}})
    own_servers.switch(home, "wording", True, ["delete"], builds=True)
    own_servers.switch(home, "gone", True, builds=True)
    asked = [
        Call(tool="wording__rows", arguments='{"count": 3}'),
        Call(tool="wording__delete", arguments='{"name": "x"}'),
    ]
    model = Scripted(LookUp(calls=asked), LookUp(calls=[]), *answers())
    builds, made = build(tmp_path, monkeypatch, model)
    assert builds.shown(made)["status"] == "ready"
    first, second_round, wanted = model.asked[:3]
    assert "wording__rows" in str(first) and "wording__delete" not in str(first)
    assert '"rows":[0,1,2]' in str(second_round) and "deleted" not in str(second_round)
    assert '"rows":[0,1,2]' in str(wanted), "the specification gets what was found"
    assert not any("<found" in str(talk) for _, talk in model.asked[3:]), "and nobody else"
    report = builds.shown(made)["report_md"]
    assert "Looked up: wording__rows" in report and "Not read: gone" in report


def test_two_programs_share_a_folder_and_one_builds_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    going, release = threading.Event(), threading.Event()

    class Slow(Checks):
        def __call__(self, *given: Any, **named: Any) -> engine.Report:
            going.set()
            release.wait(30)
            return super().__call__(*given, **named)

    monkeypatch.setattr(engine, "check_package", Slow())
    monkeypatch.setattr("avk_agents.builder.builds.PATIENCE", 0.1)
    page = Builds(tmp_path / "work", model=lambda: Scripted(*answers()))
    tool = Builds(tmp_path / "work", model=lambda: Scripted(*answers()))
    made = tool.start("A plan")
    assert going.wait(30)
    assert page.shown(made)["status"] == "running" and not page.ended(made)
    assert Builds(tmp_path / "work").shown(made)["status"] == "running"
    with pytest.raises(BuildError, match="Another build is running"):
        page.start("Another plan")
    with pytest.raises(BuildError, match="stop it there"):
        page.discard(made)
    release.set()
    tool.wait(30)
    assert page.shown(made) == tool.shown(made) and page.shown(made)["status"] == "ready"
    held = page._hold(tmp_path / "work" / "builds" / made)
    assert held, "nobody builds it now"
    for change in (tool.discard, tool.enable):
        with pytest.raises(BuildError, match="stop it there"):
            change(made)
    held.close()
    assert page.events(made) == tool.events(made)
    page.start("Another plan")
    page.wait(30)
    assert len(tool.listed()) == 2


def test_a_build_that_ends_while_another_program_looks_stays_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()))
    path = tmp_path / "work" / "builds" / made / "state.json"
    ready = path.read_text(encoding="utf-8")
    path.write_text(json.dumps(json.loads(ready) | {"status": "running"}), encoding="utf-8")
    hold = Builds._hold

    def ends_first(self: Builds, folder: Path) -> Any:
        path.write_text(ready, encoding="utf-8")
        return hold(self, folder)

    monkeypatch.setattr(Builds, "_hold", ends_first)
    assert Builds(tmp_path / "work").shown(made)["status"] == "ready"
    assert json.loads(path.read_text(encoding="utf-8")) == json.loads(ready)


def test_a_change_does_not_bring_back_a_build_that_another_program_discarded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page, made = build(tmp_path, monkeypatch, Scripted(*answers()))
    tool = Builds(tmp_path / "work", model=lambda: Scripted(), seconds=lambda: ())
    hold = Builds._hold

    def discarded_first(self: Builds, folder: Path) -> Any:
        monkeypatch.setattr(Builds, "_hold", hold)
        page.discard(made)
        return hold(self, folder)

    monkeypatch.setattr(Builds, "_hold", discarded_first)
    with pytest.raises(BuildError, match="Another program has just changed this build"):
        tool.revise(made, "Make the cover fall faster.")
    assert tool.state(made).stage == "discarded"


def test_a_build_that_cannot_start_gives_its_rights_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()))

    def full(*_: Any) -> None:
        raise OSError("The disk is full.")

    with monkeypatch.context() as disk:
        disk.setattr(Builds, "_save", full)
        with pytest.raises(OSError, match="disk is full"):
            builds.revise(made, "Make the cover fall faster.")
    assert builds.state(made).status == "ready"
    for folder in (tmp_path / "work" / "builds", tmp_path / "work" / "builds" / made):
        held = builds._hold(folder)
        assert held, "nobody has it"
        held.close()


def test_a_build_whose_last_event_is_cut_off_can_go_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()))
    told = builds.events(made)
    path = tmp_path / "work" / "builds" / made / "events.jsonl"
    path.write_bytes(path.read_bytes()[:-9])
    again = Builds(tmp_path / "work", model=lambda: Scripted(*answers()))
    assert [item["build_id"] for item in again.listed()] == [made]
    assert again.events(made) == told[:-1]
    again.revise(made, "Send it again.")
    again.wait(60)
    assert again.shown(made)["status"] == "ready"
    assert Builds(tmp_path / "work").events(made) == again.events(made)


def test_an_error_inside_the_builder_ends_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(loop, "report_text", lambda *_: 1 / 0)
    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()))
    assert "ZeroDivisionError" in builds.shown(made)["detail"]


def test_the_interface(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    builds, made = build(tmp_path, monkeypatch, Scripted(*answers()))
    app = FastAPI()
    app.include_router(router(builds))
    with TestClient(app) as client:
        at = "/api/assistant/builds"
        assert client.get(at).json()["builds"][0]["build_id"] == made
        assert client.get(f"{at}/{made}").json()["stage"] == "ready"
        assert "+# product" in client.get(f"{at}/{made}/diff").json()["diff"]
        stream = client.get(f"{at}/{made}/events").text
        names = {line[7:] for line in stream.splitlines() if line.startswith("event: ")}
        assert names == {"stage", "file", "check", "ready"}
        last = client.get(f"{at}/{made}/events", headers={"Last-Event-ID": "3"}).text
        assert last.startswith("id: 4\n")
        assert client.post(f"{at}/{made}/enable").status_code == 409
        assert client.get(f"{at}/none").status_code == 404
        assert client.post(at, json={"brief": "  "}).status_code == 422
        assert client.post(f"{at}/{made}/discard").json()["stage"] == "discarded"
