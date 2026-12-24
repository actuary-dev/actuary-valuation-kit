"""The link check itself, and the links of this repository."""

import importlib.util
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
