"""The engine build that run ids and run references record (plan gap G11, section 6.1).

`run_id` hashes the engine build, and `RunRef.engine_build` identifies the installed engine
(`catalog.engine_build.EngineBuild`): by the SHA-256 of its wheel in a checkout, and by its
installed files elsewhere. Building the wheel takes seconds, so the result is kept in
`<home>/engine-build.json`, keyed by a digest of the installed distribution's RECORD: when the
installed engine changes, the key changes and the build is identified again.
"""

from __future__ import annotations

import json

from avk_agents.catalog.engine_build import EngineBuild, installed_key
from avk_agents.config import Settings

CACHE_FILE = "engine-build.json"


def current_engine_build(settings: Settings) -> EngineBuild:
    """The installed engine's build, from the workspace cache or worked out now.

    Only an AVK checkout is built: an installed AVK may have been started in any folder."""
    key = installed_key()
    path = settings.home / CACHE_FILE
    if path.is_file():
        cached = json.loads(path.read_text(encoding="utf-8"))
        if cached.get("installed") == key:
            return EngineBuild.model_validate(cached["build"])
    if settings.in_checkout:
        build = EngineBuild.from_checkout(settings.repo_root, settings.home / "wheel")
    else:
        build = EngineBuild.from_installation()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"installed": key, "build": build.model_dump(mode="json")}, indent=2) + "\n",
        encoding="utf-8",
    )
    return build
