"""Checks within one run share the tables they validated; another run starts afresh."""

import pytest

from avk.assumptions import context
from avk.assumptions.context import shared_tables
from avk.demo.generate import generate
from avk.runs.check import check
from avk.runtime.errors import AvkError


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


def _spoil(book, name, old, new):
    file = book.parent / "basis" / f"{name}.csv"
    header, first, *rest = file.read_text(encoding="utf-8").splitlines()
    assert old in first
    file.write_text("\n".join([header, first.replace(old, new, 1), *rest]), encoding="utf-8")


def test_the_first_faulty_table_by_name_is_the_one_reported(book):
    (book.parent / "basis" / "mortality.csv").write_bytes(b"")
    with pytest.raises(AvkError, match="mortality"):
        check(book)
    _spoil(book, "commissions_term", ",", ",x")
    with pytest.raises(AvkError, match="commissions_term"):
        check(book)
