"""The promoted tuning file (`agentic/tuning.yaml`, plan sections 14 and 15 R11)."""

from __future__ import annotations

from pathlib import Path

import pytest

from avk_agents.config import TUNING_FILE, tuning_defaults


def _write(repo: Path, text: str) -> None:
    path = repo / TUNING_FILE
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")


def test_no_file_means_no_promoted_settings(tmp_path: Path) -> None:
    assert tuning_defaults(tmp_path) == ()


def test_promoted_settings_are_read_in_order(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "- setting: graph.max_tool_calls\n  value: 60\n- setting: model.critic\n  value: trial\n",
    )
    items = tuning_defaults(tmp_path)
    assert [(item.setting, item.value) for item in items] == [
        ("graph.max_tool_calls", 60),
        ("model.critic", "trial"),
    ]


def test_duplicate_settings_are_refused(tmp_path: Path) -> None:
    _write(tmp_path, "- setting: graph.max_tool_calls\n  value: 60\n" * 2)
    with pytest.raises(ValueError, match="unique"):
        tuning_defaults(tmp_path)
