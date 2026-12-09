"""Exclusive stage timings and work counts for one run, reported in the run record.

A run type opens a `StageClock` for its execution; code anywhere below it marks work with
`stage(name)`. Stages nest: time spent in an inner stage is charged to the inner stage only,
so the stage seconds add up to at most the run's total. Without an open clock every helper
is a no-op, so library callers pay nothing.
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

STAGES = (
    "validation",
    "case_setup",
    "compile",
    "lowering",
    "projection",
    "measurement",
    "grouping",
    "writing",
)


class StageClock:
    def __init__(self) -> None:
        self.seconds = dict.fromkeys(STAGES, 0.0)
        self.projections = 0
        self.projected_policies = 0
        self.reused_snapshots = 0
        self.kernels: set[str] = set()
        self._stack: list[tuple[str, float]] = []

    def enter(self, name: str) -> None:
        now = time.perf_counter()
        if self._stack:
            outer, began = self._stack[-1]
            self.seconds[outer] += now - began
        self._stack.append((name, now))

    def leave(self) -> None:
        now = time.perf_counter()
        name, began = self._stack.pop()
        self.seconds[name] += now - began
        if self._stack:
            outer, _ = self._stack[-1]
            self._stack[-1] = (outer, now)

    def timings(self) -> dict[str, float]:
        """Seconds by stage (`stage_<name>`) and counts (`count_<name>`), for `RunResult`."""
        return {
            **{f"stage_{name}": value for name, value in self.seconds.items()},
            "count_projections": float(self.projections),
            "count_projected_policies": float(self.projected_policies),
            "count_kernels": float(len(self.kernels)),
            "count_reused_snapshots": float(self.reused_snapshots),
        }


CLOCK: ContextVar[StageClock | None] = ContextVar("avk_stage_clock", default=None)


@contextmanager
def clocked() -> Iterator[StageClock]:
    """Open a clock for one run type's execution."""
    clock = StageClock()
    token = CLOCK.set(clock)
    try:
        yield clock
    finally:
        CLOCK.reset(token)


@contextmanager
def stage(name: str) -> Iterator[None]:
    clock = CLOCK.get()
    if clock is None:
        yield
        return
    if name not in clock.seconds:
        raise ValueError(f"Unknown run stage {name}")
    clock.enter(name)
    try:
        yield
    finally:
        clock.leave()


def projected(kernel_identity: str, policies: int) -> None:
    """Count one projection call and the kernel identity it used."""
    clock = CLOCK.get()
    if clock is not None:
        clock.projections += 1
        clock.projected_policies += policies
        clock.kernels.add(kernel_identity)


def reused() -> None:
    """Count one measured snapshot whose results were reused rather than recomputed."""
    clock = CLOCK.get()
    if clock is not None:
        clock.reused_snapshots += 1
