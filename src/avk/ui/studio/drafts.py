"""Drafts: the changes a person has made and not yet run, kept in the studio home.

    home/access.key                    the key in the link the studio opens
    home/drafts/<session>/session.json when the session started and was last used
    home/drafts/<session>/<name>.json  one draft: the edits over one run file

A draft holds edited tables and selected policy identifiers, so it never stays in the
browser. It belongs to one browser session (a cookie that ends with the browser), only the
person who started the studio can read the folder, and it is deleted once the session has
not been used for `idle` (eight hours unless the studio is started with another limit).
A restart of the studio or a reload of the page keeps it.
"""

import getpass
import hashlib
import hmac
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from avk.ui.studio.compose import Setup, TableEdit
from avk.ui.studio.store import read_json, write_json

IDLE = timedelta(hours=8)
SWEEP_SECONDS = 300.0
ENDED = (
    "This session ended because it was not used for {limit}. Its unsaved changes were "
    "removed. Start again, or open the setup of an earlier run."
)


class Draft(BaseModel):
    """The edits over one run file, as the screens hold them."""

    model_config = ConfigDict(extra="forbid")
    label: str = ""
    settings: dict[str, Any] = Field(default_factory=dict)
    parameters: dict[str, dict[str, float]] = Field(default_factory=dict)
    tables: dict[str, TableEdit] = Field(default_factory=dict)
    files: dict[str, TableEdit] = Field(default_factory=dict)
    scope: Literal["all", "selected"] = "all"
    selected: list[str] = Field(default_factory=list)

    def setup(self, workspace: str, run_file: str) -> Setup:
        """The run these edits ask for."""
        edits = self.model_dump(exclude={"scope", "selected"})
        policies = self.selected if self.scope == "selected" else None
        return Setup(workspace=workspace, run_file=run_file, policies=policies, **edits)


class SaveDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: Draft
    revision: int = Field(0, ge=0)  # the revision these edits started from
    session: str | None = None  # the session the page was opened in


class AccessKey(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str


class SessionEnded(Exception):
    """The session expired or was ended: its drafts no longer exist."""


class DraftConflict(Exception):
    """The stored draft is newer than the one these edits started from."""

    def __init__(self, revision: int) -> None:
        super().__init__(revision)
        self.revision = revision


@dataclass(frozen=True)
class StoredDraft:
    workspace: str
    run_file: str
    revision: int
    updated: str
    draft: dict[str, Any]


def make_private(folder: Path) -> bool:
    """Create `folder` so that only the current user (and the system) can read it.

    Returns whether that was possible; a file system without permissions says no."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        try:
            folder.chmod(0o700)
        except OSError:
            return False
        return folder.stat().st_mode & 0o077 == 0
    user = getpass.getuser()
    domain = os.environ.get("USERDOMAIN")
    try:
        done = subprocess.run(
            [
                "icacls",
                str(folder),
                "/inheritance:r",
                "/grant:r",
                f"{domain}\\{user}:(OI)(CI)F" if domain else f"{user}:(OI)(CI)F",
                "*S-1-5-18:(OI)(CI)F",  # the system account
            ],
            capture_output=True,
            check=False,
            timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def _iso(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, UTC).isoformat(timespec="seconds")


def _duration(span: timedelta) -> str:
    minutes = max(1, round(span.total_seconds() / 60))
    if minutes % 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    return f"{minutes // 60} hour{'s' if minutes != 60 else ''}"


class DraftStore:
    """Sessions and their drafts on disk. A session's folder is named by the digest of its
    token, so a listing of the folder does not give anyone the token."""

    def __init__(
        self, root: Path, idle: timedelta = IDLE, clock: Callable[[], float] = time.time
    ) -> None:
        self.root = root
        self.idle = idle
        self.clock = clock
        self.lock = threading.RLock()
        self.private = make_private(root)

    def ended_message(self) -> str:
        return ENDED.format(limit=_duration(self.idle))

    def _folder(self, token: str) -> Path:
        return self.root / hashlib.sha256(token.encode()).hexdigest()[:40]

    def _last_used(self, folder: Path) -> float | None:
        data = read_json(folder / "session.json")
        used = data.get("last_used") if isinstance(data, dict) else None
        return float(used) if isinstance(used, (int, float)) else None

    def _live(self, folder: Path) -> bool:
        used = self._last_used(folder)
        return used is not None and self.clock() - used <= self.idle.total_seconds()

    def identity(self, token: str) -> str:
        """A name for the session that is safe to show: it does not give the token."""
        return self._folder(token).name[:12]

    def start(self) -> str:
        token = secrets.token_urlsafe(32)
        with self.lock:
            stamp = self.clock()
            write_json(self._folder(token) / "session.json", {"started": stamp, "last_used": stamp})
        return token

    def active(self, token: str | None) -> bool:
        with self.lock:
            return bool(token) and self._live(self._folder(str(token)))

    def require(self, token: str | None) -> Path:
        """The folder of a live session; raises `SessionEnded` otherwise."""
        if not token or not self.active(token):
            raise SessionEnded
        return self._folder(token)

    def use(self, token: str | None) -> float:
        """Record that the person is using the session; returns when it now expires."""
        with self.lock:
            folder = self.require(token)
            data = read_json(folder / "session.json", {})
            stamp = self.clock()
            write_json(folder / "session.json", {**data, "last_used": stamp})
            return stamp + self.idle.total_seconds()

    def expires(self, token: str) -> float:
        with self.lock:
            return (self._last_used(self.require(token)) or 0.0) + self.idle.total_seconds()

    def end(self, token: str | None) -> None:
        if token:
            with self.lock:
                shutil.rmtree(self._folder(token), ignore_errors=True)

    def sweep(self) -> int:
        """Delete every session that has been idle too long; returns how many went."""
        removed = 0
        with self.lock:
            for folder in self.root.iterdir() if self.root.is_dir() else ():
                if folder.is_dir() and not self._live(folder):
                    shutil.rmtree(folder, ignore_errors=True)
                    removed += 1
        return removed

    def sweep_in_background(self, every: float = SWEEP_SECONDS) -> None:
        """Expiry does not wait for the next visit: an unattended studio deletes drafts too."""

        def loop() -> None:
            while True:
                time.sleep(every)
                try:
                    self.sweep()
                except OSError:  # a file in use now is removed by a later pass
                    continue

        threading.Thread(target=loop, daemon=True, name="draft-expiry").start()

    # Drafts -----------------------------------------------------------------------------

    @staticmethod
    def _name(workspace: str, run_file: str) -> str:
        return hashlib.sha256(f"{workspace}\0{run_file}".encode()).hexdigest()[:32] + ".json"

    def _read(self, path: Path) -> StoredDraft | None:
        data = read_json(path)
        try:
            return StoredDraft(**data) if isinstance(data, dict) else None
        except TypeError:
            return None

    def get(self, token: str | None, workspace: str, run_file: str) -> StoredDraft | None:
        with self.lock:
            return self._read(self.require(token) / self._name(workspace, run_file))

    def setup(self, token: str | None, workspace: str, run_file: str) -> Setup:
        """The run the stored draft asks for; the unchanged run file when there is none."""
        held = self.get(token, workspace, run_file)
        return Draft(**(held.draft if held else {})).setup(workspace, run_file)

    def put(
        self, token: str | None, workspace: str, run_file: str, draft: Draft, revision: int
    ) -> StoredDraft:
        with self.lock:
            path = self.require(token) / self._name(workspace, run_file)
            held = self._read(path)
            current = held.revision if held else 0
            if revision != current:
                raise DraftConflict(current)
            stored = StoredDraft(
                workspace, run_file, current + 1, _iso(self.clock()), draft.model_dump()
            )
            write_json(path, asdict(stored))
            return stored

    def discard(self, token: str | None, workspace: str, run_file: str) -> None:
        with self.lock:
            (self.require(token) / self._name(workspace, run_file)).unlink(missing_ok=True)

    def listing(self, token: str | None) -> list[StoredDraft]:
        with self.lock:
            folder = self.require(token)
            found = [self._read(p) for p in folder.glob("*.json") if p.name != "session.json"]
        return sorted((d for d in found if d), key=lambda d: d.updated, reverse=True)


# Access -----------------------------------------------------------------------------------


def access_key(home: Path) -> str:
    """The key of this studio home, made once: a restarted studio keeps its open pages."""
    path = home / "access.key"
    try:
        held = path.read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        held = ""
    if len(held) >= 32:
        return held
    key = secrets.token_urlsafe(32)
    home.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as stream:
        stream.write(key)
    return key


def cookie_names(home: Path) -> tuple[str, str]:
    """(access, session) cookie names: browsers share cookies between ports of one host, so
    two studios on one machine need different names."""
    mark = hashlib.sha256(str(home.resolve()).encode()).hexdigest()[:8]
    return f"avk_access_{mark}", f"avk_session_{mark}"


def session_token(request: Request, home: Path) -> str | None:
    return request.cookies.get(cookie_names(home)[1])


def _set_cookie(response: Response, name: str, value: str) -> None:
    # No Max-Age: the cookie ends with the browser. Scripts cannot read it.
    response.set_cookie(name, value, httponly=True, samesite="strict", path="/")


def router(store: DraftStore, home: Path, key: str | None = None) -> APIRouter:
    """Session, access and draft endpoints. Without `key` (a test or an embedding
    application) no access cookie is needed."""
    routes = APIRouter(prefix="/api")
    access_cookie, session_cookie = cookie_names(home)

    def token(request: Request) -> str | None:
        return session_token(request, home)

    def ended() -> HTTPException:
        return HTTPException(410, store.ended_message())

    def describe(held: str, state: str) -> dict[str, Any]:
        return {
            "id": store.identity(held),
            "state": state,
            "expires_at": _iso(store.expires(held)),
            "idle_minutes": round(store.idle.total_seconds() / 60),
            "private": store.private,
            "time": _iso(store.clock()),
            "drafts": [
                {k: v for k, v in asdict(item).items() if k != "draft"}
                for item in store.listing(held)
            ],
        }

    def public(stored: StoredDraft | None, held: str | None) -> dict[str, Any]:
        return {
            "draft": stored.draft if stored else None,
            "revision": stored.revision if stored else 0,
            "updated": stored.updated if stored else None,
            "expires_at": _iso(store.use(held)),
        }

    @routes.post("/access")
    def access(body: AccessKey, response: Response) -> dict[str, Any]:
        if key is not None and not hmac.compare_digest(body.key.encode(), key.encode()):
            raise HTTPException(401, "This link is not from the studio running now.")
        if key is not None:
            _set_cookie(response, access_cookie, key)
        return {"ok": True}

    @routes.get("/session")
    def session(request: Request, response: Response) -> dict[str, Any]:
        """The session's state. Looking does not extend it; a page polls this to learn that
        the session has ended, and then a new one starts."""
        held = token(request)
        if held and store.active(held):
            return describe(held, "active")
        store.sweep()
        new = store.start()
        _set_cookie(response, session_cookie, new)
        return describe(new, "ended" if held else "new")

    @routes.post("/session/use")
    def use(request: Request) -> dict[str, Any]:
        try:
            return {"expires_at": _iso(store.use(token(request)))}
        except SessionEnded:
            raise ended() from None

    @routes.delete("/session")
    def end(request: Request, response: Response) -> dict[str, Any]:
        """Remove every draft of this session now."""
        store.end(token(request))
        response.delete_cookie(session_cookie, path="/", httponly=True, samesite="strict")
        return {"ok": True}

    @routes.get("/draft")
    def read(request: Request, workspace: str, file: str) -> dict[str, Any]:
        held = token(request)
        try:
            return public(store.get(held, workspace, file), held)
        except SessionEnded:
            raise ended() from None

    @routes.put("/draft")
    def save(request: Request, workspace: str, file: str, body: SaveDraft) -> dict[str, Any]:
        held = token(request)
        # A page left open over the end of its session must not write into the next one.
        if held and body.session is not None and body.session != store.identity(held):
            raise ended()
        try:
            stored = store.put(held, workspace, file, body.draft, body.revision)
            return public(stored, held) | {"draft": None}  # the page already holds it
        except SessionEnded:
            raise ended() from None
        except DraftConflict as error:
            raise HTTPException(
                409,
                f"These changes were also edited in another tab (now version {error.revision}). "
                "Load that version, or keep this one to replace it.",
            ) from None

    @routes.delete("/draft")
    def discard(request: Request, workspace: str, file: str) -> dict[str, Any]:
        held = token(request)
        try:
            store.discard(held, workspace, file)
            return public(None, held)
        except SessionEnded:
            raise ended() from None

    return routes


def allowed(request: Request, home: Path, key: str | None) -> bool:
    """Whether a request may use the API: it carries the access cookie, or is asking for it.

    A browser sends the cookie for pages on every port of this computer, so a request that says
    it comes from a page of another address is refused."""
    if key is None or not request.url.path.startswith("/api/"):
        return True
    if request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none"):
        return False
    # A browser gives no Origin when a page only reads, and an old one no Sec-Fetch-Site.
    page = request.headers.get("origin") or request.headers.get("referer")
    if page and urlsplit(page).netloc != request.headers.get("host"):
        return False
    if request.url.path == "/api/access":
        return True
    given = request.cookies.get(cookie_names(home)[0], "")
    return hmac.compare_digest(given.encode(), key.encode())
