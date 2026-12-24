"""The engine build that run ids and run references record (plan gap G11, section 6.1).

`run_id` hashes the engine build, and `RunRef.engine_build` is the SHA-256 of the installed
engine wheel (`catalog.engine_build.EngineBuild`). Building the wheel takes seconds, so the
result is kept in `<home>/engine-build.json`, keyed by a digest of the installed
distribution's RECORD: when the installed engine changes, the key changes and the wheel is
built and verified again.
"""

from __future__ import annotations

import json

from avk_agents.catalog.engine_build import EngineBuild, installed_record
from avk_agents.config import Settings
from avk_agents.schemas.provenance import canonical_json, sha256_hex

CACHE_FILE = "engine-build.json"


def installed_key() -> str:
    return sha256_hex(canonical_json(dict(sorted(installed_record().items()))))


def current_engine_build(settings: Settings) -> EngineBuild:
    """The installed engine's build, from the workspace cache or a verified wheel build."""
    key = installed_key()
    path = settings.home / CACHE_FILE
    if path.is_file():
        cached = json.loads(path.read_text(encoding="utf-8"))
        if cached.get("installed") == key:
            return EngineBuild.model_validate(cached["build"])
    build = EngineBuild.from_checkout(settings.repo_root, settings.home / "wheel")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"installed": key, "build": build.model_dump(mode="json")}, indent=2) + "\n",
        encoding="utf-8",
    )
    return build
