"""Write the agent service's OpenAPI document (WP8; interfaces.md section 7).

    uv run python scripts/export_openapi.py            # writes docs/openapi.json
    uv run python scripts/export_openapi.py --check    # fails when the file is stale

The frontend's TypeScript types (`studio/src/agents/types.ts`) mirror `schemas/service.py`; this
document is what they are checked against. Building the app opens no server and runs nothing.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from avk_agents.config import Settings
from avk_agents.schemas.tools import Principal
from avk_agents.service.app import create_app

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "docs" / "openapi.json"


def document() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as home:
        base = Settings.from_env(home=Path(home))
        settings = Settings(
            home=base.home,
            repo_root=base.repo_root,
            principal=Principal(user_id="openapi", role="viewer"),
            model_provider="offline",
            models=base.models,
        )
        app = create_app(settings, worker=False, static=None)
        spec = app.openapi()
        app.state.wiring.ledger.close()
        return spec


def render(spec: dict[str, Any]) -> str:
    return json.dumps(spec, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    text = render(document())
    if args.check:
        current = args.out.read_text(encoding="utf-8") if args.out.is_file() else ""
        if current != text:
            print(f"{args.out} is stale; run scripts/export_openapi.py", file=sys.stderr)
            return 1
        return 0
    args.out.write_text(text, encoding="utf-8", newline="\n")
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
