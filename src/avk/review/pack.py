"""Write a review pack for one finished run, or for a run read against a reference run."""

import hashlib
import json
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import asdict, astuple, dataclass, fields
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from typing import Any
from zipfile import ZIP_STORED, ZipFile, ZipInfo

import polars as pl

from avk.review import verify_pack
from avk.review.contents import Contents, csv_text
from avk.review.controls import (
    ControlTotal,
    import_controls,
    read_import_record,
    run_controls,
    same,
)
from avk.review.figures import Difference, Figure, Movement, differences, movements, results
from avk.review.findings import (
    Decision,
    Finding,
    control_findings,
    currency_finding,
    import_findings,
    open_decisions,
    ordered,
    output_findings,
    pair_findings,
    run_findings,
)
from avk.review.finished import (
    POLICY_LEVEL,
    FinishedRun,
    Input,
    classified,
    file_digest,
    file_name,
)
from avk.review.ifrs17 import HEADER, SECTION, ifrs17_section
from avk.review.product_check import product_check_findings, read_product_check, shown
from avk.review.rebuild import INPUTS, RUN_FILE, input_file, portable_settings
from avk.review.report import NO_APPROVAL, render
from avk.runs.pairing import pair_checks, recorded_currency
from avk.runtime.errors import InputError, OutputError
from avk.runtime.progress import replace_file

SCHEMA = "avk.review-pack/1"
_IFRS17 = "ifrs17.csv"
_EPOCH = (2020, 1, 1, 0, 0, 0)  # one time stamp for every zipped file: equal content, equal bytes
_README = """\
Review pack: {title}

READ
  Open report.html in a browser. It needs no internet connection.
  results.csv, differences.csv and movement.csv hold the figures behind it.

CHECK THAT NOTHING CHANGED
  avk pack verify <this folder or zip>
  or, with Python 3.9 or later and nothing else:  python verify_pack.py
  Compare the pack digest it prints with the one you received another way. If you do not
  trust the sender, use your own copy of the checker.

REBUILD THE RUN
  {rebuild}

WHAT IS NOT HERE
  Policy rows and policy numbers. scope.json lists the policy-level tables with their
  SHA-256, so you can ask for them and check what you receive.
  {basis}

APPROVAL
  {approval}
"""


@dataclass(frozen=True)
class ReviewPack:
    """A written pack: where it is, its digest and what a person must still look at."""

    folder: Path
    archive: Path | None
    digest: str
    findings: tuple[Finding, ...]
    controls: tuple[ControlTotal, ...]
    decisions: tuple[Decision, ...]


@dataclass(frozen=True)
class PackVerification:
    """Whether every file of a pack is as recorded, and each problem found."""

    ok: bool
    digest: str | None
    files: int
    problems: tuple[str, ...]


def _ifrs17_problems(pack: Path) -> list[str]:
    """The IFRS 17 section worked out again from the tables in the same pack."""
    try:
        overview = json.loads((pack / "review-pack.json").read_text(encoding="utf-8"))
        written = overview.get("ifrs17")
        if written is None:
            return []
        if written != SECTION:
            return [f"The IFRS 17 section ({written}) needs another version of AVK to check it."]
        scope = json.loads((pack / "scope.json").read_text(encoding="utf-8"))["runs"][-1]
        codes = [item["product"] for item in scope["products"]]
        section = ifrs17_section(classified(pack / "tables", codes, scope["cases"]))
        if section is None:
            return ["The tables behind the IFRS 17 section are not in this pack."]
        problems = []
        if (pack / _IFRS17).read_text(encoding="utf-8") != csv_text(HEADER, section.rows()):
            problems.append(f"{_IFRS17} does not follow from the tables in this pack.")
        shown = json.loads((pack / "findings.json").read_text(encoding="utf-8"))
        problems += [
            f"findings.json leaves out a finding of the IFRS 17 section: {finding.rule}."
            for finding in section.findings
            if asdict(finding) not in shown
        ]
        return problems
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        return [f"The IFRS 17 section cannot be worked out again ({type(error).__name__})."]
    except pl.exceptions.PolarsError as error:
        return [f"The IFRS 17 tables cannot be read again ({type(error).__name__})."]


def _worked_out_again(path: Path) -> list[str]:
    if path.is_dir():
        return _ifrs17_problems(path)
    with TemporaryDirectory(prefix="avk-pack-") as folder, ZipFile(path) as archive:
        for name in archive.namelist():
            if "/" not in name or name.startswith("tables/"):
                archive.extract(name, folder)
        return _ifrs17_problems(Path(folder))


def verify_review_pack(path: str | Path) -> PackVerification:
    """Check a pack folder or zip against its own manifest, offline.

    When every file is as recorded, the IFRS 17 section is worked out again from the tables in
    the pack, so a pack that was changed and sealed again still fails.
    """
    digest, files, problems = verify_pack.check(path)
    if not problems:
        problems = _worked_out_again(Path(path))
    return PackVerification(not problems, digest, files, tuple(problems))


def _against(inputs: Sequence[Input], other: FinishedRun | None) -> dict[str, str]:
    if other is None:
        return {}
    before = {item.name: item.sha256 for item in other.inputs}
    return {
        item.name: "not in A"
        if item.name not in before
        else ("same" if before[item.name] == item.sha256 else "changed")
        for item in inputs
    }


_INPUT_COLUMNS = ("name", "file", "role", "sha256", "against_a", "sha256_in_a")


def _input_rows(run: FinishedRun, other: FinishedRun | None) -> list[dict[str, Any]]:
    against = _against(run.inputs, other)
    before = {} if other is None else {item.name: item.sha256 for item in other.inputs}
    rows = [
        {
            "name": item.name,
            "file": file_name(item.path),
            "role": item.role,
            "sha256": item.sha256,
            "against_a": against.get(item.name, ""),
            "sha256_in_a": before.get(item.name, ""),
        }
        for item in run.inputs
    ]
    if other is not None:
        here = {item.name for item in run.inputs}
        rows += [
            {
                "name": item.name,
                "file": file_name(item.path),
                "role": item.role,
                "sha256": "",
                "against_a": "only in A",
                "sha256_in_a": item.sha256,
            }
            for item in other.inputs
            if item.name not in here
        ]
    return rows


def _recorded_approval(run: FinishedRun) -> dict[str, Any] | None:
    """The assumption approval a job recorded when it was submitted: a fact about the past."""
    try:
        manifest = json.loads((run.folder / "manifest.json").read_text(encoding="utf-8"))
        label = manifest["governance"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(label, dict):
        return None
    names = ("mode", "basis", "assumption_set", "version", "status", "decision", "decided_at")
    return {name: label.get(name) for name in names}


def _tables(contents: Contents, run: FinishedRun, prefix: str) -> list[str]:
    names = []
    for table in run.tables:
        if table.kind in POLICY_LEVEL:
            continue
        for path in table.files:
            name = path.relative_to(run.folder).as_posix()
            contents.copy(prefix + name, f"{table.kind} table, as the run wrote it", path)
            names.append(name)
    return names


def _basis(contents: Contents, run: FinishedRun) -> tuple[list[Finding], int]:
    """Copies of the assumption tables; never policy data, never a file that changed since."""
    left_out, copied = [], 0
    for item in run.inputs:
        if item.role == "policy data" or item.role == "run file":
            continue
        if item.state != "same":
            left_out.append(item.name)
            continue
        name = "run/" + input_file(item.name, item.path.suffix.lower())
        about = f"input {item.name}, as the run read it"
        if item.path.suffix.lower() in (".csv", ".parquet"):
            contents.copy(name, about, item.path)
        else:
            content = item.path.read_text(encoding="utf-8-sig")
            contents.text(name, about, content, checked=(item.name, content))
        copied += 1
    if not left_out:
        return [], copied
    return [
        Finding(
            "basis not copied",
            "review",
            f"{len(left_out)} assumption file(s) are not in the pack because they are no longer "
            f"the ones the run read: {', '.join(left_out)}.",
            "Send the files with the recorded SHA-256 separately.",
            "inputs",
        )
    ], copied


def _rows(items: Sequence[Figure | Difference | Movement]) -> list[tuple[Any, ...]]:
    return [astuple(item) for item in items]


def _names(kind: type[Any]) -> list[str]:
    return [field.name for field in fields(kind)]


def _seal(folder: Path) -> str:
    entries = [
        {
            "path": path.relative_to(folder).as_posix(),
            "sha256": file_digest(path),
            "size": path.stat().st_size,
        }
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    ]
    entries.sort(key=lambda entry: str(entry["path"]))
    digest = hashlib.sha256(verify_pack.canonical(entries)).hexdigest()
    record = {"schema": verify_pack.SCHEMA, "pack_digest": digest, "files": entries}
    (folder / verify_pack.MANIFEST).write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return digest


def _zip(folder: Path, target: Path) -> None:
    with ZipFile(target, "w", ZIP_STORED) as archive:
        for path in sorted(folder.rglob("*"), key=lambda p: p.relative_to(folder).as_posix()):
            if path.is_file():
                info = ZipInfo(path.relative_to(folder).as_posix(), _EPOCH)
                info.external_attr = 0o644 << 16
                info.create_system = 3
                archive.writestr(info, path.read_bytes())


def _build(
    folder: Path,
    run: FinishedRun,
    other: FinishedRun | None,
    record: Mapping[str, Any] | None,
    checked: Mapping[str, Any] | None,
    title: str,
    prepared_by: str,
    include_basis: bool,
) -> tuple[str, list[Finding], list[ControlTotal], list[Decision]]:
    known = dict(run.scrub.known)
    if other is not None:
        for path, token in other.scrub.known.items():
            known.setdefault(path, token)
    scrub = type(run.scrub)()
    scrub.known = known
    people = run.identifiers | (other.identifiers if other is not None else frozenset())
    contents = Contents(folder, scrub, people)
    created = datetime.now(UTC).isoformat(timespec="seconds")
    title = contents.clean(title) or "Valuation review pack"
    imported = None if record is None else record.get("currency")
    currency = recorded_currency(run.record, run.codes) or imported

    figures = results(run)
    controls = run_controls(run) + ([] if record is None else import_controls(run, record))
    valued = None if record is None else run.currency(str(record["product"]), "Base")
    if imported and valued and valued != imported:
        note = "The currency the import recorded against the currency of the book the run valued."
        controls.append(same("Import: currency", imported, valued, note))
    findings = [*control_findings(controls), *run_findings(run, figures)]
    measured = ifrs17_section(run.tables)
    if measured is not None:
        findings += measured.findings
    if record is not None:
        findings += import_findings(record)
    if checked is not None:
        findings += product_check_findings(run, checked)
        checked = contents.clean(shown(checked))
        contents.json("product-check.json", "how the formulas behaved when checked", checked)
    if currency is None and other is None:  # a pair has its own currency check
        findings.append(currency_finding())
    changes: list[Difference] = []
    counts: list[Any] = []
    moves: list[Movement] = []
    if other is not None:
        changes = differences(results(other), figures)
        counts, moves = movements(other, run)
        findings += output_findings(other, "Run A, the reference")
        checks = pair_checks(other.record, run.record)
        against = recorded_currency(other.record, other.codes)
        findings += pair_findings(
            checks, changes, currency=currency is not None and currency == against
        )
        contents.json("pair.json", "what the two runs share", [c.as_dict() for c in checks])
    tables = _tables(contents, run, "tables/")
    if other is not None:
        _tables(contents, other, "reference-tables/")
    copied = 0
    if include_basis:
        missing, copied = _basis(contents, run)
        findings += missing
    settings, reason = portable_settings(run)
    if settings is not None:
        contents.json(RUN_FILE, "the run file, with inputs named by content", settings)
        contents.json(
            INPUTS,
            "the inputs the run file needs, by SHA-256",
            [
                {
                    "name": item.name,
                    "role": item.role,
                    "sha256": item.sha256,
                    "place": input_file(item.name, item.path.suffix.lower()),
                }
                for item in run.inputs
                if item.role != "run file"
            ],
        )
    else:
        findings.append(
            Finding(
                "not rebuildable",
                "review",
                f"The run cannot be rebuilt from this pack. {reason}",
                "Keep the original run folder and inputs.",
                "run file",
            )
        )
    findings = ordered(findings)
    decisions = open_decisions(findings)
    scopes = [("Run B, the new run" if other is not None else "", {**run.scope()})]
    if other is not None:
        scopes.insert(0, ("Run A, the reference", {**other.scope()}))
    for (_, scope), source in zip(
        scopes, [other, run] if other is not None else [run], strict=True
    ):
        assert source is not None
        scope["recorded_assumption_approval"] = _recorded_approval(source)
    inputs = _input_rows(run, other)

    contents.json(
        "scope.json", "what was valued, in run order A then B", {"runs": [s for _, s in scopes]}
    )
    contents.csv(
        "inputs.csv",
        "every input with its SHA-256",
        _INPUT_COLUMNS[: 6 if other is not None else 4],
        [list(row.values())[: 6 if other is not None else 4] for row in inputs],
    )
    contents.json("controls.json", "control totals", [asdict(c) for c in controls])
    contents.csv("results.csv", "results with their meaning", _names(Figure), _rows(figures))
    if measured is not None:
        contents.csv(
            _IFRS17,
            "IFRS 17 measurement and roll-forward, with the file and column of every figure",
            HEADER,
            measured.rows(),
        )
    if other is not None:
        contents.csv("differences.csv", "B less A", _names(Difference), _rows(changes))
        contents.csv(
            "movement.csv",
            "policy-level totals split into left, entered and continuing policies",
            _names(Movement),
            _rows(moves),
        )
        contents.json(
            "policies.json", "policies left, entered, in both", [asdict(c) for c in counts]
        )
    if record is not None:
        contents.json("import.json", "the policy import behind the run", record)
    contents.json("findings.json", "what a reviewer must look at", [asdict(f) for f in findings])
    contents.json("decisions.json", "open decisions", [asdict(d) for d in decisions])
    contents.text(
        "report.html",
        "the report to read or print",
        scrub(
            render(
                title=title,
                created=created,
                prepared_by=contents.clean(prepared_by) or None,
                scopes=scopes,
                findings=[Finding(**contents.clean(asdict(f))) for f in findings],
                controls=controls,
                figures=figures,
                differences=changes,
                counts=counts,
                movements=moves,
                inputs=inputs,
                decisions=[Decision(**contents.clean(asdict(d))) for d in decisions],
                import_record=record,
                product_check=checked,
                currency=currency,
                measured=measured,
            )
        ),
        checked=(title, contents.clean(prepared_by)),
    )
    rebuild = (
        "avk pack replay <this pack> --inputs <folder of the original inputs> --out <new folder>\n"
        "  Inputs are found by SHA-256, whatever their names. run/inputs.json lists them."
        if settings is not None
        else f"Not possible from this pack. {reason}"
    )
    basis = (
        f"{copied} assumption file(s) are in run/inputs; policy data is not."
        if include_basis
        else "The assumption tables. inputs.csv lists every input with its SHA-256."
    )
    contents.text(
        "README.txt",
        "how to read, check and rebuild",
        _README.format(title=title, rebuild=rebuild, basis=basis, approval=NO_APPROVAL),
    )
    contents.text(
        "verify_pack.py",
        "the stand-alone checker",
        Path(verify_pack.__file__).read_text(encoding="utf-8"),
    )
    contents.index["review-pack.json"] = "this overview"
    contents.json(
        "review-pack.json",
        "this overview",
        {
            "schema": SCHEMA,
            "title": title,
            "created": created,
            "prepared_by": prepared_by or None,
            "engine_version": version("actuary-valuation-kit"),
            "runs": ["A, the reference", "B, the new run"] if other is not None else ["the run"],
            "approval": NO_APPROVAL,
            "rebuild": {"possible": settings is not None, "reason": reason},
            "tables": tables,
            **({} if measured is None else {"ifrs17": SECTION}),
            "files": dict(sorted(contents.index.items())),
        },
    )
    return _seal(folder), findings, controls, decisions


def write_review_pack(
    run: str | Path,
    out: str | Path,
    *,
    other: str | Path | None = None,
    import_record: str | Path | None = None,
    product_check: str | Path | None = None,
    title: str = "",
    prepared_by: str = "",
    include_basis: bool = False,
    archive: bool = False,
) -> ReviewPack:
    """Write a self-contained pack for `run`, read against the reference run `other` if given.

    `import_record` adds the reconciliation from the source system's file. `product_check` adds
    the result of `avk check-product --json` for the run file of `run`. `include_basis` adds the
    assumption tables. `archive` also writes `<out>.zip`. The pack appears only when complete;
    the run folders are not changed. Every decision in it is open.
    """
    out = Path(out).resolve()
    target = out.with_name(out.name + ".zip")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise InputError(f"{out.name} already holds files. Choose a new folder for the pack.")
    if archive and target.exists():
        raise InputError(f"{target.name} already exists. Choose a new name for the pack.")
    new = FinishedRun(run)
    reference = None if other is None else FinishedRun(other)
    if reference is not None and reference.folder == new.folder:
        raise InputError("The run and its reference are the same folder.")
    for source in (new, reference):
        if source is not None and out.is_relative_to(source.folder):
            raise InputError("Write the pack outside the output folder of the run.")
    record = None if import_record is None else read_import_record(import_record)
    checked = None if product_check is None else read_product_check(product_check)
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = Path(mkdtemp(prefix=".avk-pack-", dir=out.parent))
    zipped = partial.with_name(partial.name + ".zip")
    try:
        digest, findings, controls, decisions = _build(
            partial, new, reference, record, checked, title, prepared_by, include_basis
        )
        if archive:
            _zip(partial, zipped)
        verified = verify_review_pack(partial)
        if not verified.ok:
            raise OutputError("The pack could not be read back as written: " + verified.problems[0])
        if out.exists():
            out.rmdir()
        replace_file(partial, out)
        if archive:
            replace_file(zipped, target)
    finally:
        shutil.rmtree(partial, ignore_errors=True)
        zipped.unlink(missing_ok=True)
    return ReviewPack(
        out,
        target if archive else None,
        digest,
        tuple(findings),
        tuple(controls),
        tuple(decisions),
    )
