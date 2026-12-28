"""Build a product from a description at the command line:
`python -m avk_agents.builder <workspace> <file with the description>`."""

import argparse
import os
import sys
import time
from pathlib import Path

from avk_agents.builder.builds import BuildError, Builds
from avk_agents.plugs.store import BUILDER, Plugs


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m avk_agents.builder", description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("brief", type=Path, help="a text file that describes the product")
    args = parser.parse_args()
    try:
        if not Plugs(args.workspace / "assistant").has("write"):
            os.environ.setdefault(BUILDER, "anthropic")
        builds = Builds(args.workspace)
        build = builds.start(args.brief.read_text(encoding="utf-8"))
        seen = 0
        while True:
            running = builds.state(build).status == "running"
            for event in builds.events(build, seen):
                seen, data = event["id"], event["data"]
                told = data.get("detail") or data.get("note")
                if told:
                    print(f"{data.get('name') or data.get('stage') or 'Written'}: {told}")
            state = builds.state(build)
            if running:
                time.sleep(0.5)
            elif state.status == "waiting":
                for item in state.questions:
                    print(f"\n{item['question']}\n  {item['why']}\n  Usual: {item['usual']}")
                builds.revise(build, input("\nYour answers (Enter for the usual ones): "))
            else:
                break
    except (BuildError, OSError, KeyboardInterrupt) as error:
        print(str(error) or "Stopped.", file=sys.stderr)
        return 2
    if state.status != "ready":
        return 1
    (builds.package(state) / ".build" / "report.md").write_text(state.report, encoding="utf-8")
    print(f"\nReport: {builds.package(state) / '.build' / 'report.md'}")
    label = builds.shown(build)["label"]
    print("\n".join(["", label["headline"], *(f"- {line}" for line in label["lines"])]))
    try:
        if input("\nRead the report. Use this product in your runs? (yes or no) ") == "yes":
            builds.enable(build)
            print(f"{label['headline']}. The product is in use.")
    except (BuildError, EOFError) as error:
        print(error)
    return 0


if __name__ == "__main__":
    sys.exit(main())
