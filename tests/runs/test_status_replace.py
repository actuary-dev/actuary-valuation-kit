"""Run status files survive a reader that briefly holds them open (Windows)."""

from pathlib import Path

import pytest

from avk.runtime import progress
from avk.runtime.progress import replace_file


def test_replace_retries_while_the_target_is_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "run_status.json"
    target.write_text("old", encoding="utf-8")
    temporary = tmp_path / "run_status.tmp"
    temporary.write_text("new", encoding="utf-8")
    real = Path.replace
    refusals = iter([True, True, False])

    def busy(self: Path, other: Path) -> Path:
        if next(refusals):
            raise PermissionError(13, "Access is denied", str(other))
        return real(self, other)

    monkeypatch.setattr(Path, "replace", busy)
    monkeypatch.setattr(progress.time, "sleep", lambda _: None)
    replace_file(temporary, target)
    assert target.read_text(encoding="utf-8") == "new"
    assert not temporary.exists()


def test_replace_gives_up_after_its_attempts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temporary = tmp_path / "a.tmp"
    temporary.write_text("new", encoding="utf-8")

    def refuse(self: Path, other: Path) -> Path:
        raise PermissionError(13, "Access is denied", str(other))

    monkeypatch.setattr(Path, "replace", refuse)
    monkeypatch.setattr(progress.time, "sleep", lambda _: None)
    with pytest.raises(PermissionError):
        replace_file(temporary, tmp_path / "a.json", attempts=3)
