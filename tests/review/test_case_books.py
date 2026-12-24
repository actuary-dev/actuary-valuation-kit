"""A run whose case values a book of its own: its policies stay out of a pack, its tables count."""

import json
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path

import polars as pl
import pytest

from avk.api import job_result, submit_job
from avk.conformance import check_product
from avk.demo.generate import generate
from avk.review import replay_review_pack, write_review_pack
from avk.review.finished import FinishedRun, file_digest
from avk.review.recurring import compare_review_packs
from avk.review.trace import trace_run
from avk.runs.registry import run
from avk.runtime.errors import OutputError


@pytest.fixture(scope="module")
def finished(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Twelve policies in the base run and five others in the case, all with long numbers."""
    root = tmp_path_factory.mktemp("cases")
    run_file = generate(root / "book", "TERM", 17, 3)
    book = run_file.parent
    lines = (book / "policies.csv").read_text(encoding="utf-8").splitlines()
    for name, rows in (("base.csv", lines[1:13]), ("other book.csv", lines[13:18])):
        (book / name).write_text("\n".join([lines[0], *rows]) + "\n", encoding="utf-8")
    settings = json.loads(run_file.read_text(encoding="utf-8"))
    settings["Inputs"]["Replace"]["policies_term"]["Path"] = str(book / "base.csv")
    settings["Cases"] = [
        {
            "Name": "AltBook",
            "Overrides": {"Policy_Data": {"policies_term": str(book / "other book.csv")}},
        }
    ]
    settings |= {"Output_path": str(root / "output"), "Currency": "EUR"}
    run_file.write_text(json.dumps(settings), encoding="utf-8")
    run(run_file)
    yield root / "output"


@pytest.fixture
def copied(finished: Path, tmp_path: Path) -> Path:
    return Path(shutil.copytree(finished, tmp_path / "output"))


def text(pack: Path) -> str:
    files = (path for path in pack.rglob("*") if path.is_file() and path.suffix != ".parquet")
    return "\n".join(path.read_text(encoding="utf-8") for path in files)


def test_the_book_of_a_case_is_policy_data(finished: Path, tmp_path: Path) -> None:
    pack = write_review_pack(finished, tmp_path / "pack", include_basis=True)
    found = FinishedRun(finished)
    roles = {item.path.name: item.role for item in found.inputs}
    assert roles["base.csv"] == roles["other book.csv"] == "policy data"
    assert len(found.identifiers) == 17
    content = text(pack.folder)
    assert not [number for number in found.identifiers if number in content]
    counts = {c.name: (c.expected, c.found, c.status) for c in pack.controls}
    assert counts["Term, Base: policies written"] == (12, 12, "ties")
    assert counts["Term, AltBook: policies written"] == (5, 5, "ties")
    assert "currency" not in {finding.rule for finding in pack.findings}
    assert "Amounts: EUR." in content


def test_the_book_is_recognised_without_the_record_of_the_case(copied: Path) -> None:
    file = copied / "run_record.json"
    record = json.loads(file.read_text(encoding="utf-8"))
    del record["scope"]["case_inputs"]
    file.write_text(json.dumps(record), encoding="utf-8")
    roles = {item.path.name: item.role for item in FinishedRun(copied).inputs}
    assert roles["other book.csv"] == "policy data"


def test_a_missing_table_of_a_case_is_seen_twice(
    finished: Path, copied: Path, tmp_path: Path
) -> None:
    shutil.rmtree(copied / "AltBook")
    pack = write_review_pack(copied, tmp_path / "pack")
    (missing,) = [finding for finding in pack.findings if finding.rule == "output missing"]
    assert missing.severity == "blocker"
    assert "2 file(s)" in missing.message and "AltBook/TERM_AltBook_aggregate" in missing.message
    replay = replay_review_pack(pack.folder, finished.parent, tmp_path / "again")
    assert not replay.identical
    extra = [table.table for table in replay.tables if not table.identical]
    assert extra == [
        "AltBook/TERM_AltBook_aggregate_output",
        "AltBook/TERM_AltBook_seriatim_output",
    ]


def test_the_run_records_what_it_wrote(finished: Path, tmp_path: Path) -> None:
    record = json.loads((finished / "run_record.json").read_text(encoding="utf-8"))
    tables = {path.relative_to(finished).as_posix(): path for path in finished.rglob("*.csv")}
    assert record["outputs"] == {
        name: {"bytes": path.stat().st_size, "sha256": file_digest(path)}
        for name, path in sorted(tables.items())
    }
    pack = write_review_pack(finished, tmp_path / "pack")
    assert not [finding for finding in pack.findings if finding.rule.startswith("output ")]


def test_a_figure_edited_after_the_run_is_a_blocker(copied: Path, tmp_path: Path) -> None:
    file = copied / "TERM_Base_aggregate_output.csv"
    lines = file.read_text(encoding="utf-8").splitlines()
    column = lines[0].split(",").index("MCEV_BEL_BE")
    cells = lines[2].split(",")
    cells[column] = ("1" if cells[column][0] != "1" else "2") + cells[column][1:]
    lines[2] = ",".join(cells)
    file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    pack = write_review_pack(copied, tmp_path / "pack")
    (found,) = [finding for finding in pack.findings if finding.rule == "output changed"]
    assert found.severity == "blocker" and found.message.endswith("TERM_Base_aggregate_output.")
    traced = trace_run(copied, product="TERM", measure="MCEV_BEL_BE")
    assert "Changed after the run wrote it: TERM_Base_aggregate_output.csv." in traced.notes


def test_a_table_of_another_run_is_left_out(copied: Path, tmp_path: Path) -> None:
    shutil.copyfile(
        copied / "TERM_Base_aggregate_output.csv", copied / "TERM_Older_aggregate_output.csv"
    )
    pack = write_review_pack(copied, tmp_path / "pack")
    (found,) = [finding for finding in pack.findings if finding.rule == "output added"]
    assert found.severity == "review" and "TERM_Older_aggregate_output" in found.message
    assert not list(pack.folder.rglob("*Older*"))
    assert "TERM,Older" not in (pack.folder / "results.csv").read_text(encoding="utf-8")


def test_a_product_check_must_cover_the_case(finished: Path, tmp_path: Path) -> None:
    checked = check_product(FinishedRun(finished).record["run_file"], policies=5).as_dict()
    file = tmp_path / "check.json"
    for name, findings, covered in (
        ("whole", checked["findings"], True),
        ("base", [f for f in checked["findings"] if f["case"] == "Base"], False),
    ):
        file.write_text(json.dumps(checked | {"findings": findings}), encoding="utf-8")
        pack = write_review_pack(finished, tmp_path / name, product_check=file)
        told = [f.message for f in pack.findings if f.rule == "product not checked"]
        assert told == (
            [] if covered else ["The product check does not cover Term in case AltBook."]
        )


def test_an_earlier_pack_in_another_currency_is_not_subtracted(
    finished: Path, copied: Path, tmp_path: Path
) -> None:
    file = copied / "run_record.json"
    record = json.loads(file.read_text(encoding="utf-8").replace('"EUR"', '"USD"'))
    file.write_text(json.dumps(record), encoding="utf-8")
    prior = write_review_pack(copied, tmp_path / "prior")
    new = write_review_pack(finished, tmp_path / "new")
    changes = compare_review_packs(prior.folder, new.folder)
    money = [row for row in changes.results if row.units.startswith("EUR")]
    assert money and all(row.change is None for row in money)
    assert all("USD" in row.units and row.value == row.prior for row in money)


# A run without policy-level tables --------------------------------------------------------


@pytest.fixture
def totals_only(written_run: Callable[..., Path], tmp_path: Path) -> Callable[..., Path]:
    """A run that wrote book totals only, with the policy file it read."""

    def make(name: str, *, recorded: bool = True) -> Path:
        policies = tmp_path / f"{name} policies.csv"
        pl.DataFrame({"Policy Number": ["POL123456", "POL123457"]}).write_csv(policies)
        digest = file_digest(policies)
        inputs = {str(policies): {"sha256": digest, "role": "table"}} if recorded else {}
        settings = {
            "Run_Type": "Valuation",
            "Valuation_Date": "2025-12-31",
            "Projection_Term": 1,
            "Products_to_run": ["TERM"],
            "Output_path": "output",
            "Output_seriatim_cf_flag": 0,
            "Batch_Size": 1024,
            "fiscal_start_month": 4,
            "Inputs": {"Replace": {"policies_term": {"Path": str(policies)}}},
        }
        book = {"Projection_Step": [1], "MCEV_BEL_BE": [1.0]}
        return written_run(name, book, inputs=inputs, settings=settings)

    return make


def test_a_note_that_names_a_policy_is_left_out(
    totals_only: Callable[..., Path], tmp_path: Path
) -> None:
    folder = totals_only("run")
    (folder / "main.log").write_text(
        "Policy POL123456 has no lapse rate.\nA table was read twice.\n", encoding="utf-8"
    )
    pack = write_review_pack(folder, tmp_path / "pack")
    notes = [finding.message for finding in pack.findings if finding.rule == "run note"]
    assert notes[0] == "A table was read twice." and "1 note(s)" in notes[1]
    assert "POL123456" not in text(pack.folder)


def test_notes_are_left_out_when_the_policy_numbers_are_not_known(
    totals_only: Callable[..., Path], tmp_path: Path
) -> None:
    folder = totals_only("run", recorded=False)
    (folder / "main.log").write_text("Policy POL123456 has no lapse rate.\n", encoding="utf-8")
    pack = write_review_pack(folder, tmp_path / "pack")
    (note,) = [finding.message for finding in pack.findings if finding.rule == "run note"]
    assert "could name a policy" in note
    assert "POL123456" not in text(pack.folder)


@pytest.mark.parametrize("place", ["title", "prepared_by", "table"])
def test_a_policy_number_anywhere_else_is_refused(
    totals_only: Callable[..., Path], tmp_path: Path, place: str
) -> None:
    folder = totals_only("run")
    named = {}
    if place == "table":
        pl.DataFrame({"Amount": [1.0]}).write_csv(folder / "POL123456.csv")
    else:
        named[place] = "About POL123456.pdf"
    with pytest.raises(OutputError, match="would show a policy number"):
        write_review_pack(folder, tmp_path / "pack", **named)
    assert not (tmp_path / "pack").exists()


def test_a_file_at_the_root_is_a_local_path(
    totals_only: Callable[..., Path], tmp_path: Path
) -> None:
    folder = totals_only("run")
    (folder / "main.log").write_text(
        "Read /valuations.csv once. Lapses are 2 /month and and/or.\n", encoding="utf-8"
    )
    pack = write_review_pack(folder, tmp_path / "pack")
    written = json.loads((pack.folder / "findings.json").read_text(encoding="utf-8"))
    notes = [finding["message"] for finding in written if finding["rule"] == "run note"]
    assert notes == ["Read <path> once. Lapses are 2 /month and and/or."]


def test_a_table_the_record_never_listed_is_still_missed(copied: Path, tmp_path: Path) -> None:
    """A record that lists its files must still list one for every product and case."""
    shutil.rmtree(copied / "AltBook")
    file = copied / "run_record.json"
    record = json.loads(file.read_text(encoding="utf-8"))
    record["outputs"] = {k: v for k, v in record["outputs"].items() if "AltBook" not in k}
    file.write_text(json.dumps(record), encoding="utf-8")
    pack = write_review_pack(copied, tmp_path / "pack")
    (missing,) = [finding for finding in pack.findings if finding.rule == "output missing"]
    assert missing.severity == "blocker" and "Term, AltBook (aggregate" in missing.message


def test_every_table_of_a_job_is_watched(finished: Path, tmp_path: Path) -> None:
    """A job types some tables after the run has closed its record; both forms count."""
    store = tmp_path / "store"
    job = submit_job(FinishedRun(finished).record["run_file"], store=store)
    folder = job_result(job.job_id, store=store).folder
    assert folder is not None
    assert not any(FinishedRun(folder).outputs_kept.values())
    impact = folder / "cases_impact.parquet"
    pl.read_parquet(impact).with_columns(pl.lit(1).alias("extra")).write_parquet(impact)
    (folder / "TERM_Base_aggregate_output.parquet").unlink()
    kept = FinishedRun(folder).outputs_kept
    assert kept["changed"] == ("cases_impact",)
    assert kept["missing"] == ("TERM_Base_aggregate_output.parquet",)


@pytest.mark.parametrize("imported", ["EUR", "GBP"])
def test_an_import_is_compared_with_its_own_book(
    copied: Path, tmp_path: Path, imported: str
) -> None:
    """A case in another currency says nothing about the policies that were imported."""
    file = copied / "run_record.json"
    record = json.loads(file.read_text(encoding="utf-8"))
    record["scope"]["case_inputs"]["AltBook"]["currencies"] = {"TERM": "USD"}
    file.write_text(json.dumps(record), encoding="utf-8")
    rows = {"source": 12, "blank": 0, "excluded": 0, "rejected": 0, "written": 12}
    book = {
        "schema": "avk.import/1",
        "product": "TERM",
        "policy_table": "policies_term",
        "source": {"name": "extract.csv", "size": 1, "sha256": "0" * 64},
        "currency": imported,
        "rows": rows,
        "totals": [],
        "output": {"file": "policies_term.parquet", "sha256": "0" * 64},
    }
    (tmp_path / "import.json").write_text(json.dumps(book), encoding="utf-8")
    pack = write_review_pack(copied, tmp_path / "pack", import_record=tmp_path / "import.json")
    told = [(c.expected, c.found) for c in pack.controls if c.name == "Import: currency"]
    assert told == ([] if imported == "EUR" else [("GBP", "EUR")])


def test_a_folder_used_again_does_not_show_the_earlier_job(finished: Path, tmp_path: Path) -> None:
    """The typed tables and the manifest of the earlier job stay; the run wrote new CSV files."""
    file = tmp_path / "again.json"
    settings = json.loads(Path(FinishedRun(finished).record["run_file"]).read_text("utf-8"))
    file.write_text(json.dumps(settings), encoding="utf-8")
    store = tmp_path / "store"
    folder = job_result(submit_job(file, store=store).job_id, store=store).folder
    assert folder is not None
    used = Path(shutil.copytree(folder, tmp_path / "used"))
    settings |= {"Projection_Term": settings["Projection_Term"] - 1, "Output_path": str(used)}
    file.write_text(json.dumps(settings), encoding="utf-8")
    run(file)
    again = FinishedRun(used)
    assert not again.outputs_kept["changed"] and not again.outputs_kept["missing"]
    earlier = FinishedRun(folder).record["outputs"]
    renewed = {
        table.name: table.source.suffix
        for table in again.tables
        if again.record["outputs"][f"{table.name}.csv"] != earlier[f"{table.name}.csv"]
    }
    assert "TERM_Base_aggregate_output" in renewed and set(renewed.values()) == {".csv"}


def test_a_case_named_like_a_table_keeps_its_tables(finished: Path, tmp_path: Path) -> None:
    file = tmp_path / "named.json"
    settings = json.loads(Path(FinishedRun(finished).record["run_file"]).read_text("utf-8"))
    higher = {"mortality": {"Multiplicative": 1.15}}
    settings["Cases"] = [{"Name": "High_aggregate", "Shocks": higher}]
    settings |= {"Output_seriatim_cf_flag": 1, "Output_path": str(tmp_path / "out")}
    file.write_text(json.dumps(settings), encoding="utf-8")
    run(file)
    found = FinishedRun(tmp_path / "out")
    kinds = {table.kind for table in found.tables if table.case == "High_aggregate"}
    assert kinds == {"aggregate", "seriatim", "policy months"}
    pack = write_review_pack(tmp_path / "out", tmp_path / "pack")
    assert "output missing" not in {finding.rule for finding in pack.findings}


def test_the_changes_by_case_are_missed(copied: Path, tmp_path: Path) -> None:
    (copied / "cases_impact.csv").unlink()
    file = copied / "run_record.json"
    record = json.loads(file.read_text(encoding="utf-8"))
    del record["outputs"]["cases_impact.csv"]
    file.write_text(json.dumps(record), encoding="utf-8")
    pack = write_review_pack(copied, tmp_path / "pack")
    (missing,) = [finding for finding in pack.findings if finding.rule == "output missing"]
    assert "the changes by case" in missing.message
