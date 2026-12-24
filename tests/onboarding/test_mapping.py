import json
from pathlib import Path

import polars as pl
import pytest

from avk.onboarding.mapping import (
    answer,
    load_mapping,
    mapping_digest,
    mapping_versions,
    save_mapping,
)
from avk.onboarding.proposal import propose
from avk.onboarding.source import SourceOptions, SourceTable
from avk.runtime.errors import InputError


@pytest.fixture
def draft():
    frame = pl.DataFrame({"PREM": ["100"], "Other": ["200"]})
    cols = tuple(frame.columns)
    src = SourceTable(
        Path("pol.csv"),
        "csv",
        40,
        "",
        SourceOptions(delimiter=","),
        cols,
        cols,
        frame,
        pl.Series([1], dtype=pl.UInt32),
        1,
        0,
    )
    return propose(src, "TERM", "Annual Cover")[0]


def test_answer_updates_usage_and_checks_edits(draft):
    m = answer(draft, "Premium Amount", source="Other")
    assert m.unused == ("PREM",) and draft.unused == ("Other",)
    assert m.fields["Premium Amount"].match == "person"
    assert answer(m, "Premium Amount", constant=0).unused == ("PREM", "Other")
    for changes in (
        {"constant": 1, "source": "PREM"},
        {"absent": True},
        {"scale": "billion"},
        {"unit": "months"},
        {"modal_factors": {"12": 0}},
        {"typo": True},
    ):
        with pytest.raises(InputError, match="Premium Amount"):
            answer(m, "Premium Amount", **changes)
    with pytest.raises(InputError, match="Currency"):
        answer(m, "Currency", constant="dollars")
    with pytest.raises(InputError, match="Policy Status"):
        answer(m, "Policy Status", codes={"L": 1}, exclude={"L": "Lapsed"})
    with pytest.raises(InputError, match="Gender"):
        answer(m, "Gender", codes={"X": "unknown"})


def test_digest_covers_numeric_decisions_only(draft):
    original = mapping_digest(draft)
    assert len(original) == 64
    changed = answer(draft, "Premium Amount", reason="From schedule", confirmed=True)
    assert mapping_digest(changed.model_copy(update={"name": "Another", "version": 5})) == original
    assert mapping_digest(answer(draft, "Premium Amount", unit="annual")) != original
    excluded = answer(draft, "Policy Status", exclude={"L": "Lapsed"})
    assert mapping_digest(excluded) != original
    assert mapping_digest(
        answer(excluded, "Policy Status", exclude={"L": "Out"})
    ) == mapping_digest(excluded)


def test_versions_are_atomic_and_idempotent(tmp_path, draft):
    one = save_mapping(draft, tmp_path)
    data = one.read_bytes()
    assert one == tmp_path / "annual-cover" / "v1.json" and data.endswith(b"\n")
    assert json.loads(data)["schema"] == "avk.import-mapping/1"
    assert load_mapping(one) == draft
    assert save_mapping(answer(draft, "Premium Amount", reason="Edited"), tmp_path) == one
    changed = answer(draft, "Premium Amount", unit="annual")
    two = save_mapping(changed, tmp_path)
    assert one.read_bytes() == data and two.name == "v2.json"
    assert load_mapping(two).previous == mapping_digest(draft)
    assert save_mapping(changed, tmp_path) == two
    assert mapping_versions(tmp_path, draft.name) == (one, two)
    assert set(one.parent.iterdir()) == {one, two}


@pytest.mark.parametrize("key", ["fields", "reader", "root"])
def test_hand_edits_are_checked_without_echoing_data(tmp_path, draft, key):
    path = save_mapping(draft, tmp_path)
    raw = json.loads(path.read_bytes())
    target = {"fields": raw["fields"]["Premium Amount"], "reader": raw["reader"], "root": raw}[key]
    target["unexpected"] = "sensitive"
    path.write_text(json.dumps(raw), encoding="utf8")
    with pytest.raises(InputError, match="unexpected") as err:
        load_mapping(path)
    assert "sensitive" not in str(err.value)


def test_invalid_product_and_duplicate_date_formats_name_the_field(tmp_path, draft):
    path = save_mapping(draft, tmp_path)
    raw = json.loads(path.read_bytes())
    raw["product"] = "UNKNOWN"
    path.write_text(json.dumps(raw), encoding="utf8")
    with pytest.raises(InputError, match="product"):
        load_mapping(path)
    with pytest.raises(InputError, match="Policy Start Date"):
        answer(draft, "Policy Start Date", date_formats=("%Y-%m-%d", "%Y-%m-%d"))
