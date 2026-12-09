"""Assumption-set approvals end to end: version A is approved and a job runs on it, an
edited mortality rate makes version B, and A's approval is withdrawn. Governed runs refuse
B until it has its own approval and refuse A once withdrawn; a research run is labelled; a
replay of the first job gives its amounts, its decision and A's withdrawal. The same rules
through the API and the command line."""

import json
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

from avk.api import (
    GovernanceError,
    approval_history,
    approval_status,
    approve_assumption_set,
    assumption_set,
    job_governance,
    job_manifest,
    list_jobs,
    replay_governed_job,
    revoke_approval,
    submit_governed_job,
)
from avk.cli import main
from avk.runs.operator.governance import verify_read

from .conftest import change_cell

VALUED = date(2025, 12, 31)


def approve(book, register, **extra):
    options = {
        "by": "A. Approver",
        "products": ["TERM"],
        "bases": ["be"],
        "effective_from": date(2025, 1, 1),
        "register": register,
    }
    options.update(extra)
    return approve_assumption_set(book, **options)


def test_approve_change_revoke_through_the_api(book, tmp_path):
    register, store, custody = tmp_path / "approvals", tmp_path / "store", tmp_path / "custody"
    mortality = book.parent / "basis" / "mortality.csv"
    version_a = assumption_set(book)

    a = approve(book, register, name="term-basis", note="year-end basis")
    assert (a.decision_id, a.version, a.assumption_set) == (
        "d000001",
        "term-basis v1",
        version_a.digest,
    )
    assert "policies_term" not in {m.name for m in version_a.members}

    valued = submit_governed_job(book, basis="be", register=register, store=store, snapshot=custody)
    assert valued.status.state == "succeeded" and valued.verified
    label = job_manifest(valued.status.job_id, store=store)["governance"]
    assert label["mode"] == "governed" and label["decision"] == "d000001"
    assert label["version"] == "term-basis v1" and label["approver"] == "A. Approver"

    # An edited mortality rate: version B, a new digest that needs its own decision.
    original = change_cell(mortality)
    version_b = assumption_set(book)
    assert version_b.digest != version_a.digest
    jobs = len(list_jobs(store=store))
    with pytest.raises(GovernanceError, match="has never been approved"):
        submit_governed_job(book, basis="be", register=register, store=store)
    assert len(list_jobs(store=store)) == jobs  # refused before any job exists

    research = submit_governed_job(
        book, basis="be", mode="research", register=register, store=store
    )
    assert research.status.state == "succeeded"
    label = job_manifest(research.status.job_id, store=store)["governance"]
    assert (label["mode"], label["status"], label["decision"]) == ("research", "unapproved", None)

    revoked = revoke_approval(
        "d000001", by="B. Reviewer", reason="mortality withdrawn", register=register
    )
    assert revoked.revokes == "d000001" and revoked.action == "revoke"

    # Back to A's bytes: A is now revoked.
    mortality.write_bytes(original)
    assert assumption_set(book).digest == version_a.digest
    with pytest.raises(GovernanceError, match="revoked by B. Reviewer.*mortality withdrawn"):
        submit_governed_job(book, basis="be", register=register, store=store)

    # B approved in its own decision: a governed run of B goes ahead.
    change_cell(mortality)
    b = approve(book, register, name="term-basis")
    assert (b.decision_id, b.version) == ("d000003", "term-basis v2")
    assert submit_governed_job(book, basis="be", register=register, store=store).verified

    # Historical replay of A: the same amounts, the decision then and the revocation now.
    replay = replay_governed_job(custody / valued.status.job_id, store=store, register=register)
    assert replay.replay.identical, replay.replay.differences
    assert replay.original.decision == "d000001" and replay.original.status == "approved"
    assert replay.current.state == "revoked" and "d000002" in replay.current.reason
    governance = job_governance(valued.status.job_id, store=store, register=register)
    assert governance.label.decision == "d000001" and governance.current.state == "revoked"
    assert governance.problems == ()

    # As at a time between A's approval and its revocation, A was approved.
    between = a.decided_at + (revoked.decided_at - a.decided_at) / 2
    then = approval_status(
        version_a.digest,
        products=["TERM"],
        basis="be",
        valuation_date=VALUED,
        at=between,
        register=register,
    )
    assert then.state == "approved" and then.decision.decision_id == "d000001"
    assert [d.decision_id for d in approval_history(register=register)] == [
        "d000001",
        "d000002",
        "d000003",
    ]


def test_scope_basis_dates_and_products(book, tmp_path):
    register, store = tmp_path / "approvals", tmp_path / "store"
    approve(book, register, name="term-basis", effective_to=date(2025, 6, 30))
    with pytest.raises(
        GovernanceError, match="no approval covers TERM, basis be, valuation date 2025-12-31"
    ):
        submit_governed_job(book, basis="be", register=register, store=store)
    approve(book, register, bases=["be"], effective_from=date(2025, 7, 1))
    with pytest.raises(GovernanceError, match="basis reserving"):
        submit_governed_job(book, basis="reserving", register=register, store=store)
    with pytest.raises(GovernanceError, match="names the basis"):
        submit_governed_job(book, basis=None, register=register, store=store)
    assert submit_governed_job(book, basis="be", register=register, store=store).verified
    with pytest.raises(GovernanceError, match="TERM has bases"):
        approve(book, register, bases=["ifrs"])
    with pytest.raises(GovernanceError, match="before effective_from"):
        approve(book, register, effective_to=date(2024, 1, 1))
    with pytest.raises(GovernanceError, match="is registered as term-basis v1"):
        approve(book, register, name="another-name")
    status = approval_status(
        book, products=["TERM", "CREDIT_LIFE"], basis="be", valuation_date=VALUED, register=register
    )
    assert status.state == "unapproved"


def test_supersession_and_dated_revocation(book, tmp_path):
    register = tmp_path / "approvals"
    digest_a = assumption_set(book).digest
    a = approve(book, register, name="term-basis")
    change_cell(book.parent / "basis" / "lapse_rates_term.csv")
    b = approve(book, register, name="term-basis", supersedes=a.decision_id)
    scope = {"products": ["TERM"], "basis": "be", "valuation_date": VALUED, "register": register}
    superseded = approval_status(digest_a, **scope)
    assert superseded.state == "superseded" and b.decision_id in superseded.reason

    later = datetime.now(UTC) + timedelta(days=30)
    revoke_approval(
        b.decision_id, by="B. Reviewer", reason="review", effective=later, register=register
    )
    assert approval_status(book, **scope).state == "approved"
    assert approval_status(book, at=later + timedelta(seconds=1), **scope).state == "revoked"
    with pytest.raises(GovernanceError, match="was revoked by d000003"):
        revoke_approval(b.decision_id, by="C", reason="again", register=register)
    with pytest.raises(GovernanceError, match="is not an approval"):
        revoke_approval("d000003", by="C", reason="a revocation", register=register)
    # Decisions are files written once: nothing was replaced.
    assert sorted(p.name for p in (register / "decisions").iterdir()) == [
        "d000001.json",
        "d000002.json",
        "d000003.json",
    ]


def test_inputs_read_are_checked_against_the_set():
    members = [SimpleNamespace(name="mortality", sha256="a" * 64)]
    read = {
        "mortality": SimpleNamespace(role="table", sha256="b" * 64),
        "lapse_rates_term": SimpleNamespace(role="table", sha256="c" * 64),
        "policies_term": SimpleNamespace(role="table", sha256="d" * 64),
        "run_file": SimpleNamespace(role="run_file", sha256="e" * 64),
    }
    assert verify_read(read, members, [], ["TERM"]) == (
        "input lapse_rates_term was read but is not in the assumption set",
        "input mortality differs from the checked assumption set",
    )


def test_the_same_rules_through_the_command_line(book, tmp_path, capsys):
    register, store, custody = tmp_path / "approvals", tmp_path / "store", tmp_path / "custody"
    common = ["--register", str(register)]
    mortality = book.parent / "basis" / "mortality.csv"

    assert main(["approvals", "digest", str(book)]) == 0
    assert assumption_set(book).digest in capsys.readouterr().out
    assert (
        main(
            [
                "approvals",
                "approve",
                str(book),
                "--name",
                "term-basis",
                "--by",
                "A. Approver",
                "--product",
                "TERM",
                "--basis",
                "be",
                "--from",
                "2025-01-01",
                *common,
            ]
        )
        == 0
    )
    assert "d000001: approved term-basis v1" in capsys.readouterr().out

    submit = ["job", "submit", str(book), "--store", str(store), *common]
    assert main([*submit, "--governed", "--basis", "be", "--snapshot", str(custody)]) == 0
    out = capsys.readouterr().out
    assert "governed run on term-basis v1, basis be" in out and "approval d000001" in out
    job_a = next(
        line.split()[1]
        for line in out.splitlines()
        if line.startswith("job ") and "succeeded" in line
    )

    original = change_cell(mortality)
    assert main([*submit, "--governed", "--basis", "be"]) == 1
    assert "has never been approved" in capsys.readouterr().err
    assert main([*submit, "--research", "--basis", "be"]) == 0
    assert "research run" in capsys.readouterr().out

    assert (
        main(
            [
                "approvals",
                "revoke",
                "d000001",
                "--by",
                "B. Reviewer",
                "--reason",
                "mortality withdrawn",
                *common,
            ]
        )
        == 0
    )
    mortality.write_bytes(original)
    assert main([*submit, "--governed", "--basis", "be"]) == 1
    assert "revoked by B. Reviewer" in capsys.readouterr().err
    assert (
        main(
            [
                "approvals",
                "status",
                str(book),
                "--product",
                "TERM",
                "--basis",
                "be",
                "--date",
                "2025-12-31",
                *common,
            ]
        )
        == 1
    )
    assert "term-basis v1: revoked" in capsys.readouterr().out

    assert main(["job", "replay", str(custody / job_a), "--store", str(store), *common]) == 0
    out = capsys.readouterr().out
    assert (
        "original job: governed run on term-basis v1; then approval d000001 by A. Approver" in out
    )
    assert "now: revoked" in out and "inputs and results identical" in out
    assert main(["approvals", "job", job_a, "--store", str(store), "--json", *common]) == 0
    record = json.loads(capsys.readouterr().out)
    assert record["label"]["decision"] == "d000001" and record["current"]["state"] == "revoked"
    assert main(["approvals", "history", *common]) == 0
    history = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in history] == ["d000001", "d000002"]
