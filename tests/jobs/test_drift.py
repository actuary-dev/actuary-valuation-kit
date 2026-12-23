"""Movements between the published months of a schedule, against limits the user states."""

import json
import math
from datetime import datetime
from pathlib import Path

import polars as pl
import pytest

from avk.api import JobError, schedule_drift
from avk.cli import main
from avk.runs.build import build_identity
from avk.runs.jobs import drift as module
from avk.runs.jobs import schedule as s
from avk.runs.jobs.drift import Figure, Movement, _movement, _Published
from avk.runs.jobs.records import Manifest

from .test_schedule import case  # noqa: F401  (a fixture)

AT = datetime.fromisoformat("2026-05-05T00:00:00+00:00")
RESULT = "TERM_Base_aggregate_output"
BEL = {"Name": "Liability", "Result": RESULT, "Column": "MCEV_bel_BE"}


def limits(folder: Path, *figures: dict) -> Path:
    path = folder / "limits.json"
    path.write_text(json.dumps({"schema": "avk.drift-limits/1", "Figures": list(figures)}))
    return path


@pytest.fixture
def published(case, tmp_path):  # noqa: F811
    """January to April: eight policies, then seven, none in March, then seven again."""
    path, store, inbox = case
    raw = json.loads(path.read_text())
    raw["Periods"]["Last"] = "2026-04"
    path.write_text(json.dumps(raw))
    rows = (inbox / "2026-02.csv").read_bytes().splitlines(keepends=True)
    (inbox / "2026-04.csv").write_bytes(b"".join([rows[0], *reversed(rows[1:])]))
    states = {p.period: p.state for p in s.advance(path, store=store, at=AT).periods}
    assert states == {
        "2026-01": "published",
        "2026-02": "published",
        "2026-03": "blocked",
        "2026-04": "published",
    }
    return path, store


def value(store: Path, job_id: str, column: str = "MCEV_bel_BE") -> float:
    table = pl.read_parquet(next((store / "jobs" / job_id / "result").rglob(f"{RESULT}.parquet")))
    return table.filter(pl.col("Projection_Step") == 0)[column].item()


def test_months_are_compared_with_the_last_published_one(published, tmp_path):
    path, store = published
    figure = BEL | {"Relative": 1e-9, "Total_Absolute": 1e12}
    found = schedule_drift(path, limits(tmp_path, figure), store=store)
    assert [(m.period, m.version, m.problem) for m in found.months] == [
        ("2026-01", "v001", None),
        ("2026-02", "v001", None),
        ("2026-03", None, "not published"),
        ("2026-04", "v001", None),
    ]
    assert [(m.span, m.since, m.period) for m in found.movements] == [
        ("month", "2026-01", "2026-02"),
        ("month", "2026-02", "2026-04"),
        ("total", "2026-01", "2026-04"),
    ]
    jobs = {month.period: month.job_id for month in found.months}
    for item in found.movements:
        before, after = value(store, jobs[item.since]), value(store, jobs[item.period])
        assert (item.before, item.after, item.change) == (before, after, after - before)
        assert item.relative == (after - before) / abs(before)
    assert [m.verdict for m in found.movements] == ["above", "above", "within"]
    assert found.changes["2026-02"].inputs == ("policies_term",)
    assert found.changes["2026-02"].formulas == () and found.changes["2026-02"].engine is None
    assert found.changes["2026-02"].source is False
    assert not found.ok
    assert json.loads(json.dumps(found.as_dict()))["movements"][0]["figure"] == "Liability"


def test_the_range_and_the_exit_code(published, tmp_path, capsys):
    path, store = published
    file = limits(tmp_path, BEL | {"Absolute": 1e12})
    words = ["schedule", "drift", str(path), "--store", str(store), "--limits", str(file)]
    assert main([*words, "--to", "2026-02"]) == 0
    shown = capsys.readouterr().out
    assert "schedule close: 2026-01 to 2026-02" in shown
    assert "changed inputs: policies_term" in shown and "within  Liability: " in shown
    assert main(words) == 1  # March has no result
    assert "2026-03  not compared: not published" in capsys.readouterr().out
    assert main([*words, "--to", "2026-02", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert main([*words, "--from", "2027-01"]) != 0


def test_every_month_that_was_asked_for_is_there_or_named(published, tmp_path):
    path, store = published
    file = limits(tmp_path, BEL | {"Absolute": 1e12})
    later = schedule_drift(path, file, store=store, first="2026-04", last="2026-06")
    assert [(m.period, m.problem) for m in later.months] == [
        ("2026-04", None),
        ("2026-05", "not published"),
        ("2026-06", "not published"),
    ]
    assert not later.ok
    earlier = schedule_drift(path, file, store=store, first="2025-12", last="2026-02")
    assert earlier.months[0].problem == "not published" and not earlier.ok
    for month in ("2026-4", "2026-13", "Feb", "2026"):
        for bound in ("first", "last"):
            with pytest.raises(JobError, match="YYYY-MM"):
                schedule_drift(path, file, store=store, **{bound: month})


def test_a_restated_month_is_compared_by_its_current_version(published, tmp_path):
    path, store = published
    inbox = path.parent / "inbox"
    rows = (inbox / "2026-02.csv").read_bytes().splitlines(keepends=True)
    (inbox / "2026-02.csv").write_bytes(b"".join(rows[:-1]))
    s.restate(path, "2026-02", store=store, reason="Late lapse", at=AT)
    s.advance(path, store=store, period="2026-02", at=AT)
    found = schedule_drift(
        path, limits(tmp_path, BEL | {"Relative": 1.0}), store=store, last="2026-02"
    )
    month = found.months[1]
    assert (month.version, month.restated) == ("v002", "Late lapse")
    assert found.movements[0].after == value(store, month.job_id)


@pytest.mark.parametrize("damage", ["result", "manifest", "publication"])
def test_a_month_that_cannot_be_verified_is_not_compared(published, tmp_path, damage):
    path, store = published
    file = limits(tmp_path, BEL | {"Relative": 1.0})
    job_id = schedule_drift(path, file, store=store).months[1].job_id
    folder = store / "jobs" / job_id / "result"
    if damage == "result":
        target = next(folder.rglob(f"{RESULT}.parquet"))
        target.write_bytes(target.read_bytes() + b" ")
    elif damage == "manifest":
        target = folder / "manifest.json"
        target.write_text(target.read_text() + " ")
    else:
        records = store / "schedules" / "close" / "2026-02" / "records" / "v001"
        record = json.loads((records / "publication.json").read_text())
        (records / "publication.json").write_text(json.dumps(record | {"job_id": "another"}))
    found = schedule_drift(path, file, store=store)
    assert found.months[1].problem and not found.ok
    assert [(m.since, m.period) for m in found.movements] == [("2026-01", "2026-04")]


def test_another_source_of_the_same_engine_version_is_reported(published, tmp_path):
    path, store = published
    months = schedule_drift(path, limits(tmp_path, BEL | {"Relative": 1.0}), store=store).months
    first, second = (
        Manifest.model_validate_json(
            (store / "jobs" / month.job_id / "result" / "manifest.json").read_text("utf-8")
        )
        for month in months[:2]
    )
    assert second.engine.source_sha256 == build_identity()["source_sha256"]

    def changed(source: str | None, version: str = second.engine.version):
        engine = second.engine.model_copy(update={"source_sha256": source, "version": version})
        found = module._changes(first, second.model_copy(update={"engine": engine}))
        return found.engine, found.source

    assert changed(first.engine.source_sha256) == (None, False)
    assert changed("0" * 64) == (None, True)
    assert changed(None) == (None, None)  # written before the digest was recorded
    assert changed("0" * 64, "9.9") == ((first.engine.version, "9.9"), True)


def test_the_report_names_another_source(published, tmp_path, capsys, monkeypatch):
    path, store = published
    file = limits(tmp_path, BEL | {"Relative": 1.0})
    monkeypatch.setattr(module, "_changes", lambda *_: module.Changes((), (), None, True))
    main(["schedule", "drift", str(path), "--store", str(store), "--limits", str(file)])
    assert "changed engine: same version, different source" in capsys.readouterr().out


def test_a_figure_without_a_value_is_unknown(published, tmp_path):
    path, store = published
    figures = [
        {"Name": "a", "Result": "No_table", "Column": "x", "Absolute": 1},
        {"Name": "b", "Result": RESULT, "Column": "no_column", "Absolute": 1},
        {"Name": "c", "Result": RESULT, "Column": "MCEV_bel_BE", "Step": 9999, "Absolute": 1},
    ]
    found = schedule_drift(path, limits(tmp_path, *figures), store=store, last="2026-02")
    assert not found.ok
    assert [(m.verdict, m.change) for m in found.movements] == [("unknown", None)] * 3
    notes = [m.note for m in found.movements]
    assert notes[0] == "2026-01: no result named No_table; 2026-02: no result named No_table"
    assert "has no column no_column" in notes[1] and "0 rows at step 9999" in notes[2]


def test_the_guide_works_as_written(published, tmp_path):
    """Its limits file, on a schedule of the same shape."""
    guide = (Path(__file__).parents[2] / "docs" / "scheduled-runs.md").read_text("utf-8")
    text = guide.split('title="limits.json"\n')[1].split("```")[0]
    (tmp_path / "limits.json").write_text(text)
    path, store = published
    found = schedule_drift(path, tmp_path / "limits.json", store=store, last="2026-02")
    assert [(m.span, m.change is not None) for m in found.movements] == [
        ("month", True),
        ("total", True),
    ]


def _moved(before: float | str, after: float | str, **given: float) -> Movement:
    figure = Figure(Name="x", Result="r", Column="c", **given)
    old, new = (
        _Published(module.Month(period), None, {"x": number})
        for period, number in (("2026-01", before), ("2026-02", after))
    )
    return _movement(figure, "month", old, new, figure.absolute, figure.relative)


@pytest.mark.parametrize(
    "before,after,given,verdict",
    [
        (100.0, 105.0, {"Relative": 0.05}, "within"),  # at the limit
        (100.0, 105.1, {"Relative": 0.05}, "above"),
        (-100.0, -94.0, {"Relative": 0.05}, "above"),
        (100.0, 90.0, {"Absolute": 9.0, "Relative": 0.5}, "above"),  # either limit is enough
        (0.0, 0.0, {"Relative": 0.0}, "within"),
        (0.0, 1.0, {"Relative": 0.5}, "unknown"),
        (0.0, 1.0, {"Relative": 0.5, "Absolute": 2.0}, "unknown"),
        (0.0, 3.0, {"Relative": 0.5, "Absolute": 2.0}, "above"),
        ("c is undefined", 1.0, {"Absolute": 2.0}, "unknown"),
    ],
)
def test_verdicts(before, after, given, verdict):
    item = _moved(before, after, **given)
    assert item.verdict == verdict
    assert (item.note != "") == (verdict == "unknown")
    if before == -100.0:
        assert item.relative is not None and math.isclose(item.relative, 0.06)


@pytest.mark.parametrize(
    "figures,reason",
    [
        ([BEL], "State a limit"),
        ([BEL | {"Relative": -0.1}], "greater than or equal to 0"),
        ([BEL | {"Relative": 0.1}, BEL | {"Absolute": 1}], "its own Name"),
        ([BEL | {"Relative": 0.1, "Limit": 1}], "Extra inputs"),
        ([], "at least 1"),
    ],
)
def test_no_limit_is_assumed(tmp_path, figures, reason):
    with pytest.raises(JobError, match=reason):
        module.load_limits(limits(tmp_path, *figures))
