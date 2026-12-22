"""A projection too short for the book is refused, and the refusal says how long it must be."""

import json
import re
from pathlib import Path

import pytest

from avk.api import InputError, check


def _shortened(path: Path, years: int) -> Path:
    config = json.loads(path.read_text())
    config["Projection_Term"] = years
    target = path.with_name(f"{years}-{path.name}")
    target.write_text(json.dumps(config))
    return target


def _refusal(path: Path) -> str:
    with pytest.raises(InputError) as caught:
        check(path)
    (found,) = [item for item in caught.value.findings if item.severity == "error"]
    assert found.code == "horizon.short"
    assert found.message in str(caught.value)
    return found.message


@pytest.mark.parametrize("product", ["UNIVERSAL_LIFE", "IMMEDIATE_ANNUITY", "DEFERRED_ANNUITY"])
def test_a_short_projection_names_the_years_the_whole_book_needs(policy_book, tmp_path, product):
    book = policy_book(tmp_path, product, 8)
    whole = _refusal(_shortened(book.write("csv"), 1))
    for batch in (1, 3):
        assert _refusal(_shortened(book.write("parquet", batch), 1)) == whole

    needed = re.search(r"set it to at least (\d+) years$", whole)
    assert needed is not None, whole
    years = int(needed[1])
    check(_shortened(book.write("parquet", 1), years))
    assert f"at least {years} years" in _refusal(_shortened(book.write("parquet", 1), years - 1))
