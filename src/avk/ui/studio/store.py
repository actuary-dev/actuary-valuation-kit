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
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from avk import api
from avk.runtime.progress import replace_file

# What marks a file as a run file, in the spelling of either version.
MARKS = ("Run_Type", "Products_to_run", "Products_To_Run")
_MARKED = re.compile(rf"""["']?\b({"|".join(MARKS)})["']?\s*:""")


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


def stamps(files: Iterable[str]) -> dict[str, list[int]]:
    """Size and modification time of each file that exists, to notice an edit unread."""
    found = {}
    for name in files:
        try:
            state = Path(name).stat()
        except OSError:
            continue
        found[name] = [state.st_size, state.st_mtime_ns]
    return found


def _is_run_file(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return False
    if not _MARKED.search(text):
        return False
    try:
        data = json.loads(text) if path.suffix.lower() == ".json" else yaml.safe_load(text)
    except (ValueError, yaml.YAMLError):
        return True  # it names run settings but cannot be parsed
    return isinstance(data, dict) and any(mark in data for mark in MARKS)


def run_file_entry(path: Path, name: str) -> dict[str, Any] | None:
    """One line of a workspace's run-file list, or None when the file is something else.

    A run file that cannot be used is listed with its `problem`: a file that silently leaves
    the list looks like a file that was never there."""
    if not _is_run_file(path):
        return None
    entry: dict[str, Any] = {
        "file": name,
        "version": None,
        "run_type": None,
        "products": [],
        "valuation_date": None,
        "cases": False,
        "roll_forward": False,
        "problem": None,
    }
    try:
        content = api.read_run_file_content(path)
        data = content.settings
        products = data.get("Products_to_run")
        ifrs17 = data.get("IFRS17")
        entry.update(
            version=content.version,
            run_type=data.get("Run_Type"),
            products=products if isinstance(products, list) else [],
            valuation_date=str(data["Valuation_Date"]) if "Valuation_Date" in data else None,
            cases=bool(data.get("Cases")),
            roll_forward=isinstance(ifrs17, dict) and bool(ifrs17.get("Roll_Forward")),
        )
        api.load_run_config(path)
    except api.AvkError as error:
        text = str(error).replace(str(path), path.name).replace(path.as_posix(), path.name)
        entry["problem"] = " ".join(text.split())[:400]
    return entry


@dataclass
class Workspace:
    id: str
    name: str
    folder: str
    created: str
    origin: str = "linked"  # linked, import, or demo:<PRODUCT>
    note: str = ""
    follows: str = ""  # the book of the import whose columns this one reused, such as last month's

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
    digest: str = ""  # the scope this run was started with; empty in runs of earlier studios
    approved: dict[str, str] = field(default_factory=dict)  # by (as typed) and at
    rerun_of: str = ""
    currency: str | None = None
    policy_months: int = 0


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

    def _removed(self) -> dict[str, str]:
        """The folder of each unlinked workspace by its name. Runs and drafts still use the
        name, so no other folder may get it."""
        return dict(read_json(self.index, {}).get("removed") or {})

    def _save(self, items: list[Workspace], removed: dict[str, str]) -> None:
        write_json(self.index, {"workspaces": [asdict(item) for item in items], "removed": removed})

    def workspace(self, workspace_id: str) -> Workspace:
        for workspace in self.workspaces():
            if workspace.id == workspace_id:
                return workspace
        raise KeyError("This book is no longer linked. Open Books and link its folder again.")

    def add_workspace(
        self, name: str, folder: Path, origin: str = "linked", follows: str = ""
    ) -> Workspace:
        folder = folder.resolve()
        if not folder.is_dir():
            raise ValueError(f"There is no folder at {folder}. Check the path.")
        with self.lock:
            items = self.workspaces()
            for item in items:
                if Path(item.folder) == folder:
                    return item
            removed = self._removed()
            earlier = next((key for key, held in removed.items() if Path(held) == folder), None)
            if earlier is not None:
                workspace_id = earlier
                del removed[earlier]
            else:
                taken = {item.id for item in items} | removed.keys()
                taken |= {run.workspace for run in self.runs()}
                base = slug(name)
                workspace_id, number = base, 2
                while workspace_id in taken:
                    workspace_id, number = f"{base}-{number}", number + 1
            workspace = Workspace(workspace_id, name, str(folder), now(), origin, follows=follows)
            self._save([*items, workspace], removed)
            return workspace

    def remove_workspace(self, workspace_id: str) -> None:
        """Unlink a workspace; its folder and runs stay on disk."""
        with self.lock:
            items, removed = self.workspaces(), self._removed()
            removed |= {item.id: item.folder for item in items if item.id == workspace_id}
            self._save([item for item in items if item.id != workspace_id], removed)

    def book_folder(self, name: str) -> Path:
        base = self.home / "books" / slug(name)
        folder, number = base, 2
        while folder.exists():
            folder, number = base.with_name(f"{base.name}-{number}"), number + 1
        return folder

    def run_files(self, workspace: Workspace) -> list[dict[str, Any]]:
        """Every JSON or YAML file in the workspace folder (top level and one level down)
        that is a run file of either version, with its headline settings."""
        found = []
        folder = workspace.path()
        candidates = sorted(
            path
            for level in ("*", "*/*")
            for suffix in (".json", ".yaml", ".yml")
            for path in folder.glob(level + suffix)
        )
        for path in candidates:
            if path.name.startswith(".") or "output" in path.parts[len(folder.parts) :]:
                continue
            entry = run_file_entry(path, path.relative_to(folder).as_posix())
            if entry is not None:
                found.append(entry)
        return found

    # Runs -------------------------------------------------------------------------------

    def run_dir(self, run_id: str) -> Path:
        if not re.fullmatch(r"[0-9A-Za-z_-]+", run_id):
            raise KeyError(run_id)
        path = self.home / "runs" / run_id
        if not path.is_dir():
            raise KeyError("This run was deleted or moved. Choose another under Results.")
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
            raise KeyError("This run was deleted or moved. Choose another under Results.")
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
