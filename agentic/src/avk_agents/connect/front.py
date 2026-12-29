"""`avk-mcp` as a client starts it. The server needs seconds to load, and a client waits about one
for a server it does not know. So the first questions, which tools there are above all, are answered
from `answers.json` while the server loads in the same process. `scripts/write_mcp_answers.py`
writes that file from the server's own answers. Only the standard library is imported here."""

import io
import json
import os
import sys
import threading
import traceback
from pathlib import Path
from queue import Queue, ShutDown
from time import monotonic
from typing import Any, TypeIs

from avk_agents.source import is_avk_source, source_root

from .streams import LineOutput, QueuedInput, stdin_lines

ANSWERS = Path(__file__).with_name("answers.json")
FIRST_ANSWER = 1.0  # seconds that the import of the server waits for the question about the tools


def with_docs() -> bool:
    """Whether the tools that search the documentation are listed: AVK runs from a git checkout of
    its own source, as in `Settings.in_checkout`."""
    chosen = os.environ.get("AVK_AGENTS_REPO")
    root = Path(chosen).resolve() if chosen else source_root()
    if root is None:
        folder = Path.cwd()
        root = next((p for p in (folder, *folder.parents) if (p / ".git").exists()), None)
    return root is not None and is_avk_source(root) and (root / ".git").exists()


def held_answers(argv: list[str]) -> tuple[list[str], dict[str, Any]]:
    """The protocol versions that the server speaks, and its answer to each first question.

    An answer is a result or an error: the server does not know `server/discover`, which clients of
    a newer protocol ask before `initialize`, and they go on only when they are told so."""
    held = json.loads(ANSWERS.read_bytes())
    everything = any(arg.startswith("--a") and "--all-tools".startswith(arg) for arg in argv)
    kind = ("all" if everything else "everyday") + ("-docs" if with_docs() else "")
    answers = held["variants"][kind]
    tools = answers["tools/list"]["result"]
    tools["tools"] = [held["tools"][name] for name in tools["tools"]]
    return held["protocol_versions"], answers


def message(line: bytes) -> dict[str, Any]:
    try:
        value = json.loads(line)
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def is_id(value: object) -> TypeIs[int | str]:
    return type(value) in (int, str)


class Front:
    """Between the client and the server: every request gets one answer, from one of the two."""

    def __init__(self, stdin: Any, stdout: Any, argv: list[str]) -> None:
        self.stdin, self.stdout, self.argv = stdin, stdout, argv
        self.versions, self.answers = held_answers(argv)
        self.pending: Queue[tuple[bytes, bool]] = Queue()  # lines, and whether they are answered
        self.answered: set[int | str] = set()  # the server will answer these too: left out
        self.server_speaks = False
        self.listed = threading.Event()
        self.lock = threading.Lock()

    def send(self, line: bytes) -> None:
        self.stdout.buffer.write(line)
        self.stdout.buffer.flush()

    def reply(self, ident: int | str, **told: Any) -> None:
        self.send(json.dumps({"jsonrpc": "2.0", "id": ident, **told}).encode() + b"\n")

    def read(self) -> None:
        """Take every line of the client, in a thread of its own."""
        try:
            for line in stdin_lines(self.stdin.buffer, lambda: not self.server_speaks):
                with self.lock:
                    if self.server_speaks or not self.answer(line):
                        self.pending.put((line, False))
        finally:
            self.pending.shutdown()
            self.listed.set()

    def answer(self, line: bytes) -> bool:
        """Answer a first question from the file. The server must still see `initialize`."""
        asked = message(line)
        ident, method, params = asked.get("id"), asked.get("method"), asked.get("params") or {}
        if not is_id(ident) or not isinstance(method, str) or method not in self.answers:
            return False
        if not isinstance(params, dict) or "cursor" in params:
            return False
        told = self.answers[method]
        if method == "initialize":
            if params.get("protocolVersion") in self.versions:
                version = {"protocolVersion": params["protocolVersion"]}
                told = {"result": told["result"] | version}
            self.answered.add(ident)
            self.pending.put((line, True))
        self.reply(ident, **told)
        if method == "tools/list":
            self.listed.set()
        return True

    def forward(self, lines: list[bytes]) -> None:
        """Pass on what the server writes, without a second answer to `initialize`."""
        with self.lock:
            for line in lines:
                self.server_speaks = True
                told = message(line) if self.answered else {}
                if "method" not in told and is_id(told.get("id")) and told["id"] in self.answered:
                    self.answered.remove(told["id"])
                else:
                    self.send(line + b"\n")

    def serve(self) -> int:
        started = monotonic()
        threading.Thread(target=self.read, daemon=True).start()
        self.listed.wait(max(0.0, FIRST_ANSWER - (monotonic() - started)))
        try:
            from . import server

            sys.stdin = io.TextIOWrapper(io.BufferedReader(QueuedInput(self.pending)), "utf-8")
            sys.stdout = io.TextIOWrapper(io.BufferedWriter(LineOutput(self.forward)), "utf-8")
            return server.main(self.argv)
        except (SystemExit, Exception) as error:
            told = error.code if isinstance(error, SystemExit) else f"AVK could not start: {error}"
            with self.lock:
                if self.server_speaks or not isinstance(told, str):
                    raise
                self.server_speaks = True  # nothing is answered from the file any more
            if isinstance(error, SystemExit):
                print(told, file=sys.stderr)
            else:
                traceback.print_exc()
            return self.refuse(told)
        finally:
            sys.stdin, sys.stdout = self.stdin, self.stdout

    def refuse(self, why: str) -> int:
        """The server could not start: every request is told why, until the client leaves."""
        while True:
            try:
                line, answered = self.pending.get()
            except ShutDown:
                return 1
            asked = message(line)
            if answered or not is_id(asked.get("id")) or "method" not in asked:
                continue
            if asked["method"] == "tools/call":
                text = {"type": "text", "text": why}
                self.reply(asked["id"], result={"isError": True, "content": [text]})
            else:
                self.reply(asked["id"], error={"code": -32603, "message": why})


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if any(arg in ("-h", "--help", "http") or arg.endswith("=http") for arg in argv):
        from . import server

        return server.main(argv)
    return Front(sys.stdin, sys.stdout, argv).serve()


if __name__ == "__main__":
    raise SystemExit(main())
