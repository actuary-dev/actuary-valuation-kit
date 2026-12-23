"""Reuse of shard results from an earlier job of the same store.

A shard may take an earlier result only when both computations read the same bytes: the same
kernel, engine source, execution environment and digests of every array the kernel reads
(`avk.model.fingerprint`). Everything else about the two jobs may differ. The files are
copied and their digests checked on the copy, so a damaged result is never used.
"""

import hashlib
import json
import os
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

from avk.model.fingerprint import changed_parts
from avk.runs.jobs.records import Contribution, FileDigest, ReusedShard, ShardRange, Work

_CHUNK = 4 * 1024 * 1024


def work_record(
    parts: Mapping[str, str], *, kernel: str, engine_source: str, environment: str
) -> Work:
    """What one shard reads, with one digest over all of it."""
    whole = {**parts, "engine": engine_source, "environment": environment, "formulas": kernel}
    text = json.dumps(whole, sort_keys=True)
    return Work(sha256=hashlib.sha256(text.encode()).hexdigest(), parts=whole)


class Earlier:
    """The results of the jobs a split job may reuse, in the order the user named them."""

    def __init__(self, contributions: Iterable[tuple[Contribution, Path]]) -> None:
        self._same: dict[str, list[tuple[Contribution, Path]]] = {}
        self._range: dict[tuple[object, ...], Contribution] = {}
        for contribution, folder in contributions:
            if contribution.work is None:
                continue
            self._same.setdefault(contribution.work.sha256, []).append((contribution, folder))
            self._range.setdefault(_place(contribution), contribution)

    def matches(self, work: Work) -> list[tuple[Contribution, Path]]:
        return self._same.get(work.sha256, [])

    def changes(self, planned: ShardRange, work: Work) -> list[str]:
        """What differs from the earlier shard at the same place, by name."""
        earlier = self._range.get(_place(planned))
        if earlier is None or earlier.work is None:
            return ["no earlier shard covers these paths and policies"]
        return list(changed_parts(work.parts, earlier.work.parts))


def _place(item: Contribution | ShardRange) -> tuple[object, ...]:
    return item.product, item.paths, item.policies


def source_of(contribution: Contribution) -> ReusedShard:
    """Names the result, and the job that projected it when it was itself a reused one."""
    first = contribution.reused
    return ReusedShard(
        job_id=contribution.job_id,
        shard_id=contribution.shard_id,
        attempt_id=contribution.attempt_id,
        projected_in=first.projected_in if first is not None else contribution.job_id,
    )


class _Unreadable(Exception):
    """An earlier file cannot be read; the shard is projected instead."""


def _chunks(path: Path) -> Iterator[bytes]:
    try:
        with path.open("rb") as source:
            while chunk := source.read(_CHUNK):
                yield chunk
    except FileNotFoundError:
        raise _Unreadable("is missing") from None
    except OSError as error:
        raise _Unreadable("cannot be read") from error


def copy_verified(folder: Path, files: Iterable[FileDigest], staging: Path) -> str | None:
    """Copy a result's files into `staging`. Returns why the copy cannot be used, if so."""
    for item in files:
        digest = hashlib.sha256()
        with (staging / item.file).open("wb") as out:  # an error here is not the source's
            try:
                for chunk in _chunks(folder / item.file):
                    digest.update(chunk)
                    out.write(chunk)
            except _Unreadable as problem:
                return f"its {item.file} {problem}"
            out.flush()
            os.fsync(out.fileno())  # as for a projected result
        if digest.hexdigest() != item.sha256:
            return f"its {item.file} has changed since publication"
    return None
