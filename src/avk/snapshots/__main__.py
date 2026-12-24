"""`python -m avk.snapshots`"""

import argparse
import sys
from collections.abc import Sequence

from avk.runtime.errors import AvkError
from avk.snapshots.commands import add_snapshot_actions, snapshot_command


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m avk.snapshots", description=__doc__)
    add_snapshot_actions(parser)
    try:
        return snapshot_command(parser.parse_args(arguments))
    except AvkError as error:
        print(f"avk: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
