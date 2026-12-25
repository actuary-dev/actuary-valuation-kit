"""Write and serve review packs for completed Studio runs."""

import re
import shutil
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict

from avk import api
from avk.ui.studio.store import Store, new_id, read_json, write_json

PACK_ID = re.compile(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{4}")
REPORT_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:",
    "X-Content-Type-Options": "nosniff",
}


class CreatePack(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run: str
    reference: str | None = None
    title: str = ""
    prepared_by: str = ""
    include_basis: bool = False


class AskCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    by: str
    text: str
    decision: str | None = None


class AnswerCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    by: str
    text: str
    corrected: str | None = None  # a pack of this Studio


def _local(path: Path) -> bool:
    return not path.is_symlink() and not path.is_junction() and path.resolve() == path


def _file(path: Path) -> Path:
    if not _local(path) or not path.is_file():
        raise HTTPException(404, "A file of this review pack is missing. Make the pack again.")
    return path


def _array(folder: Path, filename: str) -> list[dict[str, Any]]:
    rows = read_json(_file(folder / filename))
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise api.InputError(f"{filename} of this review pack cannot be read. Make the pack again.")
    return rows


def _object(path: Path) -> dict[str, Any]:
    data = read_json(_file(path))
    if not isinstance(data, dict):
        raise api.InputError(
            f"{path.name} of this review pack cannot be read. Make the pack again."
        )
    return data


def _summary(folder: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    overview = _object(folder / "review-pack.json")
    manifest = _object(folder / "manifest.json")
    # Studio labels outlive the runs and stay outside the sealed pack.
    labels = _object(folder.with_suffix(".json"))
    findings = _array(folder, "findings.json")
    decisions = _array(folder, "decisions.json")
    run = (_object(folder / "scope.json").get("runs") or [{}])[-1]
    summary = {
        "products": [item.get("product") for item in run.get("products") or ()],
        "id": folder.name,
        "title": overview.get("title"),
        "created": overview.get("created"),
        "digest": manifest.get("pack_digest"),
        "run_label": labels.get("run_label"),
        "reference_label": labels.get("reference_label"),
        "attention": sum(row.get("severity") in ("blocker", "review") for row in findings),
        "open_decisions": sum(row.get("state") == "open" for row in decisions),
    }
    return summary, findings, decisions


def _detail(folder: Path) -> dict[str, Any]:
    summary, findings, decisions = _summary(folder)
    return summary | {
        "findings": findings,
        "decisions": decisions,
        "controls": _array(folder, "controls.json"),
        "files": _object(folder / "review-pack.json").get("files", {}),
    }


def _import_record(store: Store, folder: Path, record: dict[str, Any]) -> Path | None:
    books = store.home / "books"
    if not _local(books):
        return None
    candidates = [
        path
        for path in sorted(books.glob("*/import/import.json"))
        if _local(path) and path.is_file()
    ]
    config = folder.parent / "run.json"
    if not candidates or not _local(config) or not config.is_file():
        return None
    try:
        description = api.describe_run(config)
    except api.AvkError:
        return None  # the finished run can still be packed when an input index is unavailable
    tables = {product.code: product.policy_table for product in api.catalog()}
    inputs = {
        Path(name).resolve(): entry.get("sha256")
        for name, entry in record.get("inputs", {}).items()
    }
    digests = {
        item.name: inputs.get(Path(item.path).resolve())
        for item in description.inputs
        if item.path and item.name in {tables.get(code) for code in description.products}
    }
    matched = None
    previous = None
    for path in candidates:
        data = read_json(path)
        if not isinstance(data, dict) or data.get("schema") != "avk.import/1":
            continue
        output = data.get("output")
        table = tables.get(str(data.get("product")))
        digest = digests.get(table) if table is not None else None
        if not digest or data.get("policy_table") != table or not isinstance(output, dict):
            continue
        if output.get("sha256") != digest:
            continue
        if previous is not None and data != previous:
            raise api.InputError(
                "More than one import record matches the run. Check the records in Studio's books."
            )
        matched, previous = path, data
    return matched


def router(store: Store) -> APIRouter:
    """Mount the review pack routes for one Studio home."""
    routes = APIRouter(prefix="/api/packs")
    root = store.home / "packs"
    log = root / "review-log.json"

    def corrections(digest: str | None = None) -> list[dict[str, Any]]:
        return [
            asdict(item)
            for item in api.read_corrections(log)
            if digest is None or item.pack_digest == digest
        ]

    def pack_folder(pack_id: str) -> Path:
        folder = root / pack_id
        if not PACK_ID.fullmatch(pack_id) or not _local(folder) or not folder.is_dir():
            raise HTTPException(
                404, "This review pack is no longer here. Choose another, or make it again."
            )
        return folder

    def completed(run_id: str) -> tuple[Path, str, dict[str, Any]]:
        folder = store.run_dir(run_id)
        output = folder / "output"
        record_path = output / "run_record.json"
        if not all(_local(path) for path in (folder, output, record_path, folder / "meta.json")):
            raise HTTPException(404, "This run is no longer here. Choose another.")
        meta = store.meta(run_id)
        record = read_json(record_path)
        if meta.status != "completed" or not isinstance(record, dict):
            raise api.InputError(
                "This run is not completed. Choose a completed run to make a review pack."
            )
        if record.get("status") != "completed":
            raise api.InputError(
                "This run is not completed. Choose a completed run to make a review pack."
            )
        return output, meta.label, record

    @routes.post("/", status_code=201)
    def create(body: CreatePack) -> dict[str, Any]:
        with store.lock:
            if not _local(root):
                raise api.InputError("The Studio review pack folder must be inside Studio's home.")
            output, run_label, record = completed(body.run)
            reference, reference_label = None, None
            if body.reference is not None:
                reference, reference_label, _ = completed(body.reference)
            import_record = _import_record(store, output, record)
            folder = root / new_id()
            labels = folder.with_suffix(".json")
            archive = folder.with_suffix(".zip")
            if any(path.exists() or not _local(path) for path in (folder, labels, archive)):
                raise HTTPException(409, "A review pack already uses this name. Try again.")
            try:
                api.write_review_pack(
                    output,
                    folder,
                    other=reference,
                    import_record=import_record,
                    title=body.title,
                    prepared_by=body.prepared_by,
                    include_basis=body.include_basis,
                    archive=True,
                )
                write_json(labels, {"run_label": run_label, "reference_label": reference_label})
                return _detail(folder) | {"corrections": []}
            except Exception:
                shutil.rmtree(folder, ignore_errors=True)
                archive.unlink(missing_ok=True)
                labels.unlink(missing_ok=True)
                raise

    @routes.get("/")
    def list_packs() -> dict[str, Any]:
        with store.lock:
            if not _local(root):
                raise HTTPException(
                    404, "The folder of this review pack is no longer here. Make the pack again."
                )
            packs: list[dict[str, Any]] = []
            damaged: list[str] = []
            for folder in sorted(root.glob("*"), reverse=True):
                if PACK_ID.fullmatch(folder.name) and folder.is_dir() and _local(folder):
                    try:
                        packs.append(_summary(folder)[0])
                    except (HTTPException, api.InputError):
                        damaged.append(folder.name)  # the others can still be read
            waiting = [item for item in corrections() if item["answer"] is None]
            return {"packs": packs, "damaged": damaged, "waiting": waiting}

    @routes.get("/{pack_id}")
    def detail(pack_id: str) -> dict[str, Any]:
        with store.lock:
            found = _detail(pack_folder(pack_id))
            return found | {"corrections": corrections(found["digest"])}

    @routes.get("/{pack_id}/changes")
    def changes(pack_id: str, prior: str) -> dict[str, Any]:
        """What is new since an earlier pack; both are checked against their fingerprints."""
        with store.lock:
            found = api.compare_review_packs(pack_folder(prior), pack_folder(pack_id))
            return asdict(found) | {"exceptions": found.exceptions}

    @routes.post("/{pack_id}/requests", status_code=201)
    def ask(pack_id: str, body: AskCorrection) -> dict[str, Any]:
        with store.lock:
            folder = pack_folder(pack_id)
            made = api.request_correction(
                folder, log, by=body.by, text=body.text, decision=body.decision
            )
            return asdict(made)

    @routes.post("/requests/{request_id}/answer")
    def answer(request_id: str, body: AnswerCorrection) -> dict[str, Any]:
        with store.lock:
            corrected = None if body.corrected is None else pack_folder(body.corrected)
            made = api.answer_correction(
                log, request_id, by=body.by, text=body.text, corrected=corrected
            )
            return asdict(made)

    @routes.get("/{pack_id}/report")
    def report(pack_id: str) -> FileResponse:
        path = _file(pack_folder(pack_id) / "report.html")
        return FileResponse(path, media_type="text/html", headers=REPORT_HEADERS)

    @routes.get("/{pack_id}/download")
    def download(pack_id: str) -> FileResponse:
        path = _file(pack_folder(pack_id).with_suffix(".zip"))
        return FileResponse(path, filename=path.name, media_type="application/zip")

    @routes.post("/{pack_id}/verify")
    def verify(pack_id: str) -> dict[str, Any]:
        with store.lock:
            folder = pack_folder(pack_id)
            directory = api.verify_review_pack(folder)
            archive = api.verify_review_pack(_file(folder.with_suffix(".zip")))
            problems = [*directory.problems, *(f"Zip: {problem}" for problem in archive.problems)]
            if directory.ok and archive.ok and directory.digest != archive.digest:
                problems.append("The folder and zip have different fingerprints.")
            return asdict(directory) | {"ok": not problems, "problems": problems}

    @routes.delete("/{pack_id}", status_code=204)
    def delete(pack_id: str) -> Response:
        with store.lock:
            folder = pack_folder(pack_id)
            shutil.rmtree(folder)
            folder.with_suffix(".zip").unlink(missing_ok=True)
            folder.with_suffix(".json").unlink(missing_ok=True)
        return Response(status_code=204)

    return routes
