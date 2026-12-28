"""The link check itself, and the links of this repository."""

import importlib.util
import re
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("check_links", ROOT / "scripts" / "check_links.py")
assert SPEC is not None and SPEC.loader is not None
check_links = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_links)


def test_every_link_in_the_repository_leads_somewhere(capsys):
    assert check_links.main() == 0, capsys.readouterr().out


def test_a_missing_file_and_a_missing_heading_are_reported(tmp_path):
    page = tmp_path / "a.md"
    page.write_text(
        "# Two words: `code`\n[ok](#two-words-code) [web](https://example.com/x)\n"
        "[gone](b.md) [lost](a.md#nowhere)\n```\n[not a link](c.md)\n```\n",
        encoding="utf-8",
    )
    assert check_links.broken(tmp_path, [page]) == [
        "a.md: b.md (no such file)",
        "a.md: a.md#nowhere (no such heading)",
    ]


def test_a_link_with_other_capitals_is_reported_on_every_system(tmp_path):
    (tmp_path / "Guide.md").write_text("# Guide\n", encoding="utf-8")
    page = tmp_path / "a.md"
    page.write_text("[ok](Guide.md) [wrong](guide.md)\n", encoding="utf-8")
    (problem,) = check_links.broken(tmp_path, [page])
    assert problem.startswith("a.md: guide.md (")


def test_no_two_files_differ_only_in_capitals():
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True, encoding="utf-8"
    ).stdout
    names = Counter(name.lower() for name in listed.split("\0") if name)
    assert [name for name, count in names.items() if count > 1] == []


def test_the_pages_for_a_first_hour_hold_no_windows_path():
    """A path like C:\\books means nothing on macOS or Linux; ~/books works everywhere."""
    pages = [
        ROOT / "README.md",
        *(ROOT / "docs").glob("*.md"),
        *(ROOT / "docs/first-hour").glob("*.md"),
    ]
    drive = re.compile(r"\b[A-Za-z]:[\\/](?!/)|%[A-Z]+%|\$env:")
    found = {p.name for p in pages if drive.search(p.read_text(encoding="utf-8"))}
    products = (ROOT / "docs" / "products").glob("*.md")
    found |= {p.name for p in products if "$HOME\\" in p.read_text(encoding="utf-8")}
    assert found <= {"WINDOWS.md", "gpu.md"}  # both are about Windows
