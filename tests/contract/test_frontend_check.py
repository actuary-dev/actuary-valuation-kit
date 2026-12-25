"""`scripts/check_frontend.py` reports a shipped front end that its sources no longer build."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_frontend.py"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("check_frontend", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_changed_added_and_missing_files_are_named(script):
    shipped = {"index.html": b"a\n", "assets/old.js": b"1", "assets/font.woff2": b"\r\n"}
    built = {"index.html": b"b\n", "assets/new.js": b"1", "assets/font.woff2": b"\n"}
    assert script.differences(shipped, built) == [
        "assets/old.js is shipped but no longer built",
        "assets/new.js is built but not shipped",
        "assets/font.woff2 differs from the build",
        "index.html differs from the build",
    ]


def test_line_endings_of_text_files_do_not_count(script):
    assert script.differences({"a.js": b"x\ny"}, {"a.js": b"x\r\ny"}) == []
    # A page built on Windows can hold a doubled return.
    assert script.differences({"a.html": b"x\r\r\ny"}, {"a.html": b"x\ny"}) == []


def test_the_committed_files_are_read_from_git(script, tmp_path):
    def git(*arguments):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *arguments],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    static = tmp_path / "package" / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_bytes(b"shipped\n")
    (static / "assets" / "app.js").write_bytes(b"1\n")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "build")
    (static / "index.html").write_bytes(b"rebuilt\n")
    shipped = script.committed(tmp_path, "package/static")
    assert shipped == {"index.html": b"shipped\n", "assets/app.js": b"1\n"}
