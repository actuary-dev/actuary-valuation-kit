"""`run_record.json` keeps what the check warned of, whether the run completed or failed."""

import json

import polars as pl
import pytest

from avk.api import InputError, run
from avk.demo.generate import generate
from avk.runs.valuation import Valuation


def _book(tmp_path, **policy):
    path = generate(tmp_path, "TERM", 2, 209)
    settings = json.loads(path.read_text())
    settings["Projection_Term"] = 1  # shorter than every policy: a warning, not an error
    path.write_text(json.dumps(settings))
    book = tmp_path / "policies.csv"
    frame = pl.read_csv(book, infer_schema_length=0)
    frame.with_columns(pl.lit(v).alias(k) for k, v in policy.items()).write_csv(book)
    return path, tmp_path / settings["Output_path"] / "run_record.json"


def _warnings(record):
    return [item for item in record["findings"] if item["severity"] == "warning"]


def test_a_completed_run_records_its_warnings_and_notes(tmp_path):
    path, file = _book(tmp_path)
    result = run(path)
    record = json.loads(file.read_text())
    (warning,) = [w for w in _warnings(record) if "truncated projection" in w["message"]]
    assert (warning["product"], warning["count"], warning["total"]) == ("TERM", 2, 2)
    assert warning["masked"] and all(s["policy_id"] is None for s in warning["sample"])
    assert record["notes"] == list(result.notes)


def test_a_run_that_fails_after_its_check_keeps_the_warnings(tmp_path, monkeypatch):
    def stop(*_):
        raise RuntimeError("stopped in the projection")

    path, file = _book(tmp_path)
    monkeypatch.setattr(Valuation, "_prepare", stop)
    with pytest.raises(RuntimeError):
        run(path)
    record = json.loads(file.read_text())
    assert record["status"] == "failed" and _warnings(record)


def test_a_refused_run_records_the_finding_without_the_value(tmp_path):
    path, file = _book(tmp_path, **{"Sum Assured": "-731"})
    with pytest.raises(InputError):
        run(path)
    record = json.loads(file.read_text())
    errors = [item for item in record["findings"] if item["severity"] == "error"]
    assert [e["column"] for e in errors] == ["Sum Assured"]
    assert "731" not in json.dumps(record["findings"])
