"""One demo book run from another working directory through JSON, YAML and migrated run
files: the settings are equal and the ordered output files are byte-identical."""

import json
import os
from pathlib import Path

import pytest
import yaml

from avk.api import migrate_run_file, run, run_file_settings
from avk.demo.generate import generate
from avk.testing.demo import MODES

AUDIT = {"run_record.json", "run_status.json", "main.log", "error.log"}


def relative(value, folder):
    if isinstance(value, dict):
        return {key: relative(item, folder) for key, item in value.items()}
    if isinstance(value, list):
        return [relative(item, folder) for item in value]
    if isinstance(value, str) and value.startswith(str(folder)):
        return Path(os.path.relpath(value, folder)).as_posix()
    return value


@pytest.fixture(scope="module")
def run_files(tmp_path_factory):
    """Per mode: the book's JSON file, a YAML copy beside it and both migrated to version 2
    in another folder. Inputs are relative to the book; outputs relative to the root."""
    home = tmp_path_factory.mktemp("parity")
    book = home / "book"
    book.mkdir()
    generate(book, "TERM", 64, 209)
    files = {}
    for mode in MODES:
        data = relative(json.loads((book / f"{mode}.json").read_text(encoding="utf-8")), book)
        data["Output_path"] = f"output/{mode}"
        (book / f"{mode}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        (book / f"{mode}.yaml").write_text(
            "# The same run as YAML\n" + yaml.safe_dump(data, sort_keys=False), encoding="utf-8"
        )
        files[mode] = {"json": book / f"{mode}.json", "yaml": book / f"{mode}.yaml"}
        for suffix in ("json", "yaml"):
            target = home / "migrated" / f"{mode}.{suffix}"
            assert migrate_run_file(files[mode][suffix], target).rebased
            files[mode][f"v2-{suffix}"] = target
    return home, files


@pytest.mark.parametrize("mode", MODES)
def test_json_yaml_and_migrated_files_give_identical_outputs(run_files, monkeypatch, mode):
    home, files = run_files
    working = home / "elsewhere"
    working.mkdir(exist_ok=True)
    monkeypatch.chdir(working)
    settings = {label: run_file_settings(path) for label, path in files[mode].items()}
    assert all(value == settings["json"] for value in settings.values())
    outputs = {}
    for label, path in files[mode].items():
        root = home / "roots" / label
        run(path, root=root)
        folder = root / "output" / mode
        outputs[label] = {
            item.relative_to(folder).as_posix(): item.read_bytes()
            for item in sorted(folder.rglob("*"))
            if item.is_file() and item.name not in AUDIT
        }
    assert outputs["json"]
    for label, files_written in outputs.items():
        assert files_written.keys() == outputs["json"].keys(), label
        for name, content in files_written.items():
            assert content == outputs["json"][name], f"{label}: {name}"
    # Output_path resolves against the root, never the run file's folder.
    assert not (home / "book" / "output").exists() and not (working / "output").exists()
