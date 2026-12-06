"""Supplemental valuation tables reduced from consecutive projection grids."""

from collections.abc import Mapping
from typing import Protocol

import polars as pl

from avk.model.executor import Array


class GridReport(Protocol):
    @property
    def columns(self) -> Mapping[str, str | None]:
        """Grid columns and their bases."""
        ...

    def add(self, grids: Mapping[str, Array]) -> None:
        """Consume a consecutive batch of (path, policy, month) arrays."""
        ...

    def tables(self) -> Mapping[str, pl.DataFrame]:
        """Final tables by file stem."""
        ...
