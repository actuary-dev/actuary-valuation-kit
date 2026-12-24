"""Start Valuation Studio from the Start menu, without a console.

The installed shortcut runs this file with the packaged `pythonw.exe`. It serves the Studio on
this computer only, opens the browser once the Studio answers, and shows a small window with
the address and a Quit button. Standard library and the packaged AVK only.
"""

import argparse
import json
import os
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable, MutableMapping
from pathlib import Path
from typing import Any

TITLE = "AVK Valuation Studio"
HOST = "127.0.0.1"
PORT = 8765
START_LIMIT = 60.0  # seconds to wait for the Studio to answer
KEPT_LOGS = 5
INSTANCE = "studio-instance.json"
STOP = "studio-stop"

# A developer's Python settings must not reach the Studio or the workers it starts.
REMOVED = ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE", "VIRTUAL_ENV")
FIXED = {"PYTHONNOUSERSITE": "1", "PYTHONSAFEPATH": "1", "PYTHONUTF8": "1"}


class StartError(Exception):
    """A reason the Studio did not start, written for the person at the screen."""


def clean_environment(env: MutableMapping[str, str]) -> None:
    for name in REMOVED:
        env.pop(name, None)
    env.update(FIXED)


def home_folder(argument: str | None, env: MutableMapping[str, str]) -> Path:
    chosen = argument or env.get("AVK_STUDIO_HOME")
    return Path(chosen).expanduser().resolve() if chosen else Path.home() / "avk-studio"


def open_log(home: Path) -> Path:
    """A fresh log file; the newest `KEPT_LOGS` files stay."""
    folder = home / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"studio-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.log"
    path.touch()
    for old in sorted(folder.glob("studio-*.log"))[:-KEPT_LOGS]:
        try:
            old.unlink()
        except OSError:  # another Studio may still be writing to it
            continue
    return path


def choose_port(requested: int | None) -> int:
    """The requested port, else the usual one, else any free one."""
    for port in (requested,) if requested else (PORT, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if sys.platform == "win32":  # otherwise a port in use can look free
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind((HOST, port))
            except OSError:
                continue
            return int(probe.getsockname()[1])
    raise StartError(f"Port {requested} is already in use. Choose another port and try again.")


def call(port: int, path: str, timeout: float = 2.0) -> dict[str, Any] | None:
    """A JSON answer from a Studio on this computer, or None."""
    # An office proxy must never see a request for this computer.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://{HOST}:{port}{path}", timeout=timeout) as response:
            data = json.loads(response.read())
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return data if isinstance(data, dict) else None


def running_instance(home: Path) -> int | None:
    """The port of a Studio already serving this home folder; a stale record is ignored."""
    try:
        port = int(json.loads((home / INSTANCE).read_text(encoding="utf-8"))["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    health = call(port, "/api/health")
    if health is None or not health.get("home"):
        return None
    same = os.path.normcase(str(health["home"])) == os.path.normcase(str(home.resolve()))
    return port if same else None


def record_instance(home: Path, port: int) -> Path:
    path = home / INSTANCE
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"port": port, "pid": os.getpid()}) + "\n", encoding="utf-8")
    temporary.replace(path)
    return path


def active_runs(port: int) -> int:
    jobs = (call(port, "/api/jobs") or {}).get("jobs", [])
    return sum(1 for job in jobs if job.get("status") in ("queued", "running"))


class Studio:
    """The Studio's server in a thread of this process."""

    def __init__(self, home: Path, port: int) -> None:
        import uvicorn

        from avk.ui.studio.server import create_app

        self.port = port
        self.url = f"http://{HOST}:{port}/"
        self.error = ""
        config = uvicorn.Config(
            create_app(home), host=HOST, port=port, log_level="warning", use_colors=False
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self._serve, daemon=True)

    def _serve(self) -> None:
        try:
            self.server.run()
        except BaseException as error:  # the window, not this thread, reports it
            traceback.print_exc()
            self.error = f"{type(error).__name__}: {error}"

    def start(self, limit: float = START_LIMIT) -> None:
        self.thread.start()
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            if call(self.port, "/api/health") is not None:
                return
            if not self.thread.is_alive():
                break
            time.sleep(0.2)
        raise StartError(self.error or f"The Studio did not answer within {limit:.0f} seconds.")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(10)


def message(text: str, *, window: bool) -> None:
    if window and sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x10)  # an error icon and OK
    else:
        print(text, file=sys.stderr, flush=True)


def wait_for_stop(home: Path, studio: Studio) -> None:
    """Serve without a window until `studio-stop` appears in the home folder."""
    signal = home / STOP
    try:
        while studio.thread.is_alive() and not signal.exists():
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    signal.unlink(missing_ok=True)


def show_window(home: Path, studio: Studio) -> None:
    import tkinter as tk
    from tkinter import messagebox, ttk

    root = tk.Tk()
    root.title(TITLE)
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=20)
    frame.grid()
    ttk.Label(frame, text=f"{TITLE} is running", font=("Segoe UI", 13, "bold")).grid(
        row=0, column=0, columnspan=3, sticky="w"
    )
    for row, text in ((1, f"Address: {studio.url}"), (2, f"Your work is kept in: {home}")):
        ttk.Label(frame, text=text, wraplength=460).grid(
            row=row, column=0, columnspan=3, sticky="w", pady=(8, 0)
        )
    ttk.Label(
        frame, text="Closing the browser tab leaves the Studio running. Quit stops it."
    ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 16))

    def leave() -> None:
        count = active_runs(studio.port)
        if count:
            subject = "1 run is" if count == 1 else f"{count} runs are"
            if not messagebox.askyesno(
                TITLE, f"{subject} still working. Quit and stop the work?", default="no"
            ):
                return
        root.destroy()

    def watch() -> None:
        if studio.thread.is_alive():
            root.after(1000, watch)
        else:
            messagebox.showerror(TITLE, studio.error or "The Studio stopped.")
            root.destroy()

    buttons: tuple[tuple[str, Callable[[], object]], ...] = (
        ("Open in browser", lambda: webbrowser.open(studio.url)),
        ("Open folder", lambda: os.startfile(home)),
        ("Quit", leave),
    )
    for column, (text, command) in enumerate(buttons):
        ttk.Button(frame, text=text, command=command).grid(row=4, column=column, padx=(0, 8))
    root.protocol("WM_DELETE_WINDOW", leave)
    root.after(1000, watch)
    root.mainloop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument("--home", help="folder for workspaces, runs and workbooks")
    parser.add_argument("--port", type=int)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--no-window", action="store_true", help=f"serve until {STOP} appears in the home folder"
    )
    args = parser.parse_args(argv)
    window = not args.no_window
    clean_environment(os.environ)
    home = home_folder(args.home, os.environ)
    log: Path | None = None
    studio: Studio | None = None
    instance: Path | None = None
    try:
        home.mkdir(parents=True, exist_ok=True)
        existing = running_instance(home)
        if existing is not None:
            if not args.no_browser:
                webbrowser.open(f"http://{HOST}:{existing}/")
            return 0
        log = open_log(home)
        if sys.stdout is None or sys.stderr is None:  # pythonw.exe has no console
            sys.stdout = sys.stderr = log.open("a", encoding="utf-8", buffering=1)
        os.chdir(home)
        (home / STOP).unlink(missing_ok=True)
        studio = Studio(home, choose_port(args.port))
        studio.start()
        instance = record_instance(home, studio.port)
        if not args.no_browser:
            webbrowser.open(studio.url)
        if window:
            show_window(home, studio)
        else:
            print(studio.url, flush=True)
            wait_for_stop(home, studio)
        return 0
    except Exception as error:
        detail = str(error) if isinstance(error, StartError) else f"{type(error).__name__}: {error}"
        if log is not None and not isinstance(error, StartError):
            with log.open("a", encoding="utf-8") as stream:
                traceback.print_exc(file=stream)
        place = f"\n\nDetails are in {log}" if log is not None else ""
        message(f"{TITLE} could not start.\n\n{detail}{place}", window=window)
        return 1
    finally:
        if instance is not None:
            instance.unlink(missing_ok=True)
        if studio is not None:
            studio.stop()


if __name__ == "__main__":
    raise SystemExit(main())
