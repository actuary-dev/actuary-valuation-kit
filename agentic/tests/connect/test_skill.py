"""The skill teaches only commands and options that exist, and stays short."""

import re
import shlex
from pathlib import Path

import pytest
from avk.cli import main as avk

from avk_agents.connect import cli

FILES = [cli.SKILL / "SKILL.md", *sorted((cli.SKILL / "references").glob("*.md"))]
COMMANDS = sorted(
    {
        line.split("  #")[0].strip()
        for file in FILES
        for block in re.findall(r"```sh\n(.*?)```", file.read_text(encoding="utf-8"), re.S)
        for line in block.splitlines()
    }
)


@pytest.mark.parametrize("command", COMMANDS)
def test_every_command_and_option_exists(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    program, *words = shlex.split(command.replace("<job id>", "job"))
    assert program == "avk"
    name = words[:2] if words[0] in ("demo", "job") else words[:1]
    with pytest.raises(SystemExit) as ended:
        avk([*name, "--help"])
    assert ended.value.code == 0
    shown = capsys.readouterr().out
    assert all(word in shown for word in words if word.startswith("--"))


def test_the_skill_is_short_and_its_links_work() -> None:
    text = FILES[0].read_text(encoding="utf-8")
    assert text.startswith("---\nname: avk\ndescription: ") and len(text.splitlines()) < 100
    description = text.split("description: ", 1)[1].split("\n", 1)[0]
    assert len(description) <= 1024 and ": " not in description
    links = set(re.findall(r"\]\((references/[^)]+)\)", text))
    assert {cli.SKILL / link for link in links} == set(FILES[1:])


def test_the_skill_is_copied_once(tmp_path: Path) -> None:
    assert cli.main(["skill", str(tmp_path / "skills")]) == 0
    copied = tmp_path / "skills" / "avk"
    assert (copied / "SKILL.md").is_file() and (copied / "references" / "run.md").is_file()
    assert cli.main(["skill", str(tmp_path / "skills")]) == 1
