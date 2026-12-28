"""Conversations, one file each, in the assistant's own folder."""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

Json = dict[str, Any]
TITLE = 60


class Threads:
    """`messages` is what the screen replays; `history` is what a model reads, append-only."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder / "threads"
        self.folder.mkdir(parents=True, exist_ok=True)

    def _path(self, thread_id: str) -> Path | None:
        return self.folder / f"{thread_id}.json" if thread_id.isalnum() else None

    def create(self) -> Json:
        thread: Json = {
            "thread_id": secrets.token_hex(8),
            "title": "New conversation",
            "updated_at": "",
            "messages": [],
            "history": [],
            "prompt": None,  # the instructions and tools a model started this thread with
            "now": None,  # what the assistant itself made last, for "it" and "the last run"
        }
        self.save(thread)
        return thread

    def save(self, thread: Json) -> None:
        thread["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        path = self._path(thread["thread_id"])
        assert path is not None
        part = path.with_suffix(".part")
        part.write_text(json.dumps(thread, ensure_ascii=False), encoding="utf-8")
        part.replace(path)

    def load(self, thread_id: str) -> Json | None:
        path = self._path(thread_id)
        if path is None or not path.is_file():
            return None
        return dict(json.loads(path.read_text(encoding="utf-8")))

    def listing(self) -> list[Json]:
        found = []
        for path in self.folder.glob("*.json"):
            held = json.loads(path.read_text(encoding="utf-8"))
            if held["messages"]:
                found.append({key: held[key] for key in ("thread_id", "title", "updated_at")})
        return sorted(found, key=lambda item: str(item["updated_at"]), reverse=True)


def title_of(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= TITLE else f"{line[: TITLE - 1].rstrip()}…"


def record(events: list[Json], event: str, data: Json) -> None:
    """Add an event so that a replay shows the end state: text joined, progress replaced."""
    if event == "text" and events and events[-1]["event"] == "text":
        events[-1]["data"]["delta"] += data["delta"]
        return
    key = {"tool": "id", "run": "run_id", "build": "build_id"}.get(event)
    if key:
        for item in events:
            if item["event"] == event and item["data"][key] == data[key]:
                item["data"] = data
                return
    events.append({"event": event, "data": dict(data)})
