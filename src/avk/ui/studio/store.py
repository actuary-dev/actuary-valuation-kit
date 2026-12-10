"""The studio's home folder: linked workspaces (books of inputs and run files) and runs.

    home/studio.json          linked workspaces
    home/books/<slug>/        books the studio generated (invented demo data)
    home/runs/<id>/           one composed run: run.json, setup.json, changes.json,
                              meta.json, inputs/, output/, audit/, job/

Run folders are written once when the run is composed; only `meta.json`, the job folder,
the output folder and the audit folder change afterwards.
"""

import json
import re
import secrets
import threading
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from avk.runtime.progress import replace_file

RUN_KEYS = ("Valuation_Date", "Run_Type", "Products_to_run")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def new_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", text).strip("-").lower() or "book"


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")
    replace_file(temporary, path)


def read_run_file(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig")
    data = json.loads(text) if path.suffix.lower() == ".json" else yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} is not a run file")
    return data


@dataclass
class Workspace:
    id: str
    name: str
    folder: str
    created: str
    origin: str = "linked"  # linked, or demo:<PRODUCT>
    note: str = ""

    def path(self) -> Path:
        return Path(self.folder)


@dataclass
class RunMeta:
    id: str
    label: str
    workspace: str
    run_file: str
    created: str
    run_type: str
    products: list[str]
    valuation_date: str
    status: str = "queued"
    stage: str = ""
    job: str = ""
    started: str = ""
    finished: str = ""
    error: str = ""
    seconds: float = 0.0
    files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    kernels: dict[str, str] = field(default_factory=dict)
    changes: int = 0
    policies: int | None = None


class Store:
    """Thread-safe access to the studio home folder."""

    def __init__(self, home: Path) -> None:
        self.home = home.resolve()
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "runs").mkdir(exist_ok=True)
        (self.home / "books").mkdir(exist_ok=True)
        (self.home / "jobs").mkdir(exist_ok=True)
        self.lock = threading.RLock()

    # Workspaces -------------------------------------------------------------------------

    @property
    def index(self) -> Path:
        return self.home / "studio.json"

    def workspaces(self) -> list[Workspace]:
        with self.lock:
            data = read_json(self.index, {"workspaces": []})
            return [Workspace(**item) for item in data.get("workspaces", [])]

    def workspace(self, workspace_id: str) -> Workspace:
        for workspace in self.workspaces():
            if workspace.id == workspace_id:
                return workspace
        raise KeyError(f"unknown workspace {workspace_id!r}")

    def add_workspace(self, name: str, folder: Path, origin: str = "linked") -> Workspace:
        folder = folder.resolve()
        if not folder.is_dir():
            raise ValueError(f"{folder} is not a folder")
        with self.lock:
            items = self.workspaces()
            for item in items:
                if Path(item.folder) == folder:
                    return item
            taken = {item.id for item in items}
            base = slug(name)
            workspace_id, number = base, 2
            while workspace_id in taken:
                workspace_id, number = f"{base}-{number}", number + 1
            workspace = Workspace(workspace_id, name, str(folder), now(), origin)
            items.append(workspace)
            write_json(self.index, {"workspaces": [asdict(item) for item in items]})
            return workspace

    def remove_workspace(self, workspace_id: str) -> None:
        """Unlink a workspace; its folder and runs stay on disk."""
        with self.lock:
            items = [item for item in self.workspaces() if item.id != workspace_id]
            write_json(self.index, {"workspaces": [asdict(item) for item in items]})

    def book_folder(self, name: str) -> Path:
        base = self.home / "books" / slug(name)
        folder, number = base, 2
        while folder.exists():
            folder, number = base.with_name(f"{base.name}-{number}"), number + 1
        return folder

    def run_files(self, workspace: Workspace) -> list[dict[str, Any]]:
        """Every JSON or YAML file in the workspace folder (top level and one level down)
        that looks like a run file, with its headline settings."""
        found = []
        folder = workspace.path()
        candidates = sorted(
            [*folder.glob("*.json"), *folder.glob("*.yaml"), *folder.glob("*.yml")]
            + [*folder.glob("*/*.json"), *folder.glob("*/*.yaml")]
        )
        for path in candidates:
            if path.name.startswith(".") or "output" in path.parts[len(folder.parts) :]:
                continue
            try:
                data = read_run_file(path)
            except (OSError, ValueError, yaml.YAMLError):
                continue
            if not all(key in data for key in RUN_KEYS):
                continue
            found.append(
                {
                    "file": path.relative_to(folder).as_posix(),
                    "run_type": data.get("Run_Type"),
                    "products": data.get("Products_to_run"),
                    "valuation_date": str(data.get("Valuation_Date")),
                    "cases": bool(data.get("Cases")),
                    "roll_forward": bool((data.get("IFRS17") or {}).get("Roll_Forward")),
                }
            )
        return found

    # Runs -------------------------------------------------------------------------------

    def run_dir(self, run_id: str) -> Path:
        if not re.fullmatch(r"[0-9A-Za-z_-]+", run_id):
            raise KeyError(run_id)
        path = self.home / "runs" / run_id
        if not path.is_dir():
            raise KeyError(f"unknown run {run_id!r}")
        return path

    def new_run_dir(self) -> tuple[str, Path]:
        run_id = new_id()
        path = self.home / "runs" / run_id
        path.mkdir(parents=True)
        return run_id, path

    def save_meta(self, meta: RunMeta) -> None:
        with self.lock:
            write_json(self.home / "runs" / meta.id / "meta.json", asdict(meta))

    def meta(self, run_id: str) -> RunMeta:
        data = read_json(self.run_dir(run_id) / "meta.json")
        if data is None:
            raise KeyError(f"unknown run {run_id!r}")
        known = set(RunMeta.__dataclass_fields__)
        return RunMeta(**{key: value for key, value in data.items() if key in known})

    def update_meta(self, run_id: str, **changes: Any) -> RunMeta:
        with self.lock:
            meta = self.meta(run_id)
            for key, value in changes.items():
                setattr(meta, key, value)
            self.save_meta(meta)
            return meta

    def runs(self) -> list[RunMeta]:
        result = []
        for path in sorted((self.home / "runs").iterdir(), reverse=True):
            if (path / "meta.json").is_file():
                try:
                    result.append(self.meta(path.name))
                except (KeyError, TypeError):
                    continue
        return result
