"""Compare the nightly model evaluation with release evidence (plan §14 and §15 R11)."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from typing import get_args

from avk_agents.config import ModelProvider, Settings
from avk_agents.evals.experiments import Experiment, ExperimentStore
from avk_agents.evals.release_evidence import read_snapshot, release_files
from avk_agents.schemas.experiments import ExperimentDetail, ExperimentSpec, ExperimentTarget

ROOT = Path(__file__).resolve().parents[1]


def _run(settings: Settings, spec: ExperimentSpec) -> tuple[Experiment, ExperimentDetail]:
    snapshots = release_files(ROOT)
    release = read_snapshot(snapshots[-1]) if snapshots else None
    store = ExperimentStore(settings)
    experiment = store.prepare(
        spec, {}, allow_engine=True, live_model=settings.model_provider != "offline"
    )
    return experiment, store.run(experiment, release=release)


def main(argv: list[str] | None = None) -> int:
    """Run the configured provider. An explicit offline override runs the fake provider."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path)
    parser.add_argument("--model-provider", choices=get_args(ModelProvider))
    targets = get_args(ExperimentTarget)
    parser.add_argument(
        "--target", action="append", choices=targets, help="repeat to select targets"
    )
    args = parser.parse_args(argv)

    level = logging.root.manager.disable
    try:
        # Provider errors and dependency diagnostics can include credentials. Emit fixed status
        # messages from the CLI while the experiment runner persists its structured reports.
        logging.disable(sys.maxsize)
        with open(os.devnull, "w", encoding="utf-8") as sink:
            with redirect_stdout(sink), redirect_stderr(sink):
                settings = Settings.from_env(home=args.home)
                provider: ModelProvider = args.model_provider or settings.model_provider
                skip = args.model_provider != "offline" and (
                    provider == "offline" or not os.environ.get("ANTHROPIC_API_KEY", "").strip()
                )
                if not skip:
                    spec = ExperimentSpec(
                        name="Nightly evaluation",
                        overrides=(),
                        targets=tuple(args.target or targets),
                    )
                    experiment, detail = _run(replace(settings, model_provider=provider), spec)
    except Exception:
        print("nightly experiment failed", file=sys.stderr)
        return 2
    finally:
        logging.disable(level)
    if skip:
        print("skipped: model provider credentials not set")
        return 0
    if detail.pairwise is None:
        print("nightly experiment failed", file=sys.stderr)
        return 2
    print(f"nightly pairwise report: experiments/{experiment.directory.name}/pairwise.json")
    return 0 if detail.pairwise.no_regression else 1


if __name__ == "__main__":
    sys.exit(main())
