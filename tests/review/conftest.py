"""Two small finished runs of one invented Term book, made once for all pack tests."""

import json
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from avk.demo.generate import generate
from avk.runs.registry import run


@pytest.fixture(scope="session")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Path, Path]]:
    """Run A holds policies 1 to 12; run B policies 3 to 14 on higher lapse rates."""
    root = tmp_path_factory.mktemp("review")
    run_file = generate(root / "book", "TERM", 14, 3)
    book = run_file.parent
    policies = (book / "policies.csv").read_text(encoding="utf-8").splitlines()
    settings = json.loads(run_file.read_text(encoding="utf-8"))
    tables = settings["Inputs"]["Replace"]
    lapses = pl.read_csv(tables["lapse_rates_term"]["Path"], infer_schema_length=None)
    numeric = [c for c in lapses.columns if lapses[c].dtype == pl.Float64]
    changed = book / "higher lapses.csv"
    lapses.with_columns(pl.col(numeric) * 1.1).write_csv(changed)
    made = []
    for name, rows, lapse in (
        ("a", policies[1:13], tables["lapse_rates_term"]["Path"]),
        ("b", policies[3:15], str(changed)),
    ):
        path = book / f"policies {name}.csv"
        path.write_text("\n".join([policies[0], *rows]) + "\n", encoding="utf-8")
        tables["policies_term"]["Path"] = str(path)
        tables["lapse_rates_term"]["Path"] = lapse
        settings["Output_path"] = str(root / name / "output")
        chosen = book / f"run {name}.json"
        chosen.write_text(json.dumps(settings), encoding="utf-8")
        run(chosen)
        made.append(root / name)
    yield made[0], made[1]


@pytest.fixture
def written_run(tmp_path: Path) -> Callable[..., Path]:
    """A run folder written by hand: no engine, only the files a pack reads."""

    def make(
        name: str,
        aggregate: dict[str, list[Any]],
        seriatim: dict[str, list[Any]] | None = None,
        **record: Any,
    ) -> Path:
        folder = tmp_path / name
        folder.mkdir()
        facts = {
            "status": "completed",
            "settings": {
                "Run_Type": "Valuation",
                "Valuation_Date": "2025-12-31",
                "Projection_Term": 1,
                "Products_to_run": ["TERM"],
            },
            "cases": ["Base"],
            "engine_version": "0.1.0",
            "kernel_identities": {"TERM": "ab" * 32},
            "inputs": {},
            "product_summaries": ["TERM: 3 policies; invented"],
            "started_at": "2025-12-31T10:00:00+00:00",
            "finished_at": "2025-12-31T10:01:00+00:00",
        }
        (folder / "run_record.json").write_text(json.dumps(facts | record), encoding="utf-8")
        pl.DataFrame(aggregate).write_csv(folder / "TERM_Base_aggregate_output.csv")
        if seriatim is not None:
            pl.DataFrame(seriatim).write_csv(folder / "TERM_Base_seriatim_output.csv")
        return folder

    return make


@pytest.fixture
def copied(runs: tuple[Path, Path], tmp_path: Path) -> Callable[[int], Path]:
    """A private copy of one run folder, to change."""

    def copy(which: int) -> Path:
        return Path(shutil.copytree(runs[which], tmp_path / f"copy {which}"))

    return copy
