"""Persist Studio policy imports and publish reviewed books.

A book of several tables is one import for each table. The import of the policies holds the
others under `parts`, by table, and checks and writes all of them together.
"""

import hashlib
import re
import shutil
from dataclasses import asdict, replace
from datetime import date
from functools import lru_cache
from ntpath import isreserved
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import Any

import polars as pl
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat
from starlette.concurrency import run_in_threadpool

from avk import api
from avk.extend.packages import enabled_packages, in_use
from avk.onboarding.book import BookPreview, BookTable, preview_book, rejected_rows, write_book
from avk.onboarding.proposal import propose as propose_table
from avk.onboarding.tables import book_tables, contract_for, has_tables, table_name
from avk.runtime.progress import replace_file
from avk.ui.studio.compose import Setup, base_path
from avk.ui.studio.store import Store, new_id, read_json, write_json

MAX_UPLOAD = 1024**3
IDENTIFIER = re.compile(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{4}")
VERSION = re.compile(r"v[1-9]\d*\.json")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FromPath(Body):
    path: str


class ReadOptions(Body):
    sheet: str | None = None
    delimiter: str | None = None
    header_row: int | None = Field(default=None, ge=1)
    encoding: str | None = None


class Proposal(Body):
    """How to read the file. `table` and `book` name a further table of another import."""

    product: str
    options: ReadOptions = Field(default_factory=ReadOptions)
    mapping: str | None = None
    table: str | None = None
    book: str | None = None


class Answer(Body):
    field: str
    changes: dict[str, Any]


class Answers(Body):
    answers: list[Answer] = Field(min_length=1)


class Confirmation(Body):
    by: str
    name: str
    note: str = ""


class ControlBody(Body):
    name: str
    expected: FiniteFloat
    tolerance: FiniteFloat = Field(default=0, ge=0)
    table: str = ""  # a further table of the book, else the policies

    def control(self) -> api.Control:
        return api.Control(self.name, self.expected, self.tolerance)


class Check(Body):
    valuation_date: date
    controls: list[ControlBody] = Field(default_factory=list)

    def figures(self, table: str = "") -> list[api.Control]:
        return [control.control() for control in self.controls if control.table == table]


class Write(Check):
    accept_rejected: str = ""


class Use(Body):
    workspace: str
    run_file: str
    allow_demo_basis: bool = False
    allow_other_date: bool = False


def _inside(folder: Path, name: str) -> Path:
    candidate = folder / name
    path = candidate.resolve()
    if not path.is_relative_to(folder) or path == folder or path != candidate:
        raise api.InputError("Choose a path inside its folder.")
    return path


def _upload_name(name: str) -> str:
    leaf = PureWindowsPath(name).name
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", leaf).strip(" .")
    if len(name) > 180:
        suffix = Path(name).suffix[:12]
        name = name[: 180 - len(suffix)].rstrip(" .") + suffix
    if not name or isreserved(name):
        raise api.InputError(
            "The file name needs letters or numbers and an ending such as .csv or .xlsx. Rename "
            "the "
            "file, then choose it again."
        )
    return name


def _state_path(folder: Path) -> Path:
    return _inside(folder, "import-state.json")


def _draft_path(folder: Path) -> Path:
    return _inside(folder, "mapping-draft.json")


def _joined(book: BookPreview, main: str) -> dict[str, Any]:
    """The check of the policies, with those of the further tables under `parts`."""
    seen = {name: asdict(found) for name, found in book.tables.items()}
    policies = seen.pop(main)
    found = [*policies["validation"], *(asdict(issue) for issue in book.validation)]
    return policies | {"validation": found, "parts": seen}


def _rejected_path(folder: Path, table: str) -> Path:
    return _inside(folder, f"rejected-{table}.csv" if table else "rejected.csv")


def _source_path(folder: Path, state: dict[str, Any]) -> Path:
    if state.get("original"):
        return Path(state["original"])
    return _inside(_inside(folder, "source"), state["name"])


def _reader_error(error: api.InputError) -> HTTPException | None:
    message = str(error)
    for pattern, field in (
        (r"more than one sheet has data \((.*)\)\. Choose the sheet to read\.$", "sheet"),
        (r"choose a sheet from (.*)\.$", "sheet"),
        (r"Set header_row to (\d+)\.$", "header_row"),
        (r"or set delimiter\.$", "delimiter"),
    ):
        match = re.search(pattern, message)
        if match:
            choices: list[str | int]
            if field == "sheet":
                choices = [*match[1].split(", ")]
            elif field == "header_row":
                choices = [int(match[1])]
            else:
                choices = [",", ";", "\t", "|"]
            return HTTPException(422, {"message": message, "field": field, "choices": choices})
    return None


def _read(path: Path, options: api.SourceOptions) -> api.SourceTable:
    try:
        return api.read_policy_source(path, options)
    except api.InputError as error:
        refusal = _reader_error(error)
        if refusal:
            raise refusal from None
        raise


def _main_table(product: str) -> str | None:
    """The policy table of a book of several tables, or None where it is the only one."""
    return next(iter(book_tables(product))) if has_tables(product) else None


def _versions(
    root: Path, product: str, table: str | None
) -> list[tuple[dict[str, Any], api.Mapping]]:
    entries = []
    for directory in root.iterdir():
        if directory.is_symlink() or not directory.is_dir():
            continue
        for file in directory.glob("v*.json"):
            if not VERSION.fullmatch(file.name) or file.is_symlink() or not file.is_file():
                continue
            safe = _inside(_inside(root, directory.name), file.name)
            try:
                mapping = api.load_mapping(safe)
            except api.InputError:
                continue  # one damaged file must not hide the other saved matchings
            if (mapping.product, mapping.table) == (product, table) and mapping.confirmed_by:
                entries.append(
                    (
                        {
                            "id": safe.relative_to(root).as_posix(),
                            "name": mapping.name,
                            "version": mapping.version,
                            "confirmed_at": mapping.confirmed_at,
                        },
                        mapping,
                    )
                )
    return sorted(
        entries,
        key=lambda entry: (entry[0]["confirmed_at"] or "", entry[0]["version"], entry[0]["id"]),
        reverse=True,
    )


def _fit(mapping: api.Mapping, source: api.SourceTable) -> bool:
    return all(
        field.source is None or field.source in source.columns for field in mapping.fields.values()
    )


def _again(saved: api.Mapping, fresh: api.Mapping) -> api.Mapping:
    """The saved matching for this file. An input that had no column takes one that is new in the
    file and has its name, so that last month's fixed value does not hide this month's figures."""
    new = set(fresh.source_columns) - set(saved.source_columns)
    fields = {}
    for name, field in saved.fields.items():
        found = fresh.fields[name]
        named = field.source is None and found.source in new and found.match != "likely"
        fields[name] = found if named else field
    used = {field.source for field in fields.values()}
    return saved.model_copy(
        update={
            "fields": fields,
            "unused": tuple(c for c in fresh.source_columns if c not in used),
            "reader": fresh.reader,
        }
    )


def _samples(source: api.SourceTable, mapping: api.Mapping) -> dict[str, list[str]]:
    """The first three different values of each column. Policy numbers stay masked, and so does
    any unmatched column whose values are all different, since it can name a person."""
    kinds = {f.name: f.kind for f in contract_for(mapping.product, mapping.table).fields}
    shown = {f.source for name, f in mapping.fields.items() if kinds[name] != "identifier"}
    used = {f.source for f in mapping.fields.values()}
    found = {}
    for column in source.columns:
        values = source.frame[column].head(1000).cast(pl.String).str.strip_chars().drop_nulls()
        values = values.filter(values != "")
        masked = column not in shown and (column in used or values.n_unique() == len(values))
        first = values.unique(maintain_order=True).head(3).to_list()
        found[column] = [v[:3] + "…" if masked else v[:40] for v in first]
    return found


def _book(store: Store, state: dict[str, Any]) -> Path:
    if not state.get("written"):
        raise api.InputError(
            "This import has no book yet. Press Check the policies, then value it."
        )
    return _inside(_inside(store.home, "books"), state["book"])


def _load_review(folder: Path, state: dict[str, Any]) -> tuple[api.Mapping, api.SourceTable]:
    if not state.get("mapping"):
        raise api.InputError(
            "The columns of this file are not matched yet. Press Read the file first."
        )
    mapping = api.Mapping.model_validate(state["mapping"])
    source = _read(_source_path(folder, state), mapping.reader)
    if source.sha256 != state["source"]["fingerprint"]:
        raise api.InputError(
            "The file changed after it was read. Press Start again and choose it again."
        )
    return mapping, source


@lru_cache(maxsize=1)
def _catalog(_: tuple[tuple[str, str], ...]) -> tuple[api.ProductInfo, ...]:
    names = {found.code: found.name for _, found in enabled_packages() if found}
    return tuple(replace(info, label=names.get(info.code, info.label)) for info in api.catalog())


def catalog() -> tuple[api.ProductInfo, ...]:
    """The products, described once for each set of enabled packages: it takes a second or two."""
    return _catalog(in_use())


def router(store: Store) -> APIRouter:
    """Mount the policy import workflow for one Studio home."""
    routes = APIRouter(prefix="/api/import")
    imports = _inside(store.home, "imports")
    mappings = _inside(store.home, "mappings")
    imports.mkdir(exist_ok=True)
    mappings.mkdir(exist_ok=True)

    def session(session_id: str) -> tuple[Path, dict[str, Any]]:
        if not IDENTIFIER.fullmatch(session_id):
            raise KeyError("This import is no longer here. Press Start again and choose the file.")
        folder = _inside(imports, session_id)
        state = read_json(_state_path(folder))
        if not state:
            raise KeyError("This import is no longer here. Press Start again and choose the file.")
        return folder, state

    def open_session(session_id: str) -> tuple[Path, dict[str, Any]]:
        """A session whose columns can still change."""
        folder, state = session(session_id)
        if state.get("written"):
            raise api.InputError(
                "This book is already written, so its columns are fixed. Press Start again to "
                "import the file with other columns."
            )
        return folder, state

    def create(name: str) -> tuple[Path, dict[str, Any]]:
        session_id = new_id()
        folder = _inside(imports, session_id)
        folder.mkdir()
        return folder, {"id": session_id, "name": name}

    def shown(state: dict[str, Any]) -> dict[str, Any]:
        """What the page may see of an import, with the imports of its further tables."""
        hidden = {"original", "book", "basis", "of"}
        seen = {key: value for key, value in state.items() if key not in hidden}
        if state.get("parts"):
            seen["parts"] = {n: shown(session(part)[1]) for n, part in state["parts"].items()}
        return seen

    def updated(
        folder: Path,
        state: dict[str, Any],
        mapping: api.Mapping,
        *,
        confirmed: bool = False,
        **changes: Any,
    ) -> dict[str, Any]:
        data = mapping.model_dump(mode="json")
        state.update(mapping=data, preview=None, check=None, confirmed=confirmed, **changes)
        write_json(_draft_path(folder), data)
        write_json(_state_path(folder), state)
        if state.get("of"):  # the policies were checked together with what this table was
            above, policies = open_session(state["of"])
            policies.update(preview=None, check=None)
            write_json(_state_path(above), policies)
        return shown(state)

    def remove(session_id: str) -> None:
        folder, state = session(session_id)
        for part in state.get("parts", {}).values():
            shutil.rmtree(_inside(imports, part), ignore_errors=True)
        shutil.rmtree(folder)
        if state.get("of") and _inside(imports, state["of"]).is_dir():
            above, policies = open_session(state["of"])
            policies["parts"] = {k: v for k, v in policies["parts"].items() if v != session_id}
            policies.update(preview=None, check=None)
            write_json(_state_path(above), policies)

    def join(book: str, table: str, part: str, product: str) -> None:
        """Make an import the one for a further table of the book `book`."""
        above, policies = open_session(book)
        mapped = policies.get("mapping") or {}
        if mapped.get("product") != product or table == mapped.get("table") or book == part:
            raise api.InputError("This table does not belong to these policies. Press Start again.")
        before = policies.setdefault("parts", {}).get(table)
        policies["parts"][table] = part
        policies.update(preview=None, check=None)
        write_json(_state_path(above), policies)
        if before and before != part:
            shutil.rmtree(_inside(imports, before), ignore_errors=True)

    def parts(product: str) -> list[dict[str, Any]]:
        """The further tables of a product's book, in plain words."""
        if not has_tables(product):
            return []
        listed = []
        for table, required in list(book_tables(product).items())[1:]:
            label, meaning = table_name(table)
            contract = asdict(contract_for(product, table))
            listed.append(
                {
                    "table": table,
                    "label": label,
                    "meaning": meaning,
                    "required": required,
                    "fields": contract["fields"],
                }
            )
        return listed

    def tables_of(state: dict[str, Any], body: Check) -> dict[str, BookTable]:
        """Every table of a book as its file and confirmed columns, or what is still missing."""
        mapping = api.Mapping.model_validate(state["mapping"])
        given = {n: session(part) for n, part in state.get("parts", {}).items()}
        for part in parts(mapping.product):
            _, held = given.get(part["table"], (None, None))
            if part["required"] if held is None else not held.get("confirmed"):
                what = "a file of its own" if held is None else "its columns confirmed"
                raise api.InputError(
                    f"{part['label']} still needs {what}. {part['meaning']} Open that step first."
                )
        found = {}
        for name, (folder, held) in {
            str(mapping.table): (_inside(imports, state["id"]), state),
            **given,
        }.items():
            path = _source_path(folder, held)
            with path.open("rb") as stream:
                same = (
                    hashlib.file_digest(stream, "sha256").hexdigest()
                    == held["source"]["fingerprint"]
                )
            if not same:
                raise api.InputError(
                    f"{held['name']} changed after it was read. Press Start again and choose it "
                    "again."
                )
            figures = body.figures("" if name == mapping.table else name)
            columns = api.Mapping.model_validate(held["mapping"])
            found[name] = BookTable(path, columns, tuple(figures))
        return found

    @routes.get("/products")
    def products() -> dict[str, Any]:
        supported, unavailable = [], []
        for info in catalog():
            try:
                contract = contract_for(info.code, _main_table(info.code))
            except api.ConfigError as error:
                unavailable.append(
                    {"product": info.code, "label": info.label, "reason": str(error)}
                )
            else:
                supported.append(
                    {"label": info.label, **asdict(contract), "parts": parts(info.code)}
                )
        return {"products": supported, "unavailable": unavailable}

    @routes.get("/mappings")
    def versions(product: str, table: str | None = None) -> dict[str, Any]:
        table = table or _main_table(product)
        contract_for(product, table)
        return {"mappings": [entry for entry, _ in _versions(mappings, product, table)]}

    @routes.post("/sessions", status_code=201)
    async def upload(name: str, request: Request) -> dict[str, Any]:
        if request.headers.get("content-type", "").lower() != "application/octet-stream":
            raise HTTPException(415, "Send the file as application/octet-stream.")
        folder, state = await run_in_threadpool(create, _upload_name(name))
        complete = False
        try:
            source = _inside(folder, "source")
            await run_in_threadpool(source.mkdir)
            path = _inside(source, state["name"])
            size = 0
            stream = await run_in_threadpool(path.open, "xb")
            try:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        raise HTTPException(
                            413,
                            "This file is larger than 1 GB. Export fewer columns, or split it, "
                            "then choose it "
                            "again.",
                        )
                    await run_in_threadpool(stream.write, chunk)
            finally:
                await run_in_threadpool(stream.close)
            await run_in_threadpool(write_json, _state_path(folder), state)
            complete = True
            return shown(state)
        except OSError:
            raise api.InputError(
                "The file could not be saved in the Studio's folder. Check that the disk is not "
                "full "
                "and that you may write there, then choose the file again."
            ) from None
        finally:
            if not complete:
                await run_in_threadpool(shutil.rmtree, folder, True)

    @routes.post("/sessions/from-path", status_code=201)
    def from_path(body: FromPath) -> dict[str, Any]:
        path = Path(body.path.strip()).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise api.InputError(
                "There is no file at that place. Enter its full path, from the drive to the file "
                "name."
            )
        path = path.resolve()
        folder, state = create(path.name)
        state["original"] = str(path)
        write_json(_state_path(folder), state)
        return shown(state)

    @routes.post("/sessions/{session_id}/again", status_code=201)
    def again(session_id: str) -> dict[str, Any]:
        """The same file for a further table, which stands on another sheet of the workbook."""
        with store.lock:
            above, policies = open_session(session_id)
            folder, state = create(policies["name"])
            state["original"] = str(_source_path(above, policies))
            write_json(_state_path(folder), state)
            return shown(state)

    @routes.get("/sessions/{session_id}")
    def get(session_id: str) -> dict[str, Any]:
        with store.lock:
            return shown(session(session_id)[1])

    @routes.post("/sessions/{session_id}/propose")
    def propose(session_id: str, body: Proposal) -> dict[str, Any]:
        with store.lock:
            folder, state = open_session(session_id)
            table = body.table or _main_table(body.product)
            contract_for(body.product, table)
            entries = _versions(mappings, body.product, table)
            choice = None
            if body.mapping:
                choice = next((entry for entry in entries if entry[0]["id"] == body.mapping), None)
                if choice is None:
                    raise api.InputError(
                        "This saved matching is no longer here. Choose another, or match the "
                        "columns "
                        "yourself."
                    )
            options = asdict(choice[1].reader) if choice else {}
            options.update(body.options.model_dump(exclude_none=True))
            path = _source_path(folder, state)
            source = _read(path, api.SourceOptions(**options))
            if choice is None and body.mapping != "":
                choice = next((entry for entry in entries if _fit(entry[1], source)), None)
            reused = choice[0]["id"] if choice else None
            books = [w for w in store.workspaces() if w.origin == "import"]
            # An import that was given up saved its matching but no book. Then the list goes on
            # from the newest book with the same columns.
            fitting = {entry[1].name for entry in entries if _fit(entry[1], source)}
            follows = (
                next(
                    (
                        w.id
                        for names in ({choice[1].name}, fitting)
                        for w in reversed(books)
                        if w.name in names
                    ),
                    None,
                )
                if choice
                else None
            )
            mapping, questions = propose_table(source, body.product, table=table)
            if choice:
                mapping = _again(choice[1], mapping)
                questions = api.mapping_questions(source, mapping)
            if body.book:
                join(body.book, str(table), session_id, body.product)
                state["of"] = body.book
            elif mapping.product != (state.get("mapping") or {}).get("product"):
                for part in state.pop("parts", {}).values():
                    shutil.rmtree(_inside(imports, part), ignore_errors=True)
            return updated(
                folder,
                state,
                mapping,
                reused=reused,
                follows=follows,
                questions=asdict_questions(questions),
                source={
                    "rows": source.physical_rows,
                    "blank_rows": source.blank_rows,
                    "columns": source.columns,
                    "samples": _samples(source, mapping),
                    "findings": [asdict(finding) for finding in source.findings],
                    "fingerprint": source.sha256,
                },
            )

    @routes.post("/sessions/{session_id}/answers")
    def answer(session_id: str, body: Answers) -> dict[str, Any]:
        """Apply one or more answers together; an invalid one leaves all of them out."""
        with store.lock:
            folder, state = open_session(session_id)
            mapping, source = _load_review(folder, state)
            for item in body.answers:
                if item.field == "unused" and item.changes == {"confirmed": True}:
                    mapping = mapping.model_copy(update={"source_columns": source.columns})
                    continue
                if item.changes.keys() - api.FieldMapping.model_fields.keys():
                    raise api.InputError(
                        "One answer about the columns could not be read. Choose it again."
                    )
                mapping = api.answer_mapping(mapping, item.field, **item.changes)
            questions = asdict_questions(api.mapping_questions(source, mapping))
            return updated(folder, state, mapping, questions=questions)

    @routes.post("/sessions/{session_id}/confirm")
    def confirm(session_id: str, body: Confirmation) -> dict[str, Any]:
        with store.lock:
            folder, state = open_session(session_id)
            mapping, source = _load_review(folder, state)
            name = body.name.strip()
            mapping_folder = re.sub(r"[\W_]+", "-", name.casefold()).strip("-")
            if not mapping_folder or len(mapping_folder) > 160:
                raise api.InputError(
                    "The name of this matching needs letters or numbers, and at most 160 of them. "
                    "Change the name."
                )
            directory = _inside(mappings, mapping_folder)
            for candidate in directory.glob("v*.json"):
                _inside(directory, candidate.name)
            reviewed = api.confirm_mapping(mapping, body.by, api.mapping_questions(source, mapping))
            reviewed = reviewed.model_copy(
                update={
                    "name": name,
                    "note": body.note,
                    "source_columns": source.columns,
                }
            )
            path = api.save_mapping(reviewed, mappings)
            current = api.load_mapping(_inside(directory, path.name))
            reviewed = reviewed.model_copy(
                update={"version": current.version, "previous": current.previous}
            )
            return updated(folder, state, reviewed, confirmed=True, questions=[])

    @routes.post("/sessions/{session_id}/preview")
    def preview(session_id: str, body: Check) -> dict[str, Any]:
        with store.lock:
            folder, state = session(session_id)
            if not state.get("confirmed") or state.get("written"):
                raise api.InputError(
                    "The columns are not confirmed yet. Press Use these columns first."
                )
            main = state["mapping"].get("table")
            if main:
                tables = tables_of(state, body)
                book = preview_book(tables, body.valuation_date)
                preview, refused = _joined(book, main), {}
                if any(found.rows.rejected for found in book.tables.values()):
                    refused = rejected_rows(tables, body.valuation_date)
            else:
                mapping, source = _load_review(folder, state)
                result = api.preview_import(source, mapping, body.valuation_date, body.figures())
                preview, refused = asdict(result), {}
                if result.rows.rejected:
                    csv = api.rejected_policy_rows(source, mapping, body.valuation_date)
                    refused = {"": csv}
            for table, csv in refused.items():
                _rejected_path(folder, "" if table == main else table).write_text(
                    csv, encoding="utf-8", newline=""
                )
            state.update(preview=preview, check=body.model_dump(mode="json"))
            write_json(_state_path(folder), state)
            return shown(state)

    @routes.post("/sessions/{session_id}/write")
    def write(session_id: str, body: Write) -> dict[str, Any]:
        with store.lock:
            folder, state = session(session_id)
            if state.get("written"):
                return shown(state)
            checked = body.model_dump(mode="json", exclude={"accept_rejected"})
            if not state.get("confirmed") or checked != state.get("check"):
                raise api.InputError(
                    "The date or the totals changed after the check. Press Check the policies "
                    "again."
                )
            name, main = state["mapping"]["name"], state["mapping"].get("table")
            books = _inside(store.home, "books")
            book = _inside(books, store.book_folder(name).name)
            destination = _inside(book, "import")
            with TemporaryDirectory(dir=books, prefix=".studio-import-") as stage:
                out = Path(stage) / "import"
                read = {main or "": state["source"]["fingerprint"]}
                if main:
                    tables = tables_of(state, body)
                    read |= {n: session(p)[1]["source"]["fingerprint"]
                             for n, p in state.get("parts", {}).items()}  # fmt: skip
                    written = write_book(tables, out, body.valuation_date, body.accept_rejected)
                    preview, file = _joined(written.preview, main), written.files[main]
                else:
                    mapping, source = _load_review(folder, state)
                    result = api.write_import(
                        source.path,
                        mapping,
                        out,
                        body.valuation_date,
                        body.figures(),
                        body.accept_rejected,
                    )
                    preview, file = asdict(result.preview), result.policy_file
                place = file.relative_to(out)
                records = {n: read_json(_inside(out, f"{n}/import.json".lstrip("/"))) for n in read}
                if any(record["source"]["sha256"] != read[n] for n, record in records.items()):
                    raise api.InputError(
                        "The file changed while the book was written. Press Start again and "
                        "choose it "
                        "again."
                    )
                book.mkdir()
                replace_file(out, destination)
            state.update(
                book=book.name,
                preview=preview,
                written={
                    "policy_file": str(_inside(destination, place.as_posix())),
                    "fingerprint": records[main or ""]["output"]["sha256"],
                },
            )
            write_json(_state_path(folder), state)
            return shown(state)

    @routes.get("/bases")
    def bases(product: str) -> dict[str, Any]:
        """The run files whose assumptions can value this product, with their valuation dates."""
        found = []
        for workspace in store.workspaces():
            if workspace.path().is_dir():
                found += [
                    {"workspace": workspace.id, "name": workspace.name, **entry}
                    for entry in store.run_files(workspace)
                    if product in entry["products"] and not entry["problem"]
                ]
        return {"bases": found}

    @routes.get("/basis")
    def basis(workspace: str, file: str, product: str) -> dict[str, Any]:
        path = base_path(store, Setup(workspace=workspace, run_file=file))
        return {"items": api.basis_checklist(path, product)}

    @routes.post("/sessions/{session_id}/use")
    def use(session_id: str, body: Use) -> dict[str, Any]:
        with store.lock:
            folder, state = session(session_id)
            basis = {"workspace": body.workspace, "run_file": body.run_file}
            if state.get("linked"):
                if state.get("basis", basis) != basis:
                    raise api.InputError(
                        f"This book already has a run that uses {state['basis']['run_file']}. "
                        "Open that run, or import the extract again to use other assumptions."
                    )
                return dict(state["linked"])
            book = _book(store, state)
            basis_file = base_path(store, Setup(workspace=body.workspace, run_file=body.run_file))
            bundle = _inside(book, "import")
            target = _inside(book, "valuation.json")
            api.use_import(bundle, basis_file, target, body.allow_demo_basis, body.allow_other_date)
            try:
                workspace = store.add_workspace(
                    state["mapping"]["name"], book, "import", state.get("follows") or ""
                )
                result = {"workspace": workspace.id, "run_file": target.name}
                state.update(linked=result, basis=basis)
                write_json(_state_path(folder), state)
            except BaseException:
                target.unlink(missing_ok=True)  # or it would refuse the next attempt
                raise
            return result

    @routes.delete("/sessions/{session_id}", status_code=204)
    def delete(session_id: str) -> Response:
        with store.lock:
            remove(session_id)
        return Response(status_code=204)

    @routes.get("/sessions/{session_id}/rejected")
    def rejected(session_id: str, table: str = "") -> FileResponse:
        with store.lock:
            folder, state = session(session_id)
            report = _rejected_path(folder, table)
            preview = state.get("preview") or {}
            found = preview.get("parts", {}).get(table, {}) if table else preview
            if not found.get("rows", {}).get("rejected") or not report.is_file():
                raise KeyError(
                    "There are no rejected rows to download. Press Check the policies to look "
                    "again."
                )
            return FileResponse(report, filename="rejected.csv", media_type="text/csv")

    return routes


def asdict_questions(questions: tuple[api.Question, ...]) -> list[dict[str, Any]]:
    return [asdict(question) for question in questions]
