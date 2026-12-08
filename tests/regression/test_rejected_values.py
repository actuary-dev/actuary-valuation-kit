"""A rejected run-file value must not be repeated in errors or audit files.

A run file can hold connection details. A value that fails validation may be a secret put
in the wrong place, so neither the raised error, the command line nor the audit repeats it.
"""

import hashlib
import json
import subprocess
import sys

import pytest

from avk.api import ConfigError, check, run
from avk.demo.generate import generate

MARKER = "AVK-INVENTED-SECRET-7731"
REJECTED = {
    # An undeclared field: the whole value is rejected.
    "extra-field": {
        "Kind": "postgresql",
        "Host": "db.invalid",
        "Database": "avk",
        "Password": MARKER,
    },
    # A declared field with the wrong type.
    "wrong-type": {"Kind": "postgresql", "Host": "db.invalid", "Database": "avk", "Port": MARKER},
}
COORDINATES = {
    "extra-field": ("Inputs.Connections.warehouse.Password", "Extra inputs are not permitted"),
    "wrong-type": ("Inputs.Connections.warehouse.Port", "valid integer"),
}


def _chain(error: BaseException) -> str:
    texts = []
    seen: BaseException | None = error
    while seen is not None:
        texts.append(f"{type(seen).__name__}: {seen}")
        seen = seen.__cause__ or seen.__context__
    return "\n".join(texts)


@pytest.fixture(params=sorted(REJECTED))
def rejected(request, tmp_path):
    path = generate(tmp_path, "TERM", 8, 209)
    cfg = json.loads(path.read_text())
    cfg["Inputs"]["Connections"] = {"warehouse": REJECTED[request.param]}
    path.write_text(json.dumps(cfg))
    return request.param, path, tmp_path / "output" / "valuation"


def test_rejected_value_is_absent_from_errors_and_audit(rejected):
    kind, path, output = rejected
    location, reason = COORDINATES[kind]
    for entry in (check, run):
        with pytest.raises(ConfigError) as caught:
            entry(path)
        text = _chain(caught.value)
        assert MARKER not in text
        assert location in text and reason in text
    for name in ("error.log", "run_record.json", "run_status.json", "main.log"):
        assert MARKER not in (output / name).read_text(encoding="utf-8"), name
    record = json.loads((output / "run_record.json").read_text())
    assert record["status"] == "failed"
    assert location in record["error"]
    # Nothing from a file that failed validation is recorded as a setting.
    assert record["settings"] == {}
    expected = hashlib.sha256(path.read_bytes()).hexdigest()
    assert record["inputs"][str(path)]["sha256"] == expected


def test_command_line_does_not_print_rejected_value(rejected):
    kind, path, output = rejected
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from avk.cli import main; raise SystemExit(main())",
            "run",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert MARKER not in result.stdout + result.stderr
    assert COORDINATES[kind][0] in result.stderr
    assert MARKER not in (output / "error.log").read_text(encoding="utf-8")


def test_audit_omits_input_of_any_validation_error(tmp_path):
    """A plug-in's own model may not hide its input; the audit files still never repeat it."""
    from pydantic import BaseModel

    class PluginSettings(BaseModel):
        port: int

    def observer(state):
        PluginSettings.model_validate({"port": MARKER})

    path = generate(tmp_path, "TERM", 8, 209)
    with pytest.raises(ValueError):
        run(path, progress=observer)
    output = tmp_path / "output" / "valuation"
    record = json.loads((output / "run_record.json").read_text())
    assert record["status"] == "failed"
    for name in ("error.log", "run_record.json"):
        text = (output / name).read_text(encoding="utf-8")
        assert MARKER not in text, name
        assert "port" in text and "valid integer" in text, name
