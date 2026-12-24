"""One studio job in its own process: `python -m avk.ui.studio.worker <job folder>`.

The job folder holds `job.json` ({"kind": ..., "args": {...}}); the worker writes
`result.json` ({"ok": true, ...} or {"ok": false, "error": ..., "message": ...}) and its
stage changes to `stage.json`. A separate process keeps the server responsive, lets a run
be stopped and returns its memory when it ends.
"""

import hashlib
import json
import sys
import traceback
from pathlib import Path
from typing import Any

from avk import api
from avk.runtime.progress import replace_file
from avk.ui.studio.store import stamps


def _write(path: Path, data: Any) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")
    replace_file(temporary, path)


def _check(args: dict[str, Any]) -> dict[str, Any]:
    report = api.check(args["config"])
    return {
        "summaries": list(report.product_summaries),
        "cases": [case.name for case in getattr(report, "cases", ())],
        "stresses": [stress.risk for stress in getattr(report, "stresses", ())],
        "notes": list(report.notes),
    }


def _freeze(args: dict[str, Any]) -> dict[str, Any]:
    scope = api.resolve_scope(args["config"])
    return {
        "digest": scope.digest,
        "scope": scope.as_dict(),
        "summaries": list(scope.summaries),
        "notes": list(scope.notes),
        "stamps": stamps(scope.files),
    }


def _run(args: dict[str, Any], stage: Path) -> dict[str, Any]:
    def progress(state: dict[str, Any]) -> None:
        try:  # the stage is advisory: a busy file never stops the run
            _write(stage, state)
        except OSError:
            pass

    result = api.run(args["config"], progress=progress)
    return {
        "run_type": result.run_type,
        "files": [str(path) for path in result.files],
        "kernels": dict(result.kernels),
        "timings": dict(result.timings),
        "notes": list(result.notes),
        "cache_hits": dict(result.cache_hits),
    }


def _unchanged(inputs: dict[str, str | None]) -> None:
    """A workbook of a run shows the files that the run read, not later versions of them."""
    changed = []
    for name, digest in inputs.items():
        try:
            with Path(name).open("rb") as stream:
                same = digest is None or hashlib.file_digest(stream, "sha256").hexdigest() == digest
        except OSError:
            same = False
        if not same:
            changed.append(Path(name).name)
    if changed:
        raise api.InputError(
            f"Input files changed or were removed since this run: {', '.join(sorted(changed))}. "
            "Run it again, then make the workbook of the new run."
        )


def _replicate(args: dict[str, Any], stage: Path) -> dict[str, Any]:
    _unchanged(args.get("inputs") or {})
    verify = args.get("verify", "offline")
    _write(
        stage,
        {
            "stage": "capturing the testbed, writing the workbook"
            + ("" if verify == "none" else f" and verifying it ({verify})")
        },
    )
    done = api.replicate(
        args["config"],
        policies=args.get("policies") or None,
        first=args.get("first"),
        scenario=args.get("scenario") or None,
        product=args.get("product") or None,
        basis=args.get("basis") or None,
        case=args.get("case") or None,
        output=args["output"],
        reference=args.get("reference", "auto"),
        verify=verify,
        run_output=args.get("run_output") or None,
    )
    book = done.workbook
    result: dict[str, Any] = {
        "path": str(book.path),
        "code": done.capture.code,
        "scenario": done.capture.scenario,
        "scenario_count": done.capture.scenario_count,
        "case": done.capture.case,
        "basis": done.capture.basis,
        "reconciled_with": str(done.capture.run_file) if done.capture.run_file else None,
        "tested": list(done.capture.policies),
        "policies": book.policies,
        "columns": book.columns,
        "months": book.months,
        "formulas": book.formulas,
        "reference_mode": book.reference_mode,
        "reference_columns": book.reference_columns,
        "verification": None,
    }
    report = done.verification
    if report is not None:
        result["verification"] = {
            "engine": report.engine,
            "ok": report.ok,
            "seconds": report.seconds,
            "notes": list(report.notes),
            "markdown": report.to_markdown(),
            "results": [
                {
                    "policy": r.policy,
                    "status": r.status,
                    "checks": r.checks,
                    "largest": _finite(r.largest),
                    "largest_check": r.largest_check,
                    "workbook_status": r.workbook_status,
                    "failures": [
                        {
                            "check": f.check,
                            "basis": f.basis,
                            "error": _finite(f.error),
                            "first": f.first,
                        }
                        for f in r.failures[:50]
                    ],
                }
                for r in report.results
            ],
        }
    return result


def _finite(value: float) -> float | None:
    return value if value == value and abs(value) != float("inf") else None


def _demo(args: dict[str, Any]) -> dict[str, Any]:
    config = api.generate_demo(
        args["folder"],
        args["product"],
        int(args["count"]),
        int(args.get("seed", 209)),
        features=bool(args.get("features")),
    )
    return {"config": str(config), "folder": str(Path(args["folder"]).resolve())}


def main(argv: list[str] | None = None) -> int:
    folder = Path((argv or sys.argv[1:])[0])
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    stage = folder / "stage.json"
    kind, args = job["kind"], job.get("args", {})
    try:
        if kind == "check":
            payload = _check(args)
        elif kind == "freeze":
            payload = _freeze(args)
        elif kind == "run":
            payload = _run(args, stage)
        elif kind == "replicate":
            payload = _replicate(args, stage)
        elif kind == "demo":
            payload = _demo(args)
        else:
            raise ValueError(f"unknown job kind {kind!r}")
        _write(folder / "result.json", {"ok": True, **payload})
        return 0
    except api.AvkError as error:
        _write(
            folder / "result.json",
            {"ok": False, "error": type(error).__name__, "message": str(error)},
        )
        return 1
    except Exception as error:  # reported to the studio with its traceback
        _write(
            folder / "result.json",
            {
                "ok": False,
                "error": type(error).__name__,
                "message": str(error),
                "traceback": traceback.format_exc(),
            },
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
