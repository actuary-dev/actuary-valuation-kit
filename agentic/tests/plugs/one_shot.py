"""Single-invocation test CLI."""

import json
import os
import sys
import time
from pathlib import Path


def main() -> int:
    behaviour, *arguments = sys.argv[1:]
    echo = "Echo: " + sys.stdin.buffer.read().decode("utf-8")
    match behaviour:
        case "text":
            sys.stdout.buffer.write((echo + "\n").encode("utf-8"))
        case "json" | "json-error":
            failed = behaviour == "json-error"
            print(
                json.dumps(
                    {
                        "result": "limit reached" if failed else os.getenv("FAKE_ANSWER", echo),
                        "total_cost_usd": 0.12,
                        "is_error": failed,
                        "arguments": arguments,
                    }
                )
            )
            return int(failed)
        case "bad-json":
            print("{broken")
        case "fails":
            print("not signed in", file=sys.stderr)
            return 1
        case "silent":
            time.sleep(120)
        case "environment":
            cwd = Path.cwd()
            files = {p.name: p.read_text(encoding="utf-8") for p in cwd.iterdir() if p.is_file()}
            print(json.dumps({"env": sorted(os.environ), "cwd": str(cwd), "files": files}))
        case _:
            raise SystemExit(f"Unknown behaviour {behaviour}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
