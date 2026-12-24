"""Checks within one run share the tables they validated; another run starts afresh."""

import pytest

from avk.assumptions import context
from avk.assumptions.context import shared_tables
from avk.demo.generate import generate
from avk.runs.check import check


@pytest.fixture
def book(tmp_path):
    return generate(tmp_path / "book", "TERM", 5, 209)


@pytest.fixture
def readings(monkeypatch):
    names = []
    real = context.read

    def read(name, frame, spec):
        names.append(spec.name)
        return real(name, frame, spec)

    monkeypatch.setattr(context, "read", read)
    return names


def test_a_second_check_reads_a_table_again_only_if_its_content_changed(book, readings):
    with shared_tables():
        first = check(book)
        once = len(readings)
        assert once > 5
        again = check(book)
        assert len(readings) == once
        table = book.parent / "basis" / "lapse_rates_term.csv"
        text = table.read_text(encoding="utf-8")
        table.write_text(text.rstrip("\n"), encoding="utf-8")
        check(book)
        assert 0 < len(readings) - once < once
    assert first.contexts.keys() == again.contexts.keys()
    before = len(readings)
    with shared_tables():
        check(book)
    assert len(readings) - before == once


def test_checks_outside_a_run_share_nothing(book, readings):
    check(book)
    once = len(readings)
    check(book)
    assert len(readings) == 2 * once
