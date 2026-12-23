"""A pack written from two real runs: complete, private, unsigned, verifiable, rebuildable."""

import csv
import hashlib
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from avk.review import pack as pack_module
from avk.review import replay_review_pack, verify_review_pack, write_review_pack
from avk.review.finished import FinishedRun
from avk.runtime.errors import InputError, OutputError

type Runs = tuple[Path, Path]


def content(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def read(pack: Path, name: str) -> Any:
    return json.loads((pack / name).read_text(encoding="utf-8"))


def rows(pack: Path, name: str) -> list[dict[str, str]]:
    with (pack / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def import_record(run: Path) -> dict[str, Any]:
    """What a policy import of the run's own policy file would have recorded."""
    item = next(i for i in FinishedRun(run).inputs if i.name == "policies_term")
    assured = float(pl.read_csv(item.path, infer_schema_length=None)["Sum Assured"].sum())
    return {
        "schema": "avk.import/1",
        "product": "TERM",
        "policy_table": "policies_term",
        "source": {"name": "extract.csv", "size": 1, "sha256": "0" * 64},
        "valuation_date": "2025-12-31",
        "currency": "INR",
        "mapping": {"name": "legacy", "version": 2, "digest": "1" * 64, "confirmed_by": "B. Lee"},
        "rows": {"source": 15, "blank": 1, "excluded": 0, "rejected": 2, "written": 12},
        "accept_rejected": "Total lines",
        "totals": [
            {
                "field": "Sum Assured",
                "unit": "lakh",
                "source": assured / 1e5 + 7,
                "excluded": 0.0,
                "rejected": 7.0,
                "accepted": assured / 1e5,
                "unreadable_rows": 0,
                "written": assured,
                "written_unit": "currency units",
            }
        ],
        "findings": [],
        "output": {"file": "policies_term.parquet", "sha256": item.sha256},
    }


@pytest.fixture(scope="module")
def pair(runs: Runs, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One pack of run B read against run A, with its import, its basis and a zip."""
    folder = tmp_path_factory.mktemp("pair")
    (folder / "import.json").write_text(json.dumps(import_record(runs[1])), encoding="utf-8")
    before = [content(run) for run in runs]
    pack = write_review_pack(
        runs[1],
        folder / "pack",
        other=runs[0],
        import_record=folder / "import.json",
        title="Year end <b>Term</b>",
        prepared_by="A. Actuary",
        include_basis=True,
        archive=True,
    )
    assert [content(run) for run in runs] == before
    assert sorted(path.name for path in folder.iterdir()) == ["import.json", "pack", "pack.zip"]
    assert pack.archive == folder / "pack.zip"
    return pack.folder


def test_the_pack_is_complete_and_both_forms_verify(pair: Path) -> None:
    overview = read(pair, "review-pack.json")
    assert set(overview["files"]) | {"manifest.json"} == set(content(pair))
    folder, archive = verify_review_pack(pair), verify_review_pack(pair.with_name("pack.zip"))
    assert folder.ok and folder == archive
    alone = subprocess.run(
        [sys.executable, "-I", "-B", str(pair / "verify_pack.py")], capture_output=True, text=True
    )
    assert alone.returncode == 0 and str(folder.digest) in alone.stdout


def test_no_policy_path_or_approval_is_in_it(pair: Path, runs: Runs) -> None:
    numbers = {n for run in runs for n in FinishedRun(run).identifiers}
    assert len(numbers) == 14
    for path in pair.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert not [n for n in numbers if n in text], path.name
            assert str(runs[0].parent) not in text.replace("\\\\", "\\"), path.name
    decisions = read(pair, "decisions.json")
    assert {(d["state"], d["by"], d["at"]) for d in decisions} == {("open", None, None)}
    assert [d["role"] for d in decisions[-3:]] == [
        "preparer",
        "independent reviewer",
        "person accountable for the results",
    ]
    assert "This pack records no approval" in (pair / "report.html").read_text(encoding="utf-8")


def test_the_report_is_safe_and_needs_nothing_else(pair: Path) -> None:
    report = (pair / "report.html").read_text(encoding="utf-8")
    assert "Year end &lt;b&gt;Term&lt;/b&gt;" in report and "<b>" not in report
    for unwanted in ("<script", "http://", "https://", "src=", "@import", "url("):
        assert unwanted not in report
    for section in ("What was valued", "What needs attention", "Control totals", "Results"):
        assert f"<h2>{section}</h2>" in report
    assert "12 of" not in report or "control totals tie" in report


def test_differences_movement_and_changed_inputs(pair: Path) -> None:
    (counts,) = read(pair, "policies.json")
    assert [counts[k] for k in ("a", "left", "entered", "continuing", "b")] == [12, 2, 2, 10, 12]
    moves = rows(pair, "movement.csv")
    assert {"MCEV_bel_BE", "MCEV_pvfp_BE"} <= {move["measure"] for move in moves}
    for move in moves:
        a, left, entered, kept, b = (
            float(move[k]) for k in ("a", "left", "entered", "continuing_change", "b")
        )
        assert a - left + entered + kept == pytest.approx(b, rel=1e-9, abs=1e-6)
    inputs = {row["name"]: row for row in rows(pair, "inputs.csv")}
    changed = {name for name, row in inputs.items() if row["against_a"] == "changed"}
    assert changed == {"run file", "policies_term", "lapse_rates_term"}
    assert inputs["policies_term"]["sha256"] != inputs["policies_term"]["sha256_in_a"]
    assert any("lapse" in f["message"] for f in read(pair, "findings.json"))


def test_the_import_reconciles_to_the_run(pair: Path) -> None:
    controls = {c["name"]: c["status"] for c in read(pair, "controls.json")}
    assert len(controls) > 8 and set(controls.values()) == {"ties"}
    assert "Import: Sum Assured in the policy file" in controls
    messages = " ".join(f["message"] for f in read(pair, "findings.json"))
    assert "2 source row(s) were rejected" in messages and "Reason given: Total lines." in messages
    assert "does not record the currency" not in messages


def test_an_import_of_another_book_does_not_tie(runs: Runs, tmp_path: Path) -> None:
    record = import_record(runs[0])
    record["totals"][0]["written"] += 1
    (tmp_path / "import.json").write_text(json.dumps(record), encoding="utf-8")
    pack = write_review_pack(runs[1], tmp_path / "pack", import_record=tmp_path)
    failed = {c.name for c in pack.controls if c.status == "does not tie"}
    assert {"Import: policy file valued", "Import: Sum Assured in the policy file"} <= failed
    assert pack.findings[0].severity == "blocker"
    record["product"] = "CREDIT_LIFE"
    (tmp_path / "import.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(InputError, match="holds CREDIT_LIFE policies"):
        write_review_pack(runs[1], tmp_path / "other", import_record=tmp_path)


def test_a_policy_number_in_a_title_is_refused_and_a_path_is_hidden(
    runs: Runs, tmp_path: Path
) -> None:
    number = min(FinishedRun(runs[1]).identifiers)
    with pytest.raises(OutputError) as refused:
        write_review_pack(runs[1], tmp_path / "pack", title=f"Query about {number}.")
    assert "policy number" in str(refused.value) and number not in str(refused.value)
    assert not list(tmp_path.iterdir())
    pack = write_review_pack(runs[1], tmp_path / "pack", title=r"Book in C:\Users\someone\book.csv")
    title = read(pack.folder, "review-pack.json")["title"]
    assert title.startswith("Book in <path>") and "someone" not in title


def test_places_a_pack_cannot_go(runs: Runs, tmp_path: Path) -> None:
    (tmp_path / "used").mkdir()
    (tmp_path / "used" / "note.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(InputError, match="already holds files"):
        write_review_pack(runs[1], tmp_path / "used")
    with pytest.raises(InputError, match="same folder"):
        write_review_pack(runs[1], tmp_path / "pack", other=runs[1] / "output")
    with pytest.raises(InputError, match="outside the output folder"):
        write_review_pack(runs[1], runs[1] / "output" / "pack")
    assert [path.name for path in tmp_path.rglob("*")] == ["used", "note.txt"]


def test_equal_packs_have_equal_digests(
    runs: Runs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime

    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "Clock":
            return cls(2026, 1, 5, 9, 0, tzinfo=UTC)

    monkeypatch.setattr(pack_module, "datetime", Clock)
    first = write_review_pack(runs[1], tmp_path / "one", archive=True)
    second = write_review_pack(runs[1], tmp_path / "two", archive=True)
    assert first.digest == second.digest
    assert first.archive is not None and second.archive is not None
    assert first.archive.read_bytes() == second.archive.read_bytes()


def test_the_run_is_rebuilt_from_renamed_inputs(pair: Path, runs: Runs, tmp_path: Path) -> None:
    sealed = content(pair)
    inputs = tmp_path / "sent by post"
    inputs.mkdir()
    with pytest.raises(InputError, match=r"1 input\(s\) were not found .*policies_term"):
        replay_review_pack(pair, inputs, tmp_path / "rebuilt")  # the basis is in the pack
    assert not (tmp_path / "rebuilt").exists()
    policies = next(i for i in FinishedRun(runs[1]).inputs if i.name == "policies_term")
    shutil.copy(policies.path, inputs / "something.bin")
    result = replay_review_pack(pair.with_name("pack.zip"), inputs, tmp_path / "rebuilt")
    assert result.identical and result.tables and not result.notes
    assert content(pair) == sealed


def test_a_changed_pack_is_not_rebuilt(
    pair: Path, tmp_path: Path, copied: Callable[[int], Path]
) -> None:
    changed = Path(shutil.copytree(pair, tmp_path / "changed"))
    (changed / "results.csv").write_text("nothing", encoding="utf-8")
    assert verify_review_pack(changed).problems == ("results.csv was changed",)
    with pytest.raises(InputError, match="not as recorded"):
        replay_review_pack(changed, tmp_path, tmp_path / "rebuilt")


def test_a_changed_input_is_named_and_not_copied(
    runs: Runs, tmp_path: Path, copied: Callable[[int], Path]
) -> None:
    folder = copied(1)
    path = folder / "output" / "run_record.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    name = next(key for key in record["inputs"] if key.endswith("mortality.csv"))
    record["inputs"][name]["sha256"] = "0" * 64
    path.write_text(json.dumps(record), encoding="utf-8")
    pack = write_review_pack(folder, tmp_path / "pack", include_basis=True)
    rules = {finding.rule: finding.message for finding in pack.findings}
    assert "mortality" in rules["input changed"] and "mortality" in rules["basis not copied"]
    assert not (pack.folder / "run" / "inputs" / "mortality.csv").exists()


@pytest.mark.parametrize("name", ["TERM_Base_output.csv", "extract.csv"])
def test_a_table_with_a_row_per_policy_never_enters_a_pack(
    copied: Callable[[int], Path], tmp_path: Path, name: str
) -> None:
    folder = copied(0)
    run = FinishedRun(folder)
    rows = {"Policy_Number": ["A-1", "A-1"], "Projection_Step": [0, 1], "amount": [1.0, 2.0]}
    pl.DataFrame(rows).write_csv(run.folder / name)
    pack = write_review_pack(folder, tmp_path / "pack")
    assert not [path for path in pack.folder.rglob("*") if path.name == name]
    (added,) = [finding for finding in pack.findings if finding.rule == "output added"]
    assert Path(name).stem in added.message
    # An older record does not list what the run wrote: the table counts as one of the run.
    record = json.loads((run.folder / "run_record.json").read_text(encoding="utf-8"))
    del record["outputs"]
    (run.folder / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    pack = write_review_pack(folder, tmp_path / "older pack")
    assert not [path for path in pack.folder.rglob("*") if path.name == name]
    listed = {t["table"] for t in FinishedRun(folder).scope()["policy_level_tables"]}
    assert Path(name).stem in listed
