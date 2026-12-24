"""The command line explains itself: every command is grouped and every argument described."""

import argparse
import re
from pathlib import Path

import pytest

from avk.cli import main
from avk.cli_text import GROUPS, counted, describe, shown_path


def _help(capsys: pytest.CaptureFixture[str], *command: str) -> str:
    with pytest.raises(SystemExit) as stop:
        main([*command, "--help"])
    assert stop.value.code == 0
    return capsys.readouterr().out


def test_every_command_is_in_one_group(capsys: pytest.CaptureFixture[str]) -> None:
    grouped = [name for _, names in GROUPS for name in names]
    assert len(grouped) == len(set(grouped))
    with pytest.raises(SystemExit):
        main(["no-such-command"])
    choices = capsys.readouterr().err.split("choose from", 1)[1]
    assert sorted(re.findall(r"[a-z][a-z-]*", choices)) == sorted(grouped)
    page = _help(capsys)
    for title, names in GROUPS:
        assert f"{title}:" in page
        for name in names:
            assert re.search(rf"^  {name} +[A-Z]", page, re.M), name


def test_shared_arguments_are_described(capsys: pytest.CaptureFixture[str]) -> None:
    page = _help(capsys, "run")
    assert "Validate, project and write one run" in page
    assert "run file (.json)" in page and "relative paths start from" in page


def test_describe_keeps_help_a_command_wrote() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", help="its own words")
    parser.add_argument("--seed")
    describe(parser)
    found = {action.dest: action.help for action in parser._actions}
    assert found["root"] == "its own words"
    assert found["seed"].startswith("random seed")


def test_paths_and_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert shown_path(tmp_path / "out" / "a.csv") == str(Path("out") / "a.csv")
    outside = tmp_path.parent / "b.csv"
    assert shown_path(outside) == str(outside)
    assert counted(1, "file") == "1 file"
    assert counted(12_000, "policy", "policies") == "12,000 policies"
