"""Write confirmed reviewer failures as draft evaluation examples (plan section 14).

    uv run python scripts/export_review_examples.py --home PATH   # <home>/review-examples.yaml
    uv run python scripts/export_review_examples.py --home PATH --out FILE [--target world]

An answer whose current review is a rejection is a confirmed failure. Each becomes an example in
the format of `evals/datasets/golden.yaml`, with what its failure category implies and the
reviewer's note as comments. Review and complete the file, then copy examples into a dataset by
hand; this script never writes into `evals/datasets/`. The target defaults to `workspace` for a
demo workspace (`avk-agents demo init`) and `world` otherwise. Stop `avk-agents serve` for the
home first.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from avk_agents.config import Settings
from avk_agents.evals.datasets import DATASETS, Target
from avk_agents.evals.review_examples import failure_examples
from avk_agents.governance.reviews import WorkspaceBusy, workspace_records
from avk_agents.service.demo import MANIFEST


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--home", type=Path, required=True, help="the review workspace")
    parser.add_argument("--out", type=Path, help="default: <home>/review-examples.yaml")
    parser.add_argument("--target", choices=("world", "workspace"))
    args = parser.parse_args(argv)
    settings = Settings.from_env(home=args.home)
    out: Path = (args.out or settings.home / "review-examples.yaml").resolve()
    if DATASETS.resolve() in out.parents:
        print("Write the draft outside evals/datasets/ and copy examples by hand.", file=sys.stderr)
        return 1
    demo = (settings.home / MANIFEST).is_file()
    target: Target = args.target or ("workspace" if demo else "world")
    try:
        reviews, answers = workspace_records(settings)
    except WorkspaceBusy as busy:
        print(busy, file=sys.stderr)
        return 1
    text, count = failure_examples(reviews, answers, target=target)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\n")
    print(f"{out}: {count} confirmed failures as draft {target} examples.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
