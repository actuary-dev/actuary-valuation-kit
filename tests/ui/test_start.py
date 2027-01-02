"""`avk start`: port, single instance, fallback, demo preparation and the words it uses."""

import argparse
import json
import signal
import socket
import sys
import urllib.error
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

from avk import start

# A server that answers like a Studio over argv[2], or like something else when argv[2] is "-".
SERVER = """
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({} if sys.argv[2] == "-" else {"home": sys.argv[2]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args): pass
HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
"""


def arguments(*argv: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    start.add_start_arguments(parser)
    return parser.parse_args(argv)


def test_a_busy_port_is_named_and_the_usual_one_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    with socket.socket() as held:
        held.bind((start.HOST, 0))
        held.listen()
        busy = held.getsockname()[1]
        with pytest.raises(start.StartError, match=f"Port {busy} is in use.*Leave out --port"):
            start.free_port(busy)
        monkeypatch.setattr(start, "PORT", busy)
        assert start.free_port(None) not in (0, busy)


def test_the_port_of_a_studio_that_just_stopped_is_free_again() -> None:
    with socket.create_server((start.HOST, 0)) as server:
        port = server.getsockname()[1]
        with socket.create_connection((start.HOST, port)) as visitor:
            server.accept()[0].close()  # the side that closes first keeps the port for a while
            assert visitor.recv(1) == b""
    assert start.free_port(port) == port


def test_a_closed_terminal_or_a_kill_ends_as_ctrl_c_does() -> None:
    before = signal.getsignal(signal.SIGTERM)
    for name in ("SIGTERM", "SIGHUP"):  # Windows has no SIGHUP
        if number := getattr(signal, name, None):
            with pytest.raises(KeyboardInterrupt), start._ends_as_on_ctrl_c():
                signal.raise_signal(number)
    assert signal.getsignal(signal.SIGTERM) == before


def test_a_signal_that_nohup_ignores_stays_ignored() -> None:
    before = signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        with start._ends_as_on_ctrl_c():
            signal.raise_signal(signal.SIGTERM)
            assert signal.getsignal(signal.SIGTERM) == signal.SIG_IGN
    finally:
        signal.signal(signal.SIGTERM, before)


def test_a_terminal_without_a_screen_gets_the_address_only(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(start.webbrowser, "open", lambda url: opened.append(url) is None)
    monkeypatch.setattr(start.sys, "platform", "linux")
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "BROWSER"):
        monkeypatch.delenv(name, raising=False)
    assert not start._open("http://a") and not opened
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert start._open("http://b") and opened == ["http://b"]


def test_a_record_of_a_stopped_studio_is_ignored(tmp_path: Path) -> None:
    assert start.running(tmp_path) is None
    record = {"port": start.free_port(None), "pid": 1}
    (tmp_path / start.INSTANCE).write_text(json.dumps(record), encoding="utf-8")
    assert start.running(tmp_path) is None


def test_the_agent_server_comes_first_only_when_installed_and_wanted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def modules(assistant: bool) -> list[str]:
        return [command[1] for _, command in start.servers(tmp_path, 1, assistant=assistant)]

    monkeypatch.setattr(start.importlib.util, "find_spec", lambda name: None)
    assert modules(True) == ["avk.ui.studio"]
    monkeypatch.setattr(start.importlib.util, "find_spec", lambda name: object())
    assert modules(True) == ["avk_agents.service.cli", "avk.ui.studio"]
    assert modules(False) == ["avk.ui.studio"]


def test_a_server_that_is_no_studio_is_replaced(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def servers(home: Path, port: int, *, assistant: bool) -> Iterator[tuple[str, list[str]]]:
        yield "The first", ["-c", "raise SystemExit('no module')"]
        yield "The second", ["-c", SERVER, str(port), "-"]
        yield "The third", ["-c", SERVER, str(port), str(home)]

    monkeypatch.setattr(start, "servers", servers)
    monkeypatch.setattr(start, "PORT", 0)  # any free one: a Studio of the developer may use 8765
    said: list[str] = []
    port = start.free_port(None)
    with start.studio(tmp_path, port, assistant=True, say=said.append) as (process, client):
        assert client.healthy() and process.poll() is None
        found = start.running(tmp_path)
        assert found is not None and found.base == client.base
    assert said == ["The first did not start.", "The second did not start.", "The third is ready."]
    assert process.poll() is not None
    assert not (tmp_path / start.INSTANCE).exists()
    assert "no module" in (tmp_path / "logs" / "start.log").read_text(encoding="utf-8")


class ScriptedStudio:
    """The Studio's answers, without a server."""

    def __init__(self, *, outcome: str = "completed") -> None:
        self.outcome = outcome
        self.books: list[dict[str, Any]] = []
        self.runs: list[dict[str, Any]] = []

    def call(self, method: str, path: str, body: Any = None) -> Any:
        if (method, path) == ("GET", "/api/workspaces"):
            return {"workspaces": self.books}
        if (method, path) == ("GET", "/api/runs"):
            return {"runs": self.runs}
        if path == "/api/workspaces/demo":
            self.books.append({"id": "w1", "origin": f"demo:{body['product']}"})
        if path == "/api/runs":
            setup = body["setup"]
            self.runs.append(
                {"workspace": "w1", "run_file": setup["run_file"], "status": self.outcome}
            )
        job = {"id": "j1", "label": "Job", "status": "queued", "error": "Not enough disk space."}
        if path.startswith("/api/jobs/"):
            return {**job, "status": self.outcome}
        return {"job": job} if path == "/api/runs" else {**job, "status": "completed"}


def test_the_demo_is_prepared_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(start.time, "sleep", lambda seconds: None)
    client: Any = ScriptedStudio()
    said: list[str] = []
    assert start.prepare_demo(client, 1000, said.append) == "/results"
    assert [run["run_file"] for run in client.runs] == ["valuation.json", "cases.json"]
    assert len(said) == 2
    start.prepare_demo(client, 1000, said.append)
    assert (len(client.books), len(client.runs), len(said)) == (1, 2, 2)


def test_a_failed_demo_run_gives_the_studios_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(start.time, "sleep", lambda seconds: None)
    client: Any = ScriptedStudio(outcome="failed")
    with pytest.raises(start.StartError, match="Not enough disk space"):
        start.prepare_demo(client, 10, lambda text: None)


def test_missing_screens_and_an_unusable_folder_say_what_to_do(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    blocked = tmp_path / "file"
    blocked.write_text("", encoding="utf-8")
    with pytest.raises(start.StartError, match="Choose another folder with --home"):
        start.start_command(arguments("--home", str(blocked)))
    with pytest.raises(start.StartError, match="--policies"):
        start.start_command(arguments("--policies", "0"))
    monkeypatch.setattr(start.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(start.StartError, match="uvx --from"):
        start.start_command(arguments("--home", str(tmp_path)))


def test_the_studio_starts_and_the_address_opens_it(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The real Studio, stopped by Ctrl+C as soon as its address is shown."""
    opened: list[str] = []

    def browser(url: str) -> bool:
        opened.append(url)
        base, key = url.split("/#key=")
        client = start.StudioClient(int(base.rsplit(":", 1)[1]), tmp_path)
        with pytest.raises(urllib.error.HTTPError, match="401"):
            client.call("GET", "/api/health")
        assert client.call("POST", "/api/access", {"key": key}) == {"ok": True}
        assert client.healthy()
        return True

    def interrupted(process: Any, timeout: float | None = None) -> int:
        if timeout is None:
            raise KeyboardInterrupt
        return int(wait(process, timeout))

    wait = start.subprocess.Popen.wait
    monkeypatch.setattr(start, "_open", browser)
    monkeypatch.setattr(start.subprocess.Popen, "wait", interrupted)
    options = ("--home", str(tmp_path), "--no-demo", "--no-assistant")
    assert start.start_command(arguments(*options)) == 0
    text = capsys.readouterr().out
    assert len(opened) == 1 and opened[0] in text
    assert "Ctrl+C stops the Studio" in text and "Your work is saved" in text
    assert sys.executable not in text
    log = (tmp_path / "logs" / "start.log").read_text(encoding="utf-8")
    assert "Valuation Studio" in log and opened[0].split("key=")[1] not in log


@pytest.mark.parametrize("command", ["connect", "plug"])
def test_without_the_agent_layer_its_commands_say_how_to_install_it(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    monkeypatch.setattr(start.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(start.StartError, match="uv tool install .*subdirectory=agentic"):
        start.agent_command(argparse.Namespace(command=command, options=["list"]))
