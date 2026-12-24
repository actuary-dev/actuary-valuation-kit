"""Monthly delivery, recovery and publication on a small TERM book."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event

import polars as pl
import pytest

from avk.runs.jobs import schedule as s
from avk.runs.jobs.feeds import Facts, Feed, History, assess, observe
from avk.runs.jobs.manifest import digest
from avk.runs.jobs.store import job_ids
from avk.runs.registry import run

JAN = "2026-01"
FEB = "2026-02"
AT = datetime.fromisoformat("2026-03-05T00:00:00+00:00")


def test_boundaries():
    feed = Feed(Table="policies_term", File="{period}.csv", Due=1, Cutoff="P2D")
    due = datetime(2026, 2, 2)
    for seconds, absent in [
        (-1, "waiting"),
        (0, "late"),
        (1, "late"),
        (86399, "late"),
        (86400, "missing"),
        (86401, "missing"),
    ]:
        at = due + timedelta(seconds=seconds)
        for sha, partial, history, state in [
            (None, False, History(), absent),
            ("a", True, History(), "partial"),
            ("a", False, History(other=("a",)), "duplicate"),
            ("a", False, History(current="b"), "restated"),
            ("a", False, History(current="a"), "ready"),
        ]:
            result = assess(feed, Facts("book", JAN, sha, partial), history, at)
            assert result.state == state
            assert JAN in result.message and "book" in result.message


@pytest.mark.parametrize("suffix", ["csv", "parquet"])
def test_controls(tmp_path, suffix):
    data = tmp_path / f"book.{suffix}"
    control = tmp_path / "check.json"
    frame = pl.DataFrame({"amount": [0.1, 0.2]})
    if suffix == "csv":
        frame.write_csv(data)
    else:
        frame.write_parquet(data)
    good = dict(rows=2, sha256=digest(data), bytes=data.stat().st_size, totals={"amount": 0.3})

    def partial():
        return observe("book", JAN, data, control).partial

    assert partial()
    for wrong in [
        dict(rows=1),
        dict(bytes=0),
        dict(sha256="a" * 64),
        dict(totals={"amount": 0.30000000000000004}),
    ]:
        control.write_text(json.dumps(good | wrong))
        assert partial()
    for text in ["{}", "bad"]:
        control.write_text(text)
        assert partial()
    control.write_text(json.dumps(good))
    assert not partial()


@pytest.fixture
def case(book, tmp_path):
    raw = json.loads(book.read_text())
    raw["Projection_Term"] = 1
    book.write_text(json.dumps(raw))
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    rows = (book.parent / "policies.csv").read_bytes().splitlines(keepends=True)
    for month, n in [(JAN, 8), (FEB, 7)]:
        (inbox / f"{month}.csv").write_bytes(b"".join(rows[: n + 1]))
    path = tmp_path / "schedule.json"
    path.write_text(
        json.dumps(
            dict(
                schema="avk.schedule/1",
                Name="close",
                Run_File=book.relative_to(tmp_path).as_posix(),
                Periods=dict(First=JAN, Last=FEB),
                Feeds=dict(
                    book=dict(Table="policies_term", File="inbox/{period}.csv", Due=1, Cutoff=2)
                ),
            )
        )
    )
    return path, tmp_path / "store", inbox


def files(folder):
    return {
        p.relative_to(folder): (digest(p), p.stat().st_mtime_ns)
        for p in folder.rglob("*")
        if p.is_file()
    }


def advance(case):
    path, store, _ = case
    return s.advance(path, store=store, at=AT, period=JAN).periods[0]


@pytest.fixture
def frozen_files(case, monkeypatch):
    from avk.runs.jobs.records import Engine, InputEntry, RunSummary

    store = case[1]
    folder = store / "schedules" / "close" / JAN
    version = folder / "v001"
    records = folder / "records" / version.name
    job = s.Job(store, "job")
    job.result.mkdir(parents=True)
    version.mkdir(parents=True)
    (version / s.RUN_FILE).write_bytes(b"{}")
    run_hash = digest(version / s.RUN_FILE)
    inputs = {"run_file": InputEntry(role="run_file", sha256=run_hash)}
    entries = {}
    for name in ("correlation.csv", "other/correlation.csv"):
        path = version / "inputs" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
        relative = path.relative_to(version).as_posix()
        entries["file:" + name] = s.SnapshotInput(file=relative, sha256=digest(path), role="file")
        inputs["file:" + relative] = InputEntry(role="file", sha256=digest(path))
    index = s.Index(
        inputs=entries, run_sha256=run_hash, feeds={}, account_can_write={}, governance=None
    )
    s.write_atomic(version / "index.json", index)
    binding = s.Binding(job_id=job.id, snapshot_sha256=digest(version / "index.json"))
    s.write_atomic(records / "binding-001.json", binding)
    manifest = s.Manifest(
        job_id=job.id,
        attempt_id="a001",
        state="succeeded",
        inputs=inputs,
        engine=Engine(name="test", version="1", python="3", libraries={}),
        run=RunSummary(),
        submitted_at=AT,
        finished_at=AT,
    )
    result = s.service.JobResult(job.id, job.result, manifest)
    monkeypatch.setattr(s.service, "result", lambda *args, **kwargs: result)
    return job, records, binding, manifest


@pytest.mark.parametrize("damage", [None, "swap", "missing", "extra", "changed"])
def test_publish_by_frozen_path(frozen_files, damage):
    job, records, binding, manifest = frozen_files
    inputs = manifest.inputs
    first, second = "file:inputs/correlation.csv", "file:inputs/other/correlation.csv"
    if damage == "swap":
        inputs[first], inputs[second] = inputs[second], inputs[first]
    elif damage == "missing":
        del inputs[first]
    elif damage == "extra":
        inputs["file:extra"] = inputs[first]
    elif damage == "changed":
        inputs[first] = inputs[second]
    s.write_atomic(job.result / "manifest.json", manifest)
    status = s.PeriodStatus(JAN, "frozen", version="v001")
    if damage:
        with pytest.raises(s.JobError, match="Cannot verify"):
            s._publish(job, records, binding, status)
        assert not (records / "publication.json").exists()
    else:
        s._publish(job, records, binding, status)
        assert s._published(records.parent.parent) == "v001"


@pytest.mark.parametrize("content", [b"", b"\xff", b"{}"])
def test_invalid_publication_blocks_repeat(case, frozen_files, content):
    _, records, _, _ = frozen_files
    path = records / "publication.json"
    path.write_bytes(content)
    for status in (s.period_status(case[0], JAN, store=case[1], at=AT), advance(case)):
        assert status.state == "invalid"
        assert "publication.json" in status.message
        assert "Restore" in status.message
        assert status.published_version is None
    assert path.read_bytes() == content


def test_months(case, book, tmp_path):
    path, store, inbox = case
    original = files(inbox)
    for _ in range(5):
        report = s.advance(path, store=store, at=AT)
        assert [p.state for p in report.periods] == ["published"] * 2, report
    assert files(inbox) == original
    assert len(list(job_ids(store))) == len(list(store.rglob("publication.json"))) == 2
    raw = json.loads(book.read_text())
    raw["Valuation_Date"] = "2026-01-31"
    book.write_text(json.dumps(raw))
    direct = tmp_path / "direct"
    run(book, output=direct)
    result = store / "jobs" / report.periods[0].job_id / "result"
    assert list(direct.glob("*.csv"))
    for table in direct.glob("*.csv"):
        assert table.read_bytes() == (result / table.name).read_bytes()
    old = store / "schedules" / "close" / JAN / "v001"
    before = files(old)
    records = old.parent / "records"
    original_publication = files(records / "v001")
    feed = inbox / f"{JAN}.csv"
    feed.write_bytes(b"".join(feed.read_bytes().splitlines(keepends=True)[:6]))
    assert advance(case).state == "restated"
    s.restate(path, JAN, store=store, reason="Corrected census")
    assert advance(case).published_version == "v002"
    assert files(old) == before
    assert files(records / "v001") == original_publication
    publication = json.loads((records / "v002" / "publication.json").read_text())
    assert publication["supersedes"] == "v001"
    assert publication["reason"] == "Corrected census"


def test_race(case):
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(advance, [case, case]))
        assert {result.state for result in results} <= {"published", "running"}
    assert advance(case).state == "published"
    assert len(list(job_ids(case[1]))) == len(list(case[1].rglob("publication.json"))) == 1


class Crash(BaseException):
    pass


def stop_after(monkeypatch, module, name):
    original = getattr(module, name)

    def stop(*args, **kwargs):
        original(*args, **kwargs)
        raise Crash

    monkeypatch.setattr(module, name, stop)


@pytest.mark.parametrize(
    "point", ["copy_inputs", "_freeze", "_bind", "create_job", "work", "_publish"]
)
def test_restart(case, monkeypatch, point):
    with monkeypatch.context() as patch:
        if point == "_publish":
            patch.setattr(s, point, lambda *args: crash())
        else:
            stop_after(patch, s.service if point in ("create_job", "work") else s, point)
        with pytest.raises(Crash):
            advance(case)
    assert advance(case).state == "published"
    assert len(list(job_ids(case[1]))) == len(list(case[1].rglob("publication.json"))) == 1


def crash():
    raise Crash


@pytest.mark.parametrize("tamper", [False, True])
def test_frozen(case, book, monkeypatch, tamper):
    with monkeypatch.context() as patch:
        stop_after(patch, s, "_freeze")
        with pytest.raises(Crash):
            advance(case)
    version = case[1] / "schedules" / "close" / JAN / "v001"
    target = (
        next(version.rglob(f"{JAN}.csv"))
        if tamper
        else Path(json.loads(book.read_text())["Inputs"]["Replace"]["mortality"]["Path"])
    )
    target.chmod(0o600)
    target.write_bytes(b"changed")
    assert advance(case).state == ("invalid" if tamper else "published")


def test_changed_copy(case, monkeypatch):
    original = s.copy_inputs

    def change(*args, **kwargs):
        result = original(*args, **kwargs)
        (case[2] / f"{JAN}.csv").write_bytes(b"changed")
        return result

    monkeypatch.setattr(s, "copy_inputs", change)
    assert advance(case).feeds[0].state == "partial"
    assert not list(job_ids(case[1]))


def test_cli_and_observation(case, capsys):
    from avk.api import period_status
    from avk.cli import main

    path, store, inbox = case
    feed = inbox / f"{JAN}.csv"
    data = feed.read_bytes()
    feed.unlink()
    args = ["schedule", "status", str(path), "--store", str(store), "--period", JAN, "--json"]
    assert main([*args, "--at", "2026-02-02T00:00:00Z"]) == 1
    assert json.loads(capsys.readouterr().out)["periods"][0]["state"] == "late"
    feed.write_bytes(data)
    assert main([*args, "--at", "2026-02-01T00:00:00Z"]) == 0
    assert period_status(path, JAN, store=store, at=AT).feeds[0].arrived_late is False


def test_read_only_and_overlap(case):
    path, store, inbox = case
    before = files(inbox)
    path.write_text(json.dumps(json.loads(path.read_text()) | {"Require_Read_Only": True}))
    assert advance(case).state == "invalid"
    with pytest.raises(s.JobError, match="Store"):
        s.advance(path, store=inbox / "nested", at=AT)
    assert before == files(inbox)


def test_retry(case, monkeypatch):
    from avk.runs import registry

    def fail(*args, **kwargs):
        raise ValueError("private")

    with monkeypatch.context() as patch:
        patch.setattr(registry, "run", fail)
        failed = advance(case)
    assert failed.state == "failed"
    assert advance(case).job_id == failed.job_id
    assert not list(case[1].rglob("publication.json"))
    retried = s.retry(case[0], JAN, store=case[1])
    assert retried.state == "published" and retried.job_id != failed.job_id
    assert len(list(case[1].rglob("binding-*.json"))) == 2


def test_zone_and_isolation(case):
    path, store, inbox = case
    raw = json.loads(path.read_text())
    raw["Time_Zone"] = "Asia/Kolkata"
    path.write_text(json.dumps(raw))
    feed = inbox / f"{JAN}.csv"
    feed.unlink()
    at = datetime.fromisoformat("2026-02-01T18:30:00Z")
    assert s.period_status(path, JAN, store=store, at=at).state == "late"
    feed.write_text("bad")
    report = s.advance(path, store=store, at=AT)
    assert [p.state for p in report.periods] == ["invalid", "published"]

    invalid = s.period_status(path, JAN, store=store, at=AT)
    assert invalid.state == "invalid" and invalid.message


@pytest.mark.parametrize(
    "field,bad",
    [
        ("File", "bad.csv"),
        ("Due", True),
        ("Control", "control.json"),
        ("Cutoff", 0),
        ("Table", "absent"),
        ("Unknown", 1),
    ],
)
def test_invalid_declarations(case, field, bad):
    path, store, _ = case
    raw = json.loads(path.read_text())
    raw["Feeds"]["book"][field] = bad
    path.write_text(json.dumps(raw))
    with pytest.raises(s.JobError, match=field):
        s.schedule_status(path, store=store)


def test_manual_resume_checks_frozen_inputs(case, monkeypatch):
    with monkeypatch.context() as patch:
        stop_after(patch, s.service, "create_job")
        with pytest.raises(Crash):
            advance(case)
    store = case[1]
    target = next((store / "schedules" / "close" / JAN / "v001").rglob(f"{JAN}.csv"))
    target.chmod(0o600)
    target.write_bytes(b"".join(target.read_bytes().splitlines(keepends=True)[:5]))
    with pytest.raises(s.JobError, match="frozen"):
        s.service.resume(next(job_ids(store)), store=store)


def test_interruption_and_publication(case, monkeypatch):
    path, store, inbox = case
    with monkeypatch.context() as patch:
        stop_after(patch, s.service, "create_job")
        with pytest.raises(Crash):
            advance(case)
    job = s.Job(store, next(job_ids(store)))
    assert job.claim_next(0)
    assert s.period_status(path, JAN, store=store).state == "interrupted"
    status = advance(case)
    assert status.state == "published" and status.job_id == job.id
    assert [a.state for a in job.status().attempts] == ["abandoned", "succeeded"]
    publication = json.loads(next(store.rglob("publication.json")).read_text())
    assert publication["job_id"] == job.id
    assert publication["manifest_sha256"] == digest(job.result / "manifest.json")
    assert publication["snapshot_sha256"] == digest(next(store.rglob("index.json")))
    assert publication["results"] == {
        p.name: digest(p) for p in job.result.iterdir() if p.suffix in {".csv", ".parquet"}
    }
    (inbox / f"{FEB}.csv").write_bytes((inbox / f"{JAN}.csv").read_bytes())
    other = s.advance(path, period=FEB, store=store, at=AT).periods[0]
    assert other.state == "blocked" and other.feeds[0].state == "duplicate"


def test_invalid_message_and_privacy(case, monkeypatch):
    from avk.runtime.errors import InputError

    def refuse(*args):
        raise InputError(f"policies_term: missing required columns at {case[2]} private-value")

    monkeypatch.setattr(s, "check", refuse)
    status = advance(case)
    assert status.state == "invalid"
    assert "policies_term" in status.message and "missing required columns" in status.message
    assert "private-value" not in str(status.as_dict())
    assert str(case[2]) not in str(status.as_dict())


def shorten(inbox, rows):
    feed = inbox / f"{JAN}.csv"
    feed.write_bytes(b"".join(feed.read_bytes().splitlines(keepends=True)[: rows + 1]))


def test_a_pending_restatement_can_be_replaced_or_withdrawn(case):
    path, store, inbox = case
    assert advance(case).state == "published"
    original = (inbox / f"{JAN}.csv").read_bytes()
    shorten(inbox, 6)
    s.restate(path, JAN, store=store, reason="First correction")
    shorten(inbox, 5)
    waiting = advance(case)
    assert waiting.state == "restated" and "accepted" in waiting.message
    (inbox / f"{JAN}.csv").write_bytes(original)
    assert advance(case).state == "published"  # the frozen file is back: nothing to restate
    shorten(inbox, 5)
    s.restate(path, JAN, store=store, reason="Second correction")
    s.restate(path, JAN, store=store, reason="Second correction")
    records = store / "schedules" / "close" / JAN / "records" / "v002"
    reasons = [json.loads(p.read_text())["reason"] for p in sorted(records.glob("change-*.json"))]
    assert reasons == ["First correction", "Second correction"]
    assert advance(case).published_version == "v002"
    assert json.loads((records / "publication.json").read_text())["reason"] == "Second correction"


def test_a_changed_file_does_not_stop_the_frozen_version(case, monkeypatch):
    with monkeypatch.context() as patch:
        stop_after(patch, s.service, "create_job")
        with pytest.raises(Crash):
            advance(case)
    shorten(case[2], 6)
    status = advance(case)
    assert (status.state, status.version, status.published_version) == ("restated", "v001", "v001")
    assert s.period_status(case[0], JAN, store=case[1], at=AT).state == "restated"


def test_decisions_do_not_wait_for_a_running_job(case, monkeypatch):
    path, store, inbox = case
    started, release = Event(), Event()
    original = s.service.work

    def slow(job, progress=None):
        if not started.is_set():
            assert job.claim_next(os.getpid())
            started.set()
            assert release.wait(60)
            raise s.JobError("the attempt ended elsewhere")
        return original(job, progress)

    monkeypatch.setattr(s.service, "work", slow)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(advance, case)
        try:
            assert started.wait(60)
            assert advance(case).state == "running"
            shorten(inbox, 6)
            s.restate(path, JAN, store=store, reason="Corrected census")
        finally:
            release.set()
        assert first.result().state == "running"


def test_an_abandoned_copy_is_removed(case, monkeypatch):
    folder = case[1] / "schedules" / "close" / JAN
    abandoned = folder / "tmpold.partial"
    abandoned.mkdir(parents=True)
    copy = abandoned / "policies.csv"
    copy.write_bytes(b"private")
    copy.chmod(0o444)
    assert advance(case).state == "published"
    assert not abandoned.exists()


@pytest.mark.parametrize("suffix", ["csv", "parquet"])
@pytest.mark.parametrize("check", ["rows", "bytes", "sha256", "totals"])
def test_ambiguous_controls(tmp_path, suffix, check):
    data = tmp_path / f"book.{suffix}"
    control = tmp_path / "check.json"
    if suffix == "csv":
        data.write_text("Sum Assured,Sum Assured\n2,1\n")
    else:
        pl.DataFrame({" Sum Assured": [2], "Sum Assured": [1]}).write_parquet(data)
    values = dict(rows=1, bytes=data.stat().st_size, sha256=digest(data), totals={"Sum Assured": 1})
    control.write_text(json.dumps({check: values[check]}))
    assert observe("book", JAN, data, control).partial


@pytest.mark.parametrize("damage", ["input", "result"])
def test_publication_integrity(case, monkeypatch, damage):
    from avk.runs import registry

    store = case[1]
    original = registry.run

    def altered(*args, **kwargs):
        feed = next((store / "schedules").rglob(f"{JAN}.csv"))
        data = feed.read_bytes()
        feed.chmod(0o600)
        shorten(feed.parent, 5)
        try:
            return original(*args, **kwargs)
        finally:
            feed.write_bytes(data)

    with monkeypatch.context() as patch:
        if damage == "input":
            patch.setattr(registry, "run", altered)
        stop_after(patch, s.service, "work")
        with pytest.raises(Crash):
            advance(case)
    result = store / "jobs" / next(job_ids(store)) / "result"
    if damage == "result":
        next(result.glob("*.csv")).unlink()
    assert advance(case).state == "invalid"
    assert not list(store.rglob("publication.json"))


@pytest.mark.parametrize("replacement", ["original", "different"])
def test_withdrawn_delivery(case, replacement):
    path, store, inbox = case
    feed = inbox / f"{JAN}.csv"
    data = feed.read_bytes()
    assert advance(case).state == "published"
    shorten(inbox, 5)
    s.restate(path, JAN, store=store, reason="Correction")
    feed.write_bytes(data)
    if replacement == "different":
        shorten(inbox, 6)
        assert advance(case).state == "restated"
    else:
        assert advance(case).state == "published"
    shorten(inbox, 5)
    assert advance(case).published_version == "v001"


def test_overlapping_publications(case, monkeypatch):
    path, store, inbox = case
    run_attempt = s.service._run_attempt
    later = []

    def overlap(*args):
        monkeypatch.setattr(s.service, "_run_attempt", run_attempt)
        shorten(inbox, 5)
        s.restate(path, JAN, store=store, reason="Correction")
        later.append(advance(case))
        return run_attempt(*args)

    monkeypatch.setattr(s.service, "_run_attempt", overlap)
    earlier = advance(case)
    assert earlier.published_version == "v002"
    first = store / "schedules" / "close" / JAN / "records" / "v001"
    assert json.loads((first / "publication.json").read_text())["supersedes"] is None
    assert later[0].state == "published"
    assert later[0].feeds[0].state == "ready"


def test_damaged_history(case):
    path, store, inbox = case
    assert advance(case).state == "published"
    index = next(store.rglob("index.json"))
    index.chmod(0o600)
    index.write_text("{")
    feb = inbox / f"{FEB}.csv"
    data = feb.read_bytes()
    feb.write_bytes((inbox / f"{JAN}.csv").read_bytes())
    duplicate = s.period_status(path, FEB, store=store, at=AT)
    feb.write_bytes(data)
    assert [p.state for p in s.advance(path, store=store, at=AT).periods] == [
        "invalid",
        "published",
    ]
    assert duplicate.feeds[0].state == "duplicate"


def test_recover_delivery_record(case):
    path, store, inbox = case
    assert advance(case).state == "published"
    record = next(store.rglob("deliveries.json"))
    original = record.read_bytes()
    (inbox / f"{FEB}.csv").write_bytes((inbox / f"{JAN}.csv").read_bytes())
    for missing in (True, False):
        if missing:
            record.unlink()
        else:
            record.write_text("{")
        assert s.period_status(path, FEB, store=store, at=AT).feeds[0].state == "duplicate"
        assert record.read_bytes() == original


@pytest.mark.parametrize("suffix", ["csv", "parquet"])
def test_trimmed_total(tmp_path, suffix):
    data = tmp_path / f"book.{suffix}"
    control = tmp_path / "check.json"
    frame = pl.DataFrame({" amount ": [1]})
    if suffix == "csv":
        frame.write_csv(data)
    else:
        frame.write_parquet(data)
    control.write_text(json.dumps({"totals": {"amount": 1}}))
    assert not observe("book", JAN, data, control).partial
