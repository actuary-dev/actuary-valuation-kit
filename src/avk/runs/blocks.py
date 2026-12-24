"""Logical blocks measured side by side, with their results taken in block order."""

from collections import deque
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor


def side_by_side[Item, Result](
    work: Callable[[Item], Result], items: Sequence[Item], workers: int
) -> Iterator[Result]:
    """`map(work, items)` on up to `workers` threads. At most `workers` results are held, so
    memory stays bounded; the first failure in item order is the one raised."""
    if workers < 2 or len(items) < 2:
        yield from map(work, items)
        return
    waiting: deque[Future[Result]] = deque()
    with ThreadPoolExecutor(min(workers, len(items)), "avk-block") as pool:
        try:
            for item in items:
                if len(waiting) == workers:
                    yield waiting.popleft().result()
                waiting.append(pool.submit(work, item))
            while waiting:
                yield waiting.popleft().result()
        finally:
            for future in waiting:
                future.cancel()
