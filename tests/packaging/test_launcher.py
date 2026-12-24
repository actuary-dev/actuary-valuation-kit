"""The packaged launcher: environment, home folder, logs, port and single instance."""

import importlib.machinery
import importlib.util
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

LAUNCHER = Path(__file__).resolve().parents[2] / "packaging" / "windows" / "launcher.pyw"


@pytest.fixture(scope="module")
def launcher() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("avk_launcher", str(LAUNCHER))
    spec = importlib.util.spec_from_loader("avk_launcher", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_developer_settings_do_not_reach_the_studio(launcher: ModuleType) -> None:
    env = {"PYTHONPATH": "x", "PYTHONHOME": "y", "VIRTUAL_ENV": "z", "PATH": "kept"}
    launcher.clean_environment(env)
    assert env == {
        "PATH": "kept",
        "PYTHONNOUSERSITE": "1",
        "PYTHONSAFEPATH": "1",
        "PYTHONUTF8": "1",
    }


def test_home_comes_from_the_argument_then_the_environment(
    launcher: ModuleType, tmp_path: Path
) -> None:
    env = {"AVK_STUDIO_HOME": str(tmp_path / "env")}
    assert launcher.home_folder(str(tmp_path / "arg"), env) == tmp_path / "arg"
    assert launcher.home_folder(None, env) == tmp_path / "env"
    assert launcher.home_folder(None, {}) == Path.home() / "avk-studio"


def test_only_the_newest_logs_stay(launcher: ModuleType, tmp_path: Path) -> None:
    folder = tmp_path / "logs"
    folder.mkdir()
    for number in range(8):
        (folder / f"studio-20200101-00000{number}-1.log").touch()
    kept = launcher.open_log(tmp_path)
    names = sorted(path.name for path in folder.iterdir())
    assert len(names) == launcher.KEPT_LOGS and names[-1] == kept.name


def test_a_port_in_use_is_avoided_or_reported(
    launcher: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        monkeypatch.setattr(launcher, "PORT", port)
        assert launcher.choose_port(None) != port
        with pytest.raises(launcher.StartError, match=str(port)):
            launcher.choose_port(port)


def test_a_stale_or_foreign_instance_is_ignored(
    launcher: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert launcher.running_instance(tmp_path) is None
    (tmp_path / launcher.INSTANCE).write_text("not json", encoding="utf-8")
    assert launcher.running_instance(tmp_path) is None
    launcher.record_instance(tmp_path, 4321)
    monkeypatch.setattr(launcher, "call", lambda port, path: None)
    assert launcher.running_instance(tmp_path) is None
    monkeypatch.setattr(launcher, "call", lambda port, path: {"home": str(tmp_path / "other")})
    assert launcher.running_instance(tmp_path) is None
    monkeypatch.setattr(launcher, "call", lambda port, path: {"home": str(tmp_path)})
    assert launcher.running_instance(tmp_path) == 4321


def test_the_studio_starts_without_a_console_and_stops_on_request(tmp_path: Path) -> None:
    """The real launcher in its own process, from a folder with a space and an accent."""
    home = tmp_path / "Étude actuarielle"
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    python = pythonw if pythonw.is_file() else Path(sys.executable)
    env = {**os.environ, "PYTHONPATH": str(tmp_path / "developer")}
    process = subprocess.Popen(
        [str(python), str(LAUNCHER), "--home", str(home), "--no-window", "--no-browser"], env=env
    )
    try:
        record = home / "studio-instance.json"
        deadline = time.monotonic() + 60
        while not record.is_file():
            assert process.poll() is None and time.monotonic() < deadline, _logs(home)
            time.sleep(0.2)
        assert json.loads(record.read_text(encoding="utf-8"))["pid"]
        # A second start finds the first and ends at once.
        second = subprocess.run(
            [str(python), str(LAUNCHER), "--home", str(home), "--no-window", "--no-browser"],
            timeout=60,
            env=env,
        )
        assert second.returncode == 0 and process.poll() is None
        (home / "studio-stop").touch()
        assert process.wait(30) == 0, _logs(home)
        assert not record.exists()
    finally:
        if process.poll() is None:
            process.kill()


def _logs(home: Path) -> str:
    return "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in sorted((home / "logs").glob("*.log"))
    )
