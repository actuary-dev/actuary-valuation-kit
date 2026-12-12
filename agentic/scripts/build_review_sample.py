"""Build a review workspace of 30 released answers (plan section 11 M1 and section 14).

    uv run python scripts/build_review_sample.py --home PATH                      # demo world
    uv run python scripts/build_review_sample.py --home PATH --target workspace   # demo workspace
    uv run python scripts/build_review_sample.py --home PATH --limit 5

Asks the questions of `evals/datasets/review_sample.yaml` with the offline models, one thread
each, and leaves the released answers in the home's ledger. `world` (the default) uses the
invented demo world and never starts the engine; serve it with `avk-agents serve --world`.
`workspace` needs a demo workspace (`avk-agents demo init`) and runs any compute under
`AVK_AGENTS_ENGINE_LOCK`; serve it with `avk-agents serve`. A reviewer then opens `#/review`.
The script refuses a home that already holds answers. It records no review and no score.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.config import Settings
from avk_agents.evals.driver import requester_settings, world_settings
from avk_agents.evals.review_sample import SampleError, build_sample, sample_examples
from avk_agents.service.cli import ensure_docs_index
from avk_agents.service.demo import MANIFEST
from avk_agents.service.wiring import StaticGateway


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--home", type=Path, required=True, help="the review workspace")
    parser.add_argument("--target", choices=("world", "workspace"), default="world")
    parser.add_argument("--limit", type=int, help="ask only the first N questions")
    args = parser.parse_args(argv)
    chosen = sample_examples()[: args.limit]
    if args.target == "world":
        settings = world_settings(args.home)
        tools = StaticGateway(WorldGateway(DemoWorld()))
        build = build_sample(settings, chosen, target="world", tools=tools, worker=False)
    else:
        settings = requester_settings(Settings.from_env(home=args.home))
        if not (settings.home / MANIFEST).is_file():
            print(f"{settings.home} is not a demo workspace: run `avk-agents demo init`.")
            return 1
        ensure_docs_index(settings)
        build = build_sample(settings, chosen, target="workspace")
    try:
        answers = asyncio.run(build)
    except SampleError as refused:
        print(refused, file=sys.stderr)
        return 1
    for answer in answers:
        print(f"{answer.status:22} {answer.verdict or '-':10} {answer.id}")
    released = sum(1 for answer in answers if answer.answer_id)
    print(f"{released} of {len(answers)} questions released an answer in {settings.home}.")
    return 0 if released == len(answers) else 1


if __name__ == "__main__":
    raise SystemExit(main())
