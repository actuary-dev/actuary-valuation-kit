import json
import tempfile
from pathlib import Path

import pytest

from avk.demo.generate import generate
from avk.onboarding.basis import basis_checklist
from avk.onboarding.importing import use_import, write_import
from avk.onboarding.mapping import answer, confirm
from avk.onboarding.proposal import open_questions
from avk.onboarding.reading import read_source
from avk.runs.check import check
from avk.runtime.errors import InputError
from tests.onboarding.test_converting import DATE, legacy


def test_use_demo_basis_is_explicit_and_run_checks(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    sample, mapping = legacy(["000123", "0123", "123"], PREM_MODE=["A"] * 3, DOC=["2020-04-13"] * 3)
    source = tmp_path / "legacy.csv"
    sample.frame.write_csv(source)
    mapping = confirm(mapping, "Reviewer", open_questions(read_source(source), mapping))
    run = generate(tmp_path / "demo", "TERM", 3, 1)
    data = json.loads(run.read_bytes())
    for location in data["Inputs"]["Replace"].values():
        location["Path"] = Path(location["Path"]).relative_to(run.parent).as_posix()
    run.write_text(json.dumps(data), encoding="utf-8")
    original = run.read_bytes()
    out = tmp_path / "new.json"
    imported = write_import(source, mapping, tmp_path / "import", DATE)
    with pytest.raises(InputError, match="valuation date"):
        use_import(imported.folder, run, out, allow_demo_basis=True)
    carried = use_import(imported.folder, run, tmp_path / "carried.json", True, True)
    values = json.loads(carried.read_bytes())
    assert values["Valuation_Date"] == "2021-01-01"  # of the policies, not of the assumptions
    assert "Currency" in json.loads(original) and "Currency" not in values
    assert check(carried).ok
    run.write_bytes(original.replace(b"2025-12-31", b"2021-01-01"))
    assert any(row.origin == "demonstration" for row in basis_checklist(run, "TERM"))
    with pytest.raises(InputError, match="demonstration"):
        use_import(imported.folder, run, out)
    assert use_import(imported.folder, run, out, allow_demo_basis=True) == out
    assert check(out).ok
    modal = next(item for item in basis_checklist(out, "TERM") if item.name == "Modal factors")
    assert "differs" in modal.meaning and "frequency 12" in modal.meaning
    assert run.read_bytes() == original.replace(b"2025-12-31", b"2021-01-01")


def test_channels_missing_from_the_basis_are_named_before_a_run(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    sample, mapping = legacy(["000123", "0123"], PREM_MODE=["A"] * 2, CHNL=["AG", "WEB"])
    mapping = answer(mapping, "Distribution Channel", codes={"AG": 0, "WEB": 7}, confirmed=True)
    source = tmp_path / "legacy.csv"
    sample.frame.write_csv(source)
    mapping = confirm(mapping, "Reviewer", open_questions(read_source(source), mapping))
    run = generate(tmp_path / "demo", "TERM", 2, 1)
    run.write_bytes(run.read_bytes().replace(b"2025-12-31", b"2021-01-01"))
    imported = write_import(source, mapping, tmp_path / "import", DATE)
    with pytest.raises(InputError) as refused:
        use_import(imported.folder, run, tmp_path / "new.json", allow_demo_basis=True)
    message = str(refused.value)
    assert message.startswith("Distribution Channel 7 is in the imported book but not in ")
    assert "lapse_rates_term (it has 0, 1)" in message and "commissions_term" in message
    assert not (tmp_path / "new.json").exists()
