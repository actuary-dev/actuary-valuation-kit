"""Hooks that let one Valuation be split into shards and recombined.

A sharded run goes through the ordinary Valuation: the same input gate, kernel, output
request and writers. While a `Partition` is active (`partitioned`), the Valuation hands it
each product's `ProductLayout` and a block-range projector before it writes anything:

- a planner records the layouts and stops the product (no outputs);
- a worker projects the shards it claims, stores their block contributions and stops;
- a combiner lets the writers run and supplies each path tile's projection, reducing the
  stored block contributions in ascending global block order for every path.

The per-block partials are the ones the one-process route adds, so a combine that adds them
in the same order reproduces its totals bit for bit. A total over a whole shard could not.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Protocol

import numpy as np
import numpy.typing as npt

from avk.model.emit.common import BLOCK
from avk.model.executor import PathTile, Projection

Array = npt.NDArray[np.float64]
OnBlock = Callable[[int, Array], None]


class BlockProjector(Protocol):
    def __call__(self, paths: PathTile, first: int, stop: int, on_block: OnBlock) -> Array:
        """Project the policies of logical blocks `[first, stop)` for the paths of `paths`.

        Each completed block's global number and partial `(paths, outputs, months)` go to
        `on_block` in ascending order (a view, valid during the call); the return value holds
        the slices `(paths, slices, policies of the range)`.
        """
        ...


class InputDigester(Protocol):
    def __call__(self, paths: PathTile, first: int, stop: int) -> dict[str, str]:
        """Digests, by part, of everything the kernel reads to project the policies of blocks
        `[first, stop)` for `paths`. Nothing is projected."""
        ...


@dataclass(frozen=True)
class ProductLayout:
    """What one product of a Valuation projects: enough to cut it into shards and to check
    that a stored contribution belongs to it."""

    product: str
    case: str
    kernel_identity: str
    policies: int
    paths: int
    months: int
    aggregate: tuple[str, ...]  # kernel column labels summed per block, in order
    ratios: tuple[tuple[str, str, str, float], ...]  # output, numerator, denominator, sign
    slices: tuple[tuple[str, int], ...]  # kernel column label and step per slice
    scenarios: tuple[str, ...]  # scenario (path) IDs in path order
    unsupported: str | None = None  # why this request cannot be sharded, if it cannot
    # Paths a worker projects together (None: the shard's whole range). It changes no number
    # and never enters a plan or a contribution.
    path_tile: int | None = None

    @property
    def blocks(self) -> int:
        return -(-self.policies // BLOCK)


class Partition(Protocol):
    def product(
        self, layout: ProductLayout, projector: BlockProjector, digester: InputDigester
    ) -> bool:
        """Called once per product before any output; True ends the product unwritten."""
        ...

    def projection(self, layout: ProductLayout, tile: PathTile) -> Projection:
        """The projection of one path tile, for the writers (a combiner only)."""
        ...


ACTIVE: ContextVar[Partition | None] = ContextVar("avk_partition", default=None)


@contextmanager
def partitioned(partition: Partition) -> Iterator[Partition]:
    """Route the Valuations run inside this context through `partition`."""
    token = ACTIVE.set(partition)
    try:
        yield partition
    finally:
        ACTIVE.reset(token)
