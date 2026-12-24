"""Entry points of the installed packages, found once per process."""

import importlib.metadata
from functools import cache


@cache
def _installed() -> importlib.metadata.EntryPoints:
    return importlib.metadata.entry_points()


def entry_points(*, group: str) -> importlib.metadata.EntryPoints:
    """The entry points of `group`. Finding them opens the metadata of every package."""
    return _installed().select(group=group)
