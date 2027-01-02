"""What a change does to a small part of a finished valuation, for the sliders on its result.

The run's own run file is valued again, as the base and one case, on policies drawn by chance
from the whole list, the same ones each time. The answer is an estimate for the screen: no run
and no result is kept.
"""

import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import polars as pl
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from avk import api
from avk.ui.studio import results
from avk.ui.studio.compose import Setup, compose
from avk.ui.studio.store import Store, read_json, write_json

# A sample this small is valued while a person moves a slider.
MOST_POLICIES = 1000


class Change(BaseModel):
    """One case as a run file holds it: its name and its shocks."""

    model_config = ConfigDict(extra="forbid")
    case: dict[str, Any]


def _sample(store: Store, run_id: str) -> Path:
    """The run file of this run over a few of its policies, made once and kept beside the run.

    `sample.json` is written last and holds, by product, how many policies it took of how many."""
    run = store.run_dir(run_id)
    config, kept = run / "run.json", run / "sample"
    if (kept / "sample.json").is_file():
        return kept
    books = [info for info in api.describe_run(config).inputs if info.name.startswith("policies_")]
    wanted: list[str] = []
    counts: dict[str, tuple[int, int]] = {}
    for info in books:
        frame = api.read_input(config, info.name)
        key = api.identifier_column(frame.columns)
        if key is None or not info.products:
            raise HTTPException(422, f"{info.name} has no column of policy numbers to choose from.")
        most = max(1, MOST_POLICIES // len(books))
        ids = frame[key].cast(pl.String).unique(maintain_order=True)
        taken = ids.sample(min(most, ids.len()), seed=0)  # lists often repeat every few rows
        wanted += taken.to_list()
        counts[info.products[0]] = (taken.len(), ids.len())
    kept.mkdir(exist_ok=True)
    setup = Setup(workspace="", run_file=config.name, policies=wanted)
    compose(store, setup, kept, base=config)
    write_json(kept / "sample.json", counts)
    return kept


def router(store: Store, products: Callable[[], dict[str, Any]]) -> APIRouter:
    routes = APIRouter()
    one = threading.Lock()  # a slider asks often: each answer waits for the one before it

    @routes.post("/api/runs/{run_id}/estimate")
    def estimate(run_id: str, body: Change) -> dict[str, Any]:
        """The headline figures of a sample of this run's policies, without and with one case."""
        meta = store.meta(run_id)
        if meta.status != "completed" or meta.run_type != "Valuation":
            raise HTTPException(409, "Open a completed valuation to try a change on it.")
        with one, tempfile.TemporaryDirectory() as name:
            sample, folder = _sample(store, run_id), Path(name)
            setup = Setup(workspace="", run_file="run.json", settings={"Cases": [body.case]})
            compose(store, setup, folder, base=sample / "run.json")
            api.run(folder / "run.json")
            output = folder / "output"
            files = results.list_outputs(output, products())
            return {
                "headline": results.headline(output, files, products()),
                "policies": read_json(sample / "sample.json", {}),
            }

    return routes
