"""Review history and hash contracts across backends (plan sections 8.5 and 12)."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest

from avk_agents.governance.reviews import (
    DuckDBReviewStore,
    ReviewRefused,
    answer_sha256,
    build_review,
    current_reviews,
)
from avk_agents.governance.reviews_postgres import PostgresReviewStore
from avk_agents.schemas.review import ReviewRecord
from avk_agents.storage.postgres import connect, pooled
from tests.governance.test_reviews import REVIEWER, T0, answer, request

from .conftest import POSTGRES, Database


@pytest.fixture(params=["duckdb", pytest.param("postgres", marks=POSTGRES)])
def store(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Iterator[DuckDBReviewStore | PostgresReviewStore]:
    if request.param == "postgres":
        database: Database = request.getfixturevalue("database")
        with PostgresReviewStore(database.url, schema=database.schema) as postgres:
            yield postgres
    else:
        with DuckDBReviewStore(tmp_path / "reviews.duckdb") as duck:
            yield duck


def test_review_history_and_four_eyes(store: DuckDBReviewStore | PostgresReviewStore) -> None:
    item = answer()
    body = request(item)
    assert store.reviews() == () and store.verify_chain()
    with pytest.raises(ReviewRefused, match="four-eyes"):
        build_review(body, item, REVIEWER.model_copy(update={"user_id": " Analyst-A "}))
    with pytest.raises(ReviewRefused, match="changed"):
        build_review(body, item.model_copy(update={"markdown": "Changed."}), REVIEWER)
    first = build_review(body, item, REVIEWER, created_at=T0)
    second = build_review(
        request(item, verdict="reject", failure="wrong_driver"),
        item,
        REVIEWER,
        current=first,
        created_at=T0 + timedelta(seconds=1),
    )
    store.record(first)
    store.record(first)
    store.record(second)
    with pytest.raises(ValueError, match="Conflicting content"):
        store.record(first.model_copy(update={"comment": "Other content"}))
    history = store.reviews(item.answer_id)
    assert history == (first, second) and store.reviews("other") == ()
    assert second.supersedes == first.review_id
    assert current_reviews(history, {item.answer_id: answer_sha256(item)}) == {
        item.answer_id: second
    }
    # Two unique reviews yield two rows with the first row's hash linking the second.
    head, tail = store.chain_rows()
    assert (head[0], tail[0], head[4], tail[4]) == (1, 2, "0" * 64, head[5])
    assert store.verify_chain()


@POSTGRES
def test_the_same_reviews_hash_identically(database: Database, tmp_path: Path) -> None:
    item = answer()
    reviews = [
        build_review(request(item), item, REVIEWER, created_at=T0 + timedelta(seconds=i))
        for i in range(3)
    ]
    postgres = PostgresReviewStore(database.url, schema=database.schema)
    with DuckDBReviewStore(tmp_path / "reviews.duckdb") as duck:
        for review in reviews:
            duck.record(review)
            postgres.record(review)
        assert postgres.chain_rows() == duck.chain_rows()
        assert postgres.verify_chain() and duck.verify_chain()


@POSTGRES
def test_concurrent_reviewers_share_one_chain(database: Database) -> None:
    item = answer()
    reviews = [
        build_review(request(item), item, REVIEWER, created_at=T0 + timedelta(seconds=i))
        for i in range(8)
    ]

    def append(review: ReviewRecord) -> None:
        with PostgresReviewStore(database.url, schema=database.schema) as store:
            store.record(review)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(append, reviews + reviews))
    with PostgresReviewStore(database.url, schema=database.schema) as store:
        assert sorted(r.review_id for r in store.reviews()) == sorted(r.review_id for r in reviews)
        assert [row[0] for row in store.chain_rows()] == list(range(1, 9))
        assert store.verify_chain()


@POSTGRES
@pytest.mark.parametrize(
    "statement", ["UPDATE reviews SET seq = seq", "DELETE FROM reviews", "TRUNCATE reviews"]
)
def test_reviews_are_append_only_for_owner_and_app(database: Database, statement: str) -> None:
    from psycopg.errors import InsufficientPrivilege

    with connect(database.url, schema=database.schema) as owner:
        with pytest.raises(InsufficientPrivilege, match="append-only"):
            owner.execute(statement)
    with pooled(database.url, database.schema) as app:
        with pytest.raises(InsufficientPrivilege, match="permission denied"):
            app.execute(statement)
