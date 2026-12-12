"""Export a workspace's reviews for the milestone evidence (plan sections 11 M1 and 14).

    uv run python scripts/export_reviews.py --home PATH                 # evals/reports/reviews.json
    uv run python scripts/export_reviews.py --home PATH --out FILE

Writes the released answers' digests and every review with pseudonymised reviewer and
requester ids, verdict, rubric scores, failure category and answer digest; no comment text and
no question. `scripts/evidence_report.py` reads the file for the reviewer sign-off and
narrative quality rows. Stop `avk-agents serve` for the home first: DuckDB lets one process
write a file.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from avk_agents.config import Settings
from avk_agents.evals.review_evidence import REVIEWS, export_reviews, summarise
from avk_agents.governance.reviews import WorkspaceBusy, pseudonym, workspace_records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--home", type=Path, required=True, help="the review workspace")
    parser.add_argument("--out", type=Path, default=REVIEWS)
    args = parser.parse_args(argv)
    settings = Settings.from_env(home=args.home)
    try:
        reviews, answers = workspace_records(settings)
    except WorkspaceBusy as busy:
        print(busy, file=sys.stderr)
        return 1
    payload = export_reviews(reviews, answers, lambda user: pseudonym(user, settings))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    args.out.write_text(text, encoding="utf-8", newline="\n")
    found = summarise(payload)
    print(
        f"{args.out}: {found.records} reviews of {found.answers} released answers; "
        f"{found.signed_off} signed off, {found.scored} scored."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
