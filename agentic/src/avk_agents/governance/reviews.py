"""Append-only reviewer records beside the answer ledger (plan §§8.5, 11 M1, 14 and 15 R12).

A review binds the answer's content digest (`answer_sha256`), so a re-run or changed answer
needs a new review. Records are never updated or deleted: a later review of the same answer
supersedes the earlier one, and `current_reviews` picks, per answer, the latest review of the
answer as it stands. `build_review` enforces the four-eyes rule: only a reviewer records a
review, and never of an answer they requested.

`DuckDBReviewStore` keeps the records in `<home>/reviews.duckdb`, next to the answer ledger
(`ledger.duckdb`), with the ledger's hash chain over rows (`verify_chain`). When
`AVK_AGENTS_DATABASE_URL` is set, `reviews_postgres.PostgresReviewStore` keeps the same rows and
hashes in Postgres, append-only, for every service replica (WP21); `open_review_store` chooses.
"""

from __future__ import annotations

import hmac
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from types import TracebackType
from typing import TYPE_CHECKING, Any, Literal, Protocol, Self

import duckdb

from avk_agents.config import Settings
from avk_agents.schemas.plan import AnswerRecord
from avk_agents.schemas.provenance import canonical_json, sha256_hex
from avk_agents.schemas.review import ReviewRecord, ReviewRequest
from avk_agents.schemas.tools import Principal

from .ledger_store import open_ledger
from .pseudonymise import _key
from .redaction import scrub_text

if TYPE_CHECKING:
    from .reviews_postgres import PostgresReviewStore

REVIEWS_FILE = "reviews.duckdb"
_GENESIS = "0" * 64

RefusalCode = Literal["forbidden", "not_found", "invalid", "conflict"]


def reviews_path(settings: Settings) -> Path:
    """Where a workspace keeps its review records (beside `Settings.ledger_db`)."""
    return settings.home / REVIEWS_FILE


def answer_sha256(answer: AnswerRecord) -> str:
    """The content digest a review binds: the whole released record, its id included."""
    return sha256_hex(canonical_json(answer.model_dump(mode="json")))


def same_person(a: str, b: str) -> bool:
    """User ids compared as the four-eyes rule reads them: trimmed and case-insensitive."""
    return a.strip().casefold() == b.strip().casefold()


def pseudonym(user_id: str, settings: Settings) -> str:
    """A workspace-stable, keyed pseudonym for a person in exported reviews (plan §15 R9).

    It shares the workspace's pseudonym key with policy numbers, separated by a `person:`
    prefix, and reads ids as `same_person` does, so two ids of one person stay equal.
    """
    message = b"person:" + user_id.strip().casefold().encode("utf-8")
    return "person_" + hmac.digest(_key(settings), message, "sha256").hex()[:12]


class ReviewRefused(Exception):
    """Why a review was not recorded; the service maps the code to an HTTP status."""

    def __init__(self, code: RefusalCode, message: str) -> None:
        super().__init__(message)
        self.code: RefusalCode = code
        self.message = message


def build_review(
    request: ReviewRequest,
    answer: AnswerRecord | None,
    reviewer: Principal,
    *,
    current: ReviewRecord | None = None,
    created_at: datetime | None = None,
    online_annotation: bool = False,
) -> ReviewRecord:
    """The record of one review, refused unless the four-eyes and digest checks hold (§8.5).

    Only released answers are reviewed, except that `online_annotation` admits a refusal or an
    insufficient-evidence ending that online evaluation flagged for the annotation queue (§14).
    """
    if reviewer.role != "reviewer":
        raise ReviewRefused("forbidden", "Only a reviewer can review an answer.")
    if answer is None or answer.answer_id != request.answer_id:
        raise ReviewRefused("not_found", "No released answer has this id.")
    if same_person(reviewer.user_id, answer.user_id):
        raise ReviewRefused(
            "forbidden", "The requester of an answer cannot review it (four-eyes rule)."
        )
    if answer.status != "answered" and not (
        online_annotation and answer.status in ("refused", "insufficient_evidence")
    ):
        raise ReviewRefused("invalid", "Only released answers are reviewed.")
    if answer_sha256(answer) != request.answer_sha256:
        raise ReviewRefused(
            "conflict", "The answer changed since it was opened. Reload it before reviewing."
        )
    if current is not None and current.answer_id != answer.answer_id:
        raise ValueError("The superseded review belongs to another answer")
    record = ReviewRecord(
        review_id="",
        answer_id=answer.answer_id,
        answer_sha256=request.answer_sha256,
        thread_id=answer.thread_id,
        requester_id=answer.user_id,
        reviewer_id=reviewer.user_id,
        role=reviewer.role,
        created_at=created_at or datetime.now(UTC),
        verdict=request.verdict,
        scores=request.scores,
        comment=scrub_text(request.comment.strip()),
        failure=request.failure,
        supersedes=current.review_id if current is not None else None,
    )
    digest = sha256_hex(canonical_json(record.model_dump(mode="json", exclude={"review_id"})))
    return record.model_copy(update={"review_id": f"rev_{digest[:24]}"})


def current_reviews(
    reviews: Iterable[ReviewRecord], digests: Mapping[str, str]
) -> dict[str, ReviewRecord]:
    """Per answer id, its latest review of the answer's current digest (`digests`)."""
    current: dict[str, ReviewRecord] = {}
    for review in reviews:  # append order: a later review supersedes an earlier one
        if digests.get(review.answer_id) == review.answer_sha256:
            current[review.answer_id] = review
    return current


class ReviewStore(Protocol):
    def record(self, review: ReviewRecord) -> None: ...
    def reviews(self, answer_id: str | None = None) -> tuple[ReviewRecord, ...]: ...


def _payload(review: ReviewRecord) -> str:
    return canonical_json(review.model_dump(mode="json")).decode("utf-8")


def _check_new(review: ReviewRecord, existing: ReviewRecord | None) -> bool:
    """Whether to append: a retried identical record is a no-op, a changed one an error."""
    if existing is None:
        return True
    if _payload(existing) != _payload(review):
        raise ValueError(f"Conflicting content for review id {review.review_id}")
    return False


class InMemoryReviewStore:
    """Append-only reviews for tests and offline use (plan §8.5)."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._rows: list[ReviewRecord] = []

    def record(self, review: ReviewRecord) -> None:
        with self._lock:
            found = next((r for r in self._rows if r.review_id == review.review_id), None)
            if _check_new(review, found):
                self._rows.append(review)

    def reviews(self, answer_id: str | None = None) -> tuple[ReviewRecord, ...]:
        with self._lock:
            return tuple(r for r in self._rows if answer_id is None or r.answer_id == answer_id)


def _row_hash(seq: int, review_id: str, answer_id: str, payload: str, previous: str) -> str:
    return sha256_hex(canonical_json(["reviews", seq, review_id, answer_id, payload, previous]))


# (seq, review_id, answer_id, payload, prev_hash, row_hash), as both stores keep them
ReviewRow = tuple[int, str, str, str, str, str]


def _next_row(tail: tuple[int, str] | None, review: ReviewRecord) -> ReviewRow:
    """The row appending `review` after the chain's last (seq, row_hash)."""
    seq, previous = tail if tail else (0, _GENESIS)
    seq += 1
    payload = _payload(review)
    digest = _row_hash(seq, review.review_id, review.answer_id, payload, previous)
    return (seq, review.review_id, review.answer_id, payload, previous, digest)


def review_chain_valid(rows: Iterable[Sequence[Any]], tail: tuple[int, str] | None = None) -> bool:
    """Whether `rows` (in seq order) continue the review chain from `tail` (None: genesis)."""
    expected, previous = tail if tail else (0, _GENESIS)
    for seq, review_id, answer_id, payload, prev_hash, digest in rows:
        expected += 1
        if seq != expected or prev_hash != previous:
            return False
        if digest != _row_hash(seq, review_id, answer_id, payload, previous):
            return False
        record = ReviewRecord.model_validate_json(payload)
        if (record.review_id, record.answer_id) != (review_id, answer_id):
            return False
        previous = digest
    return True


class WorkspaceBusy(Exception):
    """Another process (usually `avk-agents serve`) holds the workspace's DuckDB files."""


def workspace_records(
    settings: Settings,
) -> tuple[tuple[ReviewRecord, ...], tuple[AnswerRecord, ...]]:
    """Every review and released answer of a workspace, for the export scripts (plan §14).

    DuckDB lets one process open a file for writing, so stop the service for this home first.
    """
    try:
        answers: tuple[AnswerRecord, ...] = ()
        if settings.database_url or settings.ledger_db.is_file():  # Postgres: WP18
            with open_ledger(settings) as ledger:
                answers = ledger.answers()
        reviews: tuple[ReviewRecord, ...] = ()
        if settings.database_url:  # Postgres: WP21
            with open_review_store(settings) as stored:
                if not stored.verify_chain():
                    raise ValueError("the Postgres review records fail their hash chain")
                reviews = stored.reviews()
        elif reviews_path(settings).is_file():
            with DuckDBReviewStore(reviews_path(settings), read_only=True) as store:
                if not store.verify_chain():
                    raise ValueError(f"{reviews_path(settings)} fails its hash chain")
                reviews = store.reviews()
    except duckdb.IOException as exc:
        raise WorkspaceBusy(
            f"{settings.home} is in use. Stop `avk-agents serve` for this home and run again."
        ) from exc
    return reviews, answers


class DuckDBReviewStore:
    """Hash-chained, append-only review table in its own DuckDB file (plan §§8.5 and 12)."""

    _lock = RLock()

    def __init__(self, path: str | Path, *, read_only: bool = False) -> None:
        path = Path(path)
        with self._lock:
            if read_only:
                self._db = duckdb.connect(str(path), read_only=True)
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            self._db = duckdb.connect(str(path))
            try:
                self._db.execute("""
                    CREATE TABLE IF NOT EXISTS reviews (
                        seq BIGINT PRIMARY KEY,
                        review_id VARCHAR NOT NULL UNIQUE,
                        answer_id VARCHAR NOT NULL,
                        payload VARCHAR NOT NULL,
                        prev_hash VARCHAR NOT NULL,
                        row_hash VARCHAR NOT NULL
                    )
                """)
            except BaseException:
                self._db.close()
                raise

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def record(self, review: ReviewRecord) -> None:
        with self._lock:
            self._db.begin()
            try:
                found = self._db.execute(
                    "SELECT payload FROM reviews WHERE review_id = ?", [review.review_id]
                ).fetchone()
                existing = ReviewRecord.model_validate_json(found[0]) if found else None
                if _check_new(review, existing):
                    tail = self._db.execute(
                        "SELECT seq, row_hash FROM reviews ORDER BY seq DESC LIMIT 1"
                    ).fetchone()
                    row = _next_row(tail, review)
                    self._db.execute("INSERT INTO reviews VALUES (?, ?, ?, ?, ?, ?)", list(row))
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise

    def reviews(self, answer_id: str | None = None) -> tuple[ReviewRecord, ...]:
        where, parameters = ("WHERE answer_id = ? ", [answer_id]) if answer_id else ("", [])
        with self._lock:
            if not self._has_table():
                return ()
            rows = self._db.execute(
                f"SELECT payload FROM reviews {where}ORDER BY seq", parameters
            ).fetchall()
        return tuple(ReviewRecord.model_validate_json(row[0]) for row in rows)

    def _has_table(self) -> bool:
        found = self._db.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = 'reviews'"
        ).fetchone()
        return bool(found and found[0])

    def verify_chain(self) -> bool:
        """Detect edited, removed or reordered rows. A valid prefix needs an external head."""
        return review_chain_valid(self.chain_rows())

    def chain_rows(self) -> list[ReviewRow]:
        """Every row in seq order with its links (copies into Postgres and audits)."""
        with self._lock:
            if not self._has_table():
                return []
            rows: list[ReviewRow] = self._db.execute(
                "SELECT seq, review_id, answer_id, payload, prev_hash, row_hash "
                "FROM reviews ORDER BY seq"
            ).fetchall()
        return rows


def open_review_store(settings: Settings) -> DuckDBReviewStore | PostgresReviewStore:
    """The workspace's review records: Postgres when `Settings.database_url` is set (WP21),
    else `<home>/reviews.duckdb`."""
    if settings.database_url:
        from .reviews_postgres import PostgresReviewStore

        return PostgresReviewStore(settings.database_url)
    return DuckDBReviewStore(reviews_path(settings))
