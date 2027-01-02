"""A single-session ACP peer for subprocess tests."""

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

type Message = dict[str, Any]
type Id = str | int
MODELS = ("small", "large")
MODES = {"id": "mode", "category": "mode", "name": "Mode", "type": "select", "currentValue": "act"}


def send(**fields: Any) -> None:
    data = json.dumps({"jsonrpc": "2.0", **fields}, ensure_ascii=False)
    sys.stdout.buffer.write(data.encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()


def text_of(blocks: list[Message]) -> str:
    return "".join(block["text"] for block in blocks if block["type"] == "text")


def config(model: str) -> Message:
    return {
        "id": "model",
        "category": "model",
        "name": "Model",
        "type": "select",
        "currentValue": model,
        "options": [{"value": value, "name": value} for value in MODELS],
    }


def update(event: str, **fields: Any) -> None:
    send(
        method="session/update",
        params={"sessionId": "s", "update": {"sessionUpdate": event, **fields}},
    )


def chunk(text: str, kind: str = "agent_message_chunk") -> None:
    update(kind, content={"type": "text", "text": text})


def usage(amount: float) -> None:
    update("usage_update", used=10, size=8192, cost={"amount": amount, "currency": "USD"})


def tool(behaviour: str) -> Message:
    call: Message = {"toolCallId": "t", "status": "in_progress"}
    if behaviour in ("ask-execute", "acts-outside"):
        return {**call, "kind": "execute", "title": "echo hello"}
    kind = "read" if behaviour == "reads-inside" else "edit"
    if behaviour != "ask-nowhere":
        cwd = Path.cwd()
        folder = cwd.parent if behaviour in ("ask-outside", "ask-no-reject") else cwd
        call["locations"] = [{"path": str(folder / "example.txt")}]
    return {**call, "kind": kind, "title": f"{kind} example.txt"}


class Agent:
    def __init__(self, behaviour: str, record: Path | None) -> None:
        self.mode = behaviour
        self.record = record
        self.model = "small"
        self.system = "none"
        self.prompt_id: Id | None = None
        self.request_id = 0
        self.deadline: float | None = None
        self.cost = 0
        self.child: subprocess.Popen[bytes] | None = None

    def log(self, message: Message) -> None:
        if self.record:
            with self.record.open("a", encoding="utf-8") as stream:
                print(json.dumps(message), file=stream)

    def handle(self, message: Message) -> None:
        self.log(message)
        mid = message.get("id")
        params = message.get("params", {})
        match message.get("method"):
            case "initialize":
                login = [{"id": "login", "name": "Login"}] if self.mode == "wants-login" else []
                caps: Message = {"systemPrompt": {}} if self.mode == "answer" else {}
                send(
                    id=mid,
                    result={
                        "protocolVersion": 2 if self.mode == "old-version" else 1,
                        "agentCapabilities": {"sessionCapabilities": caps},
                        "authMethods": login,
                    },
                )
            case "session/new":
                if self.mode == "wants-login":
                    send(id=mid, error={"code": -32000, "message": "Authentication required"})
                    return
                system = params.get("systemPrompt") or {}
                blocks = system.get("content", [])
                if system and (
                    self.mode != "answer"
                    or system.get("mode") != "append"
                    or any(b["type"] != "text" for b in blocks)
                ):
                    send(id=mid, error={"code": -32602, "message": "Unsupported system prompt"})
                    return
                self.model = "small"
                self.system = text_of(blocks) or "none"
                result: Message = {"sessionId": "s"}
                if self.mode == "answer":
                    result["configOptions"] = [config(self.model)]
                if self.mode == "modes":  # its models are listed once a mode is chosen
                    options = [{"value": "plan", "name": "Plan"}]
                    result["configOptions"] = [{**MODES, "options": options}]
                send(id=mid, result=result)
            case "session/set_config_option":
                if (
                    self.mode == "answer"
                    and params.get("configId") == "model"
                    and params.get("value") in MODELS
                ):
                    self.model = params["value"]
                    send(id=mid, result={"configOptions": [config(self.model)]})
                elif self.mode == "modes" and params.get("configId") == "mode":
                    self.mode = "answer"
                    send(id=mid, result={"configOptions": [config(self.model)]})
                else:
                    send(id=mid, error={"code": -32602, "message": "Invalid model"})
            case "session/prompt":
                self.prompt_id = message["id"]
                self.prompt(text_of(params.get("prompt", [])))
            case "session/cancel":
                if self.prompt_id is not None:
                    self.finish("cancelled")
            case None:
                if self.prompt_id is not None and mid == f"agent-{self.request_id}":
                    if self.mode == "wants-file":
                        chunk(str(message["error"]["code"]))
                    else:
                        chunk(json.dumps(message["result"]["outcome"]))
                    self.finish()
            case _ if mid is not None:
                send(id=mid, error={"code": -32601, "message": "Method not found"})

    def request(self, method: str, **params: Any) -> None:
        self.request_id += 1
        send(id=f"agent-{self.request_id}", method=method, params={"sessionId": "s", **params})

    def prompt(self, question: str) -> None:
        match self.mode:
            case "silent":
                return
            case "child":
                self.child = subprocess.Popen(
                    [sys.executable, "-c", "import time; time.sleep(120)"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.log({"pid": self.child.pid})
                return
            case "dies":
                print("no memory", file=sys.stderr, flush=True)
                os._exit(3)
            case "fails":
                send(id=self.prompt_id, error={"code": -32603, "message": "Prompt failed"})
                self.prompt_id = None
                return
            case "refuses":
                return self.finish("refusal")
            case "cancels":
                chunk("Partial answer")
                return self.finish("cancelled")
            case "cut":
                chunk("Partial answer")
                return self.finish("max_tokens")
            case "spends":
                self.deadline = time.monotonic() + 0.05
                return
            case "acts-outside":
                update("tool_call", **tool(self.mode))
                self.deadline = time.monotonic() + 1
                return
            case "reads-inside":
                update("tool_call", **tool(self.mode))
                chunk("ok")
            case "wants-file":
                self.request("fs/read_text_file", path=str(Path.cwd() / "example.txt"))
                return
            case mode if mode.startswith("ask-"):
                kinds = ["allow_always", "allow_once"]
                if mode != "ask-no-reject":
                    kinds.append("reject_once")
                self.request(
                    "session/request_permission",
                    toolCall=tool(mode),
                    options=[{"optionId": k, "kind": k, "name": k} for k in kinds],
                )
                return
            case "large":
                chunk("x" * (3 * 1024**2))
            case "json":
                chunk(os.environ["FAKE_ANSWER"])
            case _:
                if self.mode == "noisy":
                    sys.stdout.buffer.write(b"starting\nready\n")
                    sys.stdout.buffer.flush()
                    sys.stderr.buffer.write(b"x" * (200 * 1024))
                    sys.stderr.buffer.flush()
                chunk("Echo: ")
                chunk(question)
                chunk(f" [model={self.model}] [system={self.system}]")
                usage(0.25)
                chunk("private thought", "agent_thought_chunk")
        self.finish()

    def tick(self) -> None:
        if self.mode == "spends":
            self.cost += 1
            usage(self.cost)
            self.deadline = time.monotonic() + 0.05
        else:
            Path("acted").write_text("acted", encoding="utf-8")
            chunk("ok")
            self.finish()

    def stop_child(self) -> None:
        if self.child:
            self.child.kill()
            self.child.wait()
            self.child = None

    def finish(self, reason: str = "end_turn") -> None:
        self.deadline = None
        self.stop_child()
        send(id=self.prompt_id, result={"stopReason": reason})
        self.prompt_id = None


def read_lines(inbox: queue.Queue[bytes]) -> None:
    for line in sys.stdin.buffer:
        inbox.put(line)
    inbox.put(b"")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("behaviour")
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    agent = Agent(args.behaviour, args.record)
    agent.log({"cwd": os.getcwd(), "files": sorted(os.listdir()), "env": sorted(os.environ)})
    # Keep timers and replies serialized while stdin can block on either platform.
    inbox: queue.Queue[bytes] = queue.Queue()
    threading.Thread(target=read_lines, args=(inbox,), daemon=True).start()
    try:
        while True:
            due = agent.deadline
            try:
                line = inbox.get(timeout=None if due is None else max(0, due - time.monotonic()))
            except queue.Empty:
                agent.tick()
                continue
            if not line:
                break
            agent.handle(json.loads(line))
    finally:
        agent.stop_child()


if __name__ == "__main__":
    main()
