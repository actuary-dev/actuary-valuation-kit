"""The build identity names the engine source and versions, and nothing about the machine."""

import getpass
import json
import socket
from pathlib import Path

from avk.runs.build import build_identity, source_digest


def test_digest_follows_content_and_names_but_not_line_endings(tmp_path):
    folder = tmp_path / "package"
    (folder / "inner").mkdir(parents=True)
    (folder / "a.py").write_bytes(b"x = 1\n")
    (folder / "inner" / "b.py").write_bytes(b"y = 2\n")
    first = source_digest(folder)
    assert first == source_digest(folder)
    (folder / "a.py").write_bytes(b"x = 1\r\n")
    (folder / "notes.txt").write_text("not source")
    assert source_digest(folder) == first
    (folder / "a.py").write_bytes(b"x = 2\n")
    assert source_digest(folder) != first
    (folder / "a.py").write_bytes(b"x = 1\n")
    (folder / "a.py").rename(folder / "c.py")
    assert source_digest(folder) != first


def test_identity_is_stable_and_names_no_place():
    identity = build_identity()
    assert identity == build_identity()
    assert identity["build_id"] == f"{identity['version']}+{identity['source_sha256'][:12]}"
    assert {"numpy", "numba", "llvmlite", "polars", "pyarrow", "python"} <= identity.keys()
    text = json.dumps(identity).casefold()
    for private in (getpass.getuser(), socket.gethostname(), str(Path.home())):
        assert private.casefold() not in text
