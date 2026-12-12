"""Record or check release snapshots without running the evaluator (plan §§11 and 14)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from yaml import YAMLError

from avk_agents.evals.release_evidence import (
    RELEASES,
    cut_release,
    release_files,
    validate_snapshot,
)

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    """Cut a checked release attempt or validate recorded attempts (plan §14)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--check", action="store_true", help="validate every recorded snapshot")
    args = parser.parse_args(argv)
    if args.check and (args.version is not None or args.report is not None):
        parser.error("--check takes no version or report")
    if not args.check and (args.version is None or args.report is None):
        parser.error("--version and --report are required to record a release")

    try:
        if args.check:
            paths = release_files(ROOT)
            for path in paths:
                validate_snapshot(ROOT, path)
            print(f"Validated {len(paths)} release snapshots.")
            return 0
        record = cut_release(ROOT, args.version, args.report)
    except (OSError, ValueError, YAMLError) as error:
        print(error, file=sys.stderr)
        return 1

    status = "blocked" if record.blocked else "thresholds unmet"
    if record.meets_thresholds:
        status = "all thresholds met"
    print(f"{RELEASES / (record.version + '.json')} ({status})")
    for name, verdict in record.thresholds.items():
        if verdict.met is not True:
            print(f"  {name}: {'failed' if verdict.met is False else 'unverified'}")
    return 0 if record.meets_thresholds else 1


if __name__ == "__main__":
    sys.exit(main())
