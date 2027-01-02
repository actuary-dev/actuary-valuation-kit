"""The finished valuations of the Studio, as the agents read them.

The agents answer only from runs that cannot change, so each finished run is copied once into
their own store, with its inputs, and checked against its own record. The Studio's folder is only
read, and nothing is copied before the agents are used for the first time. A run that the agents
cannot use is named with the reason, and a run that is deleted in the Studio leaves their store
too.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from pathlib import Path
from typing import Any, get_args

from avk import api
from avk.ui.studio.store import RunMeta, Store, read_json, write_json

from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.ingest import IngestError, ingest_run
from avk_agents.catalog.run_store import RunStore, RunStoreError
from avk_agents.config import Settings
from avk_agents.jobs.engine_identity import current_engine_build
from avk_agents.schemas.provenance import RunType
from avk_agents.schemas.service import StudioRun, StudioRuns

log = logging.getLogger(__name__)
LARGEST = 500_000_000  # bytes of results; the agents keep a second copy of them
EVERY = 5.0  # seconds: a run is copied before somebody edits its inputs
PATIENCE = 20.0  # seconds a screen waits for a long history of runs


class FinishedRuns:
    def __init__(self, settings: Settings, studio_home: Path) -> None:
        self.settings, self.studio = settings, Store(studio_home)
        self.index = settings.home / "studio-runs.json"  # the Studio's run: the agents' run
        self.left: dict[str, StudioRun] = {}
        self._reading: asyncio.Task[None] | None = None

    async def watch(self) -> None:
        """Keep up with the Studio, for a person who uses the agents or has used them before."""
        while True:
            if self._reading or self.index.is_file():
                await self.refresh()
            await asyncio.sleep(EVERY)

    async def refresh(self) -> StudioRuns:
        """Read what is new, the newest first. A long history goes on behind the answer."""
        if self._reading is None or self._reading.done():
            self._reading = asyncio.create_task(asyncio.to_thread(self.read))
        await asyncio.wait({self._reading}, timeout=PATIENCE)
        newest = sorted(self.left.items(), reverse=True)
        return StudioRuns(
            left_out=tuple(run for _, run in newest), reading=not self._reading.done()
        )

    def read(self) -> None:
        try:
            there = {path.name for path in (self.studio.home / "runs").iterdir()}
            copied: dict[str, str] = read_json(self.index, {})
            for gone in copied.keys() - there:
                run_id = copied.pop(gone)
                if run_id not in copied.values():
                    self._forget(run_id)
                write_json(self.index, copied)
            self.left = {key: run for key, run in self.left.items() if key in there}
            for key in sorted(there - copied.keys() - self.left.keys(), reverse=True):
                try:
                    meta = self.studio.meta(key)
                except (KeyError, TypeError):
                    continue
                if meta.status != "completed":
                    continue
                try:
                    copied[key] = self._copy(meta)
                    write_json(self.index, copied)
                except Exception as error:  # the other runs are still read
                    log.info("The agents leave out the run %s: %s", key, error)
                    self.left[key] = StudioRun(name=meta.label, reason=reason(error))
        except OSError:
            log.exception("The runs of the Studio could not be read")

    def _copy(self, meta: RunMeta) -> str:
        output = self.studio.run_dir(meta.id) / "output"
        if len(meta.products) != 1:
            raise LeftOut(
                "It values several products together. Run one product alone to use it here."
            )
        if meta.run_type not in get_args(RunType):
            raise LeftOut("The agents do not read this kind of run yet.")
        if sum(path.stat().st_size for path in output.rglob("*") if path.is_file()) > LARGEST:
            raise LeftOut("Its results are larger than 500 MB, too large to copy.")
        record = json.loads((output / "run_record.json").read_bytes())
        return ingest_run(
            RunStore(self.settings.runstore),
            output,
            self._engine(record),
            purpose=meta.label,
            # Two runs of one book can be compared with each other.
            template_lineage=f"studio-{meta.workspace}-{meta.products[0]}",
        ).run_id

    def _engine(self, record: dict[str, Any]) -> EngineBuild:
        """The build that made the run: an answer cites the methodology of that build alone."""
        source = (record.get("build") or {}).get("source_sha256")
        if source != api.capability_manifest(())["build"]["source_sha256"]:
            raise LeftOut("Another version of AVK made it. Run it again to use it here.")
        return current_engine_build(self.settings)

    def _forget(self, run_id: str) -> None:
        """Remove the copy of a run, and the inputs that no other run holds."""
        store = RunStore(self.settings.runstore)
        if not store.exists(run_id):
            return

        def folders(key: str) -> set[Path]:
            return {(store.root / i.path).parent for i in getattr(store.ref(key), "inputs", ())}

        mine = folders(run_id)
        Catalog(store).forget(run_id)
        (store.run_dir(run_id) / "run_ref.json").unlink()
        for folder in mine.difference(*map(folders, store.run_ids())) | {store.run_dir(run_id)}:
            shutil.rmtree(folder, ignore_errors=True)


class LeftOut(Exception):
    """Why the agents do not read a run, in one sentence for the person who made it."""


def reason(error: Exception) -> str:
    if isinstance(error, LeftOut):
        return str(error)
    if isinstance(error, (IngestError, RunStoreError)) and " no longer" in str(error):
        name = str(error).removeprefix("input ").partition(" no longer")[0].removesuffix(" is")
        return f"Its input {name} has changed since. Run it again to use it here."
    return "The agents cannot read its results yet."
