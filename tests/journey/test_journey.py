"""The journey record: what it holds, what it never holds and what it does not conclude."""

import json
import os
import re
import shlex
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest

from avk.cli import main as avk
from avk.journey import compare_journey, load_journey, note_step, start_journey, time_step
from avk.journey import record as module
from avk.journey.__main__ import main
from avk.runtime.errors import InputError

GUIDE = Path(__file__).parents[2] / "docs" / "journey-times.md"
NOON = datetime(2026, 1, 5, 12, tzinfo=UTC)
BASELINE = {
    "schema": "avk.journey-baseline/1",
    "name": "Spreadsheets",
    "scope": "Term book, one valuation",
    "steps": {
        "import": {"hands_on_minutes": 60, "waiting_minutes": 10, "rework_minutes": 30},
        "review": {"hands_on_minutes": 90},
    },
}


def python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def ticking(*seconds: float):
    """A clock that shows these times, one at each look."""
    times = iter(seconds)
    return lambda: next(times)


@pytest.fixture
def record(tmp_path: Path) -> Path:
    return start_journey(
        tmp_path / "record.jsonl", "Q4", "Term book, one valuation", now=lambda: NOON
    )


@pytest.fixture
def baseline(tmp_path: Path):
    def write(**changes) -> Path:
        path = tmp_path / "present.json"
        path.write_text(json.dumps(BASELINE | changes), encoding="utf-8")
        return path

    return write


def row(found, step: str, figure: str):
    (one,) = [x for x in found.rows if (x.step, x.figure) == (step, figure)]
    return one


def test_a_command_is_measured_and_its_exit_code_passes_through(record):
    for expected, times in ((3, (10.0, 100.0)), (0, (200.0, 230.5))):
        code, problem = time_step(
            record,
            "import",
            python(f"raise SystemExit({expected})"),
            clock=ticking(*times),
            now=lambda: NOON,
        )
        assert (code, problem) == (expected, None)
    first, second = load_journey(record).entries
    assert (first.seconds, first.attempt, first.exit_code) == (90.0, 1, 3)
    assert (second.seconds, second.attempt, second.exit_code) == (30.5, 2, 0)
    assert (first.source, first.at) == ("measured", NOON)


def test_the_output_of_the_command_passes_through(record):
    code = "import sys; print('seen'); print('warned', file=sys.stderr); sys.exit(4)"
    words = ["-m", "avk.journey", "time", str(record), "run", "--", *python(code)]
    done = subprocess.run([sys.executable, *words], capture_output=True, text=True, check=False)
    assert (done.returncode, done.stdout, done.stderr) == (4, "seen\n", "warned\n")


def test_attempts_are_counted_for_each_step(record):
    for step in ("import", "run", "import"):
        time_step(record, step, python("pass"))
    assert [(e.step, e.attempt) for e in load_journey(record).entries] == [
        ("import", 1),
        ("run", 1),
        ("import", 2),
    ]


def test_nothing_about_the_command_the_computer_or_the_person_is_recorded(record):
    time_step(record, "check", python("'secret-argument'"))
    note_step(record, "review", 5, "hands-on")
    text = record.read_text(encoding="utf-8")
    names = {name for line in text.splitlines()[1:] for name in json.loads(line)}
    assert names == {"step", "source", "kind", "seconds", "at", "attempt", "exit_code"}
    for private in ("secret-argument", "python", Path.home().name, str(record.parent)):
        assert private not in text


@pytest.mark.parametrize("scope", [r"Book in C:\Users\somebody\book", "", "  "])
def test_a_scope_must_say_something_and_hold_no_path(tmp_path, scope):
    with pytest.raises(InputError, match="scope"):
        start_journey(tmp_path / "record.jsonl", "Q4", scope)
    assert not list(tmp_path.iterdir())


def test_a_record_is_never_replaced(record):
    before = record.read_bytes()
    with pytest.raises(InputError, match="already exists"):
        start_journey(record, "Again", "Another")
    assert record.read_bytes() == before


def test_without_a_record_nothing_is_run(tmp_path):
    made = tmp_path / "made"
    with pytest.raises(InputError, match="Start a record"):
        time_step(tmp_path / "none.jsonl", "run", python(f"open({str(made)!r}, 'w')"))
    assert not made.exists()


def test_a_command_that_does_not_exist_is_no_attempt(record):
    with pytest.raises(InputError, match="not found"):
        time_step(record, "run", ["no-such-program-at-all"])
    with pytest.raises(InputError, match="not found"):
        time_step(record, "run", [])
    assert not load_journey(record).entries


def test_entered_time_stays_marked_as_entered(record):
    note_step(record, "review", 25, "hands-on", now=lambda: NOON)
    (entry,) = load_journey(record).entries
    assert (entry.source, entry.kind, entry.seconds) == ("entered", "hands-on", 1500.0)
    assert (entry.attempt, entry.exit_code) == (None, None)


@pytest.mark.parametrize(
    "step, minutes, kind",
    [("review", -1, "waiting"), ("review", float("nan"), "waiting"), ("lunch", 1, "waiting"),
     ("review", float("inf"), "waiting"), ("review", 1, "asleep")],
)  # fmt: skip
def test_an_entry_that_means_nothing_is_refused(record, step, minutes, kind):
    before = record.read_bytes()
    with pytest.raises(InputError):
        note_step(record, step, minutes, kind)
    assert record.read_bytes() == before


def test_entries_added_together_are_all_kept(record):
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: note_step(record, "review", i, "waiting"), range(40)))
    assert sorted(e.seconds / 60 for e in load_journey(record).entries) == list(range(40))


def test_two_programs_can_add_together(record):
    words = [sys.executable, "-m", "avk.journey", "time", str(record), "run", "--"]
    running = [subprocess.Popen([*words, *python("pass")]) for _ in range(4)]
    assert [program.wait(60) for program in running] == [0] * 4
    assert sorted(e.attempt for e in load_journey(record).entries) == [1, 2, 3, 4]


@pytest.mark.parametrize(
    "damage",
    [
        lambda text: text[:-5],
        lambda text: text.replace('"seconds": 60.0', '"seconds": "NaN"'),
        lambda text: text.replace("entered", "guessed"),
        lambda text: text + "\n",
        lambda text: text.replace("avk.journey/1", "avk.other/1"),
        lambda text: "",
    ],
)
def test_a_damaged_record_is_refused_and_left_alone(record, tmp_path, damage):
    note_step(record, "review", 1, "waiting")
    record.write_text(damage(record.read_text("utf-8")), encoding="utf-8", newline="\n")
    before, made = record.read_bytes(), tmp_path / "made"
    with pytest.raises(InputError, match=r"line \d is damaged"):
        time_step(record, "run", python(f"open({str(made)!r}, 'w')"))
    with pytest.raises(InputError):
        note_step(record, "review", 1, "waiting")
    assert record.read_bytes() == before
    assert not made.exists()


def test_the_exit_code_survives_when_the_time_cannot_be_recorded(record, monkeypatch, capsys):
    def refuse(*arguments):
        raise InputError("held by another program")

    monkeypatch.setattr(module, "_add", refuse)
    assert main(["time", str(record), "run", "--", *python("raise SystemExit(5)")]) == 5
    assert "not recorded: held by another program" in capsys.readouterr().err


def measured(record: Path, step: str, *minutes: float) -> None:
    for value in minutes:
        time_step(record, step, python("pass"), clock=ticking(0.0, value * 60))


def test_both_sides_are_shown_with_measured_and_entered_apart(record, baseline):
    measured(record, "import", 2, 3)
    note_step(record, "import", 15, "hands-on")
    note_step(record, "import", 4, "waiting")
    found = compare_journey(record, baseline())
    hands_on, waiting, rework = (
        row(found, "import", figure) for figure in ("hands-on", "waiting", "rework")
    )
    assert (hands_on.present, hands_on.measured, hands_on.entered) == (60, None, 15)
    assert (waiting.measured, waiting.entered, waiting.difference) == (2, 4, -4)
    assert (rework.measured, rework.difference) == (3, -27)
    assert "| import | waiting | 10.0 | 2.0 | 4.0 | -4.0 |" in found.markdown()


def test_what_is_missing_is_never_zero(record, baseline):
    note_step(record, "import", 15, "hands-on")
    found = compare_journey(record, baseline())
    assert row(found, "import", "rework").recorded is None
    assert row(found, "review", "hands-on").difference is None
    assert row(found, "pack", "hands-on").present is None
    text = found.markdown()
    assert "| review | hands-on | 90.0 | - | missing | not available |" in text
    assert "| pack | rework | missing | missing | - | not available |" in text
    assert "Over the 1 of 15 figures that both sides have: 60.0 minutes present, 15.0" in text


def test_one_attempt_is_a_measured_rework_of_zero(record, baseline):
    measured(record, "import", 2)
    assert row(compare_journey(record, baseline()), "import", "rework").measured == 0


def test_no_shared_figure_gives_no_total(record, baseline):
    text = compare_journey(record, baseline()).markdown()
    assert "no figure that both sides have" in text
    assert "draws no conclusion" in text


def test_cost_only_with_an_hourly_cost_and_only_for_hands_on_time(record, baseline):
    measured(record, "import", 600)
    note_step(record, "import", 30, "hands-on")
    assert "Cost" not in compare_journey(record, baseline()).markdown()
    text = compare_journey(record, baseline(hourly_cost=80, currency="EUR")).markdown()
    assert "at 80.00 an hour (EUR), for import: 80.00 present, 40.00 recorded" in text


def test_different_scopes_are_a_warning(record, baseline):
    assert "scopes differ" not in compare_journey(record, baseline()).markdown()
    assert "scopes differ" in compare_journey(record, baseline(scope="Two books")).markdown()


def test_packs_accepted_come_from_a_person_on_both_sides(record, baseline):
    note_step(record, "import", 30, "hands-on")
    text = compare_journey(record, baseline()).markdown()
    assert "Packs accepted: present missing, recorded missing." in text
    text = compare_journey(record, baseline(packs_accepted=2), packs_accepted=1).markdown()
    assert "Minutes for each accepted pack, same figures: 30.0 present, 30.0 recorded." in text


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"steps": {"import": {"hands_on_minutes": -1}}}, "hands_on_minutes"),
        ({"steps": {"lunch": {}}}, "lunch"),
        ({"hourly_cost": 0}, "hourly_cost"),
        ({"schema": "x"}, "schema"),
    ],
)
def test_figures_that_mean_nothing_are_named(record, baseline, changes, message):
    with pytest.raises(InputError, match=message):
        compare_journey(record, baseline(**changes))


def test_a_report_never_replaces_a_file(record, baseline, tmp_path, capsys):
    out = tmp_path / "report.md"
    words = ["compare", str(record), str(baseline()), "--out", str(out)]
    assert main(words) == 0
    assert out.read_text("utf-8") == capsys.readouterr().out
    assert main(words) == 1
    assert "already exists" in capsys.readouterr().err


def test_a_console_that_cannot_show_a_character_still_shows_the_report(record, baseline):
    words = [
        "-m",
        "avk.journey",
        "compare",
        str(record),
        str(baseline(name="\u0928\u092e\u0942\u0928\u093e")),
    ]
    done = subprocess.run(
        [sys.executable, *words],
        capture_output=True,
        check=False,
        env=os.environ | {"PYTHONIOENCODING": "cp1252"},
    )
    assert (done.returncode, done.stderr) == (0, b"")
    assert b"\\u0928" in done.stdout


def test_no_other_command_knows_about_the_record():
    root = Path(module.__file__).parents[1]
    others = [p for p in root.rglob("*.py") if p.parent.name != "journey" and p.name != "cli.py"]
    assert not [p.name for p in others if "avk.journey" in p.read_text(encoding="utf-8")]


def test_the_guide_works_as_written(tmp_path, monkeypatch, capfd):
    monkeypatch.chdir(tmp_path)
    blocks = re.findall(
        r"```(\w+)(?: title=\"([^\"]+)\")?\n(.*?)```", GUIDE.read_text("utf-8"), re.S
    )
    monkeypatch.setenv(
        "PATH", str(Path(sys.executable).parent), prepend=";" if sys.platform == "win32" else ":"
    )
    for kind, title, body in blocks:
        if title:
            Path(title).write_text(body, encoding="utf-8")
        elif kind == "sh":
            for command in body.replace("\\\n", " ").splitlines():
                words = shlex.split(command)
                assert words[:2] == ["avk", "journey"], command
                assert avk(words[1:]) == 0, capfd.readouterr()
    (shown,) = [body for kind, _, body in blocks if kind == "text"]
    report = Path("report.md").read_text(encoding="utf-8")
    for line in shown.splitlines():
        assert line in report
