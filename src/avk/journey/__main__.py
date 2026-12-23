"""`python -m avk.journey`"""

import argparse
import sys
from collections.abc import Sequence

from avk.journey.commands import add_journey_actions, journey_command
from avk.runtime.errors import AvkError


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m avk.journey", description=__doc__)
    add_journey_actions(parser)
    try:
        return journey_command(parser.parse_args(arguments))
    except AvkError as error:
        print(f"avk: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
