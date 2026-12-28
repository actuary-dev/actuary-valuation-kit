"""`avk start`: from nothing to a first result in the browser, with one command.

It starts Valuation Studio in its own process on a free port, writes an invented book, values it
and opens the result. With the agent layer (`avk-agents`) installed, its server is started
instead: it serves the same Studio with the assistant in it. Everything after the start goes
through the Studio's own HTTP API, so each step can be seen and repeated on its screens.
"""

import argparse
import importlib
import importlib.metadata
import importlib.util
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.cookiejar import CookieJar
from pathlib import Path
from types import FrameType
from typing import Any, NoReturn

from avk.runtime.errors import AvkError

HOST = "127.0.0.1"
PORT = 8765
START_LIMIT = 120.0  # seconds for a server to answer; the first import on a computer is slow
INSTANCE = "studio-instance.json"  # the same record the Windows launcher keeps
# The project's own archive: uv installs from it without Git, and on Windows without long paths.
SOURCE = "https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip"
INSTALL = f'uvx --from "actuary-valuation-kit[ui] @ {SOURCE}" avk start'
PRODUCT = "TERM"
BOOK = "Demo Term"
# The book's own run files. The browser opens on the first; the second follows meanwhile.
RUNS = (
    ("valuation.json", "Demo valuation"),
    ("cases.json", "Demo valuation with higher mortality"),
)


class StartError(AvkError):
    """A reason the Studio did not start, with what to do about it."""


class StudioClient:
    """The Studio's HTTP API on this computer, opened with the key in its home folder."""

    def __init__(self, port: int, home: Path) -> None:
        self.base = f"http://{HOST}:{port}"
        self.home = home
        # An office proxy must never see a request for this computer.
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(CookieJar())
        )

    def key(self) -> str:
        try:
            return (self.home / "access.key").read_text(encoding="ascii").strip()
        except (OSError, ValueError):
            return ""

    def url(self, path: str = "/") -> str:
        """An address for the browser. A browser never sends the part after "#"."""
        key = self.key()
        return f"{self.base}{path}" + (f"#key={key}" if key else "")

    def call(self, method: str, path: str, body: Any = None, timeout: float = 30.0) -> Any:
        request = urllib.request.Request(self.base + path, method=method)
        if body is not None:
            request.data = json.dumps(body).encode()
            request.add_header("Content-Type", "application/json")
        with self.opener.open(request, timeout=timeout) as response:
            return json.loads(response.read())

    def healthy(self) -> bool:
        """Whether a Studio over this home folder answers here."""
        try:
            if self.key():
                self.call("POST", "/api/access", {"key": self.key()}, timeout=5)
            served = self.call("GET", "/api/health", timeout=5).get("home")
        except (OSError, ValueError, AttributeError):
            return False
        return bool(served) and _same_folder(Path(served), self.home)

    def answers(self) -> bool:
        """Whether any web server answers here, a Studio or not."""
        try:
            self.opener.open(self.base + "/", timeout=5).close()
        except urllib.error.HTTPError:
            return True
        except OSError:
            return False
        return True


def _same_folder(first: Path, second: Path) -> bool:
    return os.path.normcase(first.resolve()) == os.path.normcase(second.resolve())


def free_port(requested: int | None) -> int:
    """The requested port, else the usual one, else any free one."""
    for port in (requested,) if requested else (PORT, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if sys.platform == "win32":  # otherwise a port in use can look free
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:  # otherwise a port looks in use for a minute after the last Studio on it
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((HOST, port))
            except OSError:
                continue
            return int(probe.getsockname()[1])
    raise StartError(
        f"Port {requested} is in use by another program. Leave out --port to let AVK choose one."
    )


def running(home: Path) -> StudioClient | None:
    """A Studio already serving this home folder; a stale record is ignored."""
    try:
        port = int(json.loads((home / INSTANCE).read_text(encoding="utf-8"))["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    client = StudioClient(port, home)
    return client if client.healthy() else None


def servers(home: Path, port: int, *, assistant: bool) -> Iterator[tuple[str, list[str]]]:
    """What to try, best first: the agent layer's server, then the Studio alone."""
    if assistant and importlib.util.find_spec("avk_agents") is not None:
        serve = ["-m", "avk_agents.service.cli", "serve", "--host", HOST, "--port", str(port)]
        yield "Valuation Studio with the assistant", serve
    alone = ["-m", "avk.ui.studio", "--home", str(home), "--port", str(port), "--no-browser"]
    yield "Valuation Studio", alone


def _stop(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        process.kill()


def _launch(
    command: list[str], home: Path, port: int, log: Path
) -> tuple[subprocess.Popen[bytes], StudioClient | None]:
    """Start one server and wait. No client when it ended, or answers but is not a Studio."""
    # The log may be sent with a report, so the server leaves the key out of it.
    own = {"AVK_STUDIO_HOME": str(home), "PYTHONUTF8": "1", "AVK_HIDE_KEY": "1"}
    environment = {**os.environ, **own}
    environment.setdefault("AVK_AGENTS_HOME", str(home / "assistant"))
    with log.open("ab") as stream:
        process = subprocess.Popen(
            [sys.executable, *command],
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            env=environment,
        )
    client = StudioClient(port, home)
    deadline = time.monotonic() + START_LIMIT
    try:
        while time.monotonic() < deadline and process.poll() is None:
            if client.healthy():
                return process, client
            if client.answers() and not client.healthy():
                break
            time.sleep(0.3)
    except BaseException:
        _stop(process)
        raise
    return process, None


@contextmanager
def _ends_as_on_ctrl_c() -> Iterator[None]:
    """On Linux and macOS, a closed terminal or a `kill` also stops the server and tidies up.
    A signal that is ignored stays so: `nohup avk start` goes on."""

    def stop(number: int, frame: FrameType | None) -> NoReturn:
        raise KeyboardInterrupt

    numbers = [getattr(signal, name) for name in ("SIGHUP", "SIGTERM") if hasattr(signal, name)]
    before = {n: signal.getsignal(n) for n in numbers if signal.getsignal(n) == signal.SIG_DFL}
    for number in before:
        signal.signal(number, stop)
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


@contextmanager
def studio(
    home: Path, port: int, *, assistant: bool, say: Callable[[str], None]
) -> Iterator[tuple[subprocess.Popen[bytes], StudioClient]]:
    """A running Studio and its client; it stops with the block."""
    log = home / "logs" / "start.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_bytes(b"")
    for name, command in servers(home, port, assistant=assistant):
        process, client = _launch(command, home, port, log)
        if client is None:
            _stop(process)
            say(f"{name} did not start.")
            continue
        say(f"{name} is ready.")
        record = home / INSTANCE
        record.write_text(json.dumps({"port": port, "pid": process.pid}) + "\n", encoding="utf-8")
        try:
            yield process, client
        finally:
            record.unlink(missing_ok=True)
            _stop(process)
        return
    raise StartError(
        f"Valuation Studio did not start. The reason is at the end of {log}. "
        "If you report it, send that file."
    )


def _wait(client: StudioClient, job: dict[str, Any]) -> None:
    """Follow one background job to its end; its failure is raised with the Studio's reason."""
    while job["status"] in ("queued", "running"):
        time.sleep(0.5)
        job = client.call("GET", f"/api/jobs/{job['id']}")
    if job["status"] != "completed":
        raise StartError(job.get("error") or f"{job['label']}: {job['status']}")


def prepare_demo(client: StudioClient, policies: int, say: Callable[[str], None]) -> str:
    """The demo book with a finished run; what an earlier start left is used again.
    Returns the path of the page to open."""

    def book() -> dict[str, Any] | None:
        listed = client.call("GET", "/api/workspaces")["workspaces"]
        return next((w for w in listed if w["origin"] == f"demo:{PRODUCT}"), None)

    workspace = book()
    if workspace is None:
        say(f"Writing an invented book of {policies:,} term policies.")
        body = {"product": PRODUCT, "count": policies, "name": BOOK}
        _wait(client, client.call("POST", "/api/workspaces/demo", body))
        workspace = book()
    if workspace is None:
        raise StartError("The Studio did not list the demo book it wrote.")
    finished = {
        run["run_file"]
        for run in client.call("GET", "/api/runs")["runs"]
        if run["workspace"] == workspace["id"] and run["status"] == "completed"
    }
    for file, label in RUNS:
        if file in finished:
            continue
        setup = {"workspace": workspace["id"], "run_file": file, "label": label}
        job = client.call("POST", "/api/runs", {"setup": setup})["job"]
        if file == RUNS[0][0]:
            say(
                "Valuing it. The first run on a computer also compiles the formulas, "
                "which takes some seconds more."
            )
            _wait(client, job)
    return "/results"


def _open(url: str) -> bool:
    """Open the address in a browser window. A Linux terminal without a screen, as over SSH, may
    have a text browser only, which would take the terminal over: there the address is enough."""
    screen = ("DISPLAY", "WAYLAND_DISPLAY", "BROWSER")
    if sys.platform == "linux" and not any(os.environ.get(name) for name in screen):
        return False
    return webbrowser.open(url)


def _reason(error: Exception) -> str:
    if isinstance(error, urllib.error.HTTPError):
        try:
            return str(json.loads(error.read())["detail"])
        except (ValueError, KeyError, TypeError):
            pass
    return str(error)


def add_start_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--home",
        type=Path,
        default=Path.home() / "avk-studio",
        help="folder for books, runs and settings (default ~/avk-studio)",
    )
    parser.add_argument("--port", type=int, help=f"port to use (default {PORT}, or a free one)")
    parser.add_argument(
        "--policies", type=int, default=1000, help="policies in the demo book (default 1000)"
    )
    parser.add_argument("--no-demo", action="store_true", help="open the Studio without a demo")
    parser.add_argument("--no-browser", action="store_true", help="only print the address")
    parser.add_argument(
        "--no-assistant", action="store_true", help="leave the assistant out, if it is installed"
    )


def add_agent_arguments(parser: argparse.ArgumentParser, help: str) -> None:
    parser.add_argument("options", nargs=argparse.REMAINDER, help=f"{help}; then --help for more")


def agent_command(args: argparse.Namespace) -> int:
    """`avk connect` and `avk plug` belong to the agent layer, which has what they set up."""
    if importlib.util.find_spec("avk_agents") is None:
        what = "tools for other apps are" if args.command == "connect" else "AI layer is"
        raise StartError(
            f"The {what} in a second package. Install both with:\n"
            f'  uv tool install "actuary-valuation-kit[ui] @ {SOURCE}" '
            f'--with "avk-agents @ {SOURCE}#subdirectory=agentic"'
        )
    package = {"connect": "connect", "plug": "plugs"}[args.command]
    layer = importlib.import_module(f"avk_agents.{package}.cli")
    return int(layer.main(args.options or ["--help"]))


def start_command(args: argparse.Namespace) -> int:
    began = time.monotonic()

    def say(text: str) -> None:
        print(f"[{time.monotonic() - began:4.0f} s] {text}", flush=True)

    def show(client: StudioClient, path: str) -> None:
        opened = not args.no_browser and _open(client.url(path))
        # A browser that a Linux desktop fails to start is reported as opened: name the way out.
        way = "Your browser opens. If it does not, open" if opened else "Open"
        say(f"{way} this address in your browser:")
        print(f"\n    {client.url(path)}\n", flush=True)

    if not 1 <= args.policies <= 200_000:
        raise StartError("--policies takes a number from 1 to 200000.")
    missing = [n for n in ("fastapi", "uvicorn") if importlib.util.find_spec(n) is None]
    if missing:
        raise StartError(f"The screens are not installed with this AVK. Run:  {INSTALL}")
    home: Path = args.home.expanduser().resolve()
    try:
        home.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise StartError(
            f"Cannot write to {home} ({error.strerror}). Choose another folder with --home."
        ) from error
    existing = running(home)
    if existing is not None:
        say("Valuation Studio is already running for this folder.")
        show(existing, "/")
        return 0
    port = free_port(args.port)
    version = importlib.metadata.version("actuary-valuation-kit")
    say(f"AVK {version} is starting on port {port}. Your work is kept in {home}")
    serving = studio(home, port, assistant=not args.no_assistant, say=say)
    with _ends_as_on_ctrl_c(), serving as (process, client):
        path = "/"
        try:
            if not args.no_demo:
                try:
                    path = prepare_demo(client, args.policies, say)
                    say("The demo results are ready.")
                except (AvkError, OSError) as error:
                    say(f"The demo was not prepared: {_reason(error)}")
                    say("The Studio still works: choose a demo or your own book on its first page.")
            show(client, path)
            print("Keep this window open while you work. Ctrl+C stops the Studio.", flush=True)
            process.wait()
        except KeyboardInterrupt:
            say("Stopped. Your work is saved.")
            return 0
    raise StartError(f"Valuation Studio stopped by itself. See {home / 'logs' / 'start.log'}")
