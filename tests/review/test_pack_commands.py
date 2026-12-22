"""The guide's commands, from a finished run to a verified and rebuilt pack."""

import json
import shutil
from pathlib import Path

import pytest

from avk.cli import main
from avk.review.finished import FinishedRun

type Runs = tuple[Path, Path]


def test_write_verify_and_replay(
    runs: Runs, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "pack"
    write = ["pack", "write", str(runs[1] / "output"), "--out", str(out), "--zip"]
    assert main([*write, "--reference", str(runs[0]), "--title", "Year end"]) == 0
    printed = capsys.readouterr().out
    assert "control totals tie." in printed and "The pack records no approval." in printed
    digest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["pack_digest"]
    assert digest in printed

    archive = str(out.with_name("pack.zip"))
    assert main(["pack", "verify", archive, "--digest", digest.upper(), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert main(["pack", "verify", archive, "--digest", "0" * 64]) == 1
    assert "not the one you received" in capsys.readouterr().out

    inputs = tmp_path / "inputs"
    inputs.mkdir()
    for item in FinishedRun(runs[1]).inputs:
        shutil.copy(item.path, inputs / f"{item.sha256[:8]}.dat")
    replay = ["pack", "replay", archive, "--inputs", str(inputs), "--out", str(tmp_path / "again")]
    assert main(replay) == 0
    assert "Rebuilt: identical" in capsys.readouterr().out

    (out / "results.csv").write_text("changed", encoding="utf-8")
    assert main(["pack", "verify", str(out)]) == 1
    assert "results.csv was changed" in capsys.readouterr().out


def test_a_mistake_is_explained_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["pack", "write", str(tmp_path), "--out", str(tmp_path / "pack")]) == 1
    captured = capsys.readouterr()
    assert "holds no run record" in captured.out + captured.err
