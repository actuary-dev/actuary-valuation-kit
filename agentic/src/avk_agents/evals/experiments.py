"""Run and persist pairwise tuning experiments (plan sections 11 M3, 14 and 15 R11)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, replace
from difflib import unified_diff
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

import yaml
from pydantic import BaseModel

from avk_agents.agents.prompts import PROMPT_NAMES, prompt_hashes
from avk_agents.config import TUNING_FILE, ModelProvider, Settings
from avk_agents.jobs.lock import engine_lock
from avk_agents.schemas.experiments import (
    MAX_PROMPT_BYTES,
    OPTIONS,
    ExperimentDetail,
    ExperimentSpec,
    ExperimentSummary,
    Override,
    Promotion,
)
from avk_agents.service.demo import init_demo

from . import datasets
from .pairwise import compare
from .release_evidence import ReleaseSnapshot
from .run import _commit, evaluate_suite

LOGGER = logging.getLogger(__name__)
PROMPT_DIR = Path("agentic/src/avk_agents/agents/prompts")
EXPERIMENT_ID = re.compile(r"[0-9a-f]{32}")


def _digest(value: object) -> str:
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _json(path: Path, value: BaseModel | dict[str, Any]) -> None:
    payload = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    pending.replace(path)


def _yaml(value: object) -> str:
    return yaml.safe_dump(value, sort_keys=False, allow_unicode=True)


def _merge(default: tuple[Override, ...], changes: tuple[Override, ...]) -> tuple[Override, ...]:
    return tuple({item.setting: item for item in (*default, *changes)}.values())


def _diff(path: Path, old: str | None, new: str) -> Promotion | None:
    filename = path.as_posix()
    lines = unified_diff(
        (old or "").splitlines(keepends=True),
        new.splitlines(keepends=True),
        fromfile="/dev/null" if old is None else f"a/{filename}",
        tofile=f"b/{filename}",
    )
    diff = "".join(
        line if line.endswith("\n") else f"{line}\n\\ No newline at end of file\n" for line in lines
    )
    return Promotion(file=filename, diff=diff) if diff else None


def _promotion(
    settings: Settings, edits: tuple[Override, ...], prompts: tuple[tuple[str, str], ...]
) -> tuple[Promotion, ...]:
    changes = []
    if edits:
        path = settings.repo_root / TUNING_FILE
        old = path.read_text(encoding="utf-8") if path.is_file() else None
        changes.append(
            _diff(
                TUNING_FILE,
                old,
                _yaml([item.model_dump(mode="json") for item in _merge(settings.tuning, edits)]),
            )
        )
    for role, text in prompts:
        path = PROMPT_DIR / f"{role}.md"
        old_prompt = (settings.repo_root / path).read_bytes().decode("utf-8")
        changes.append(_diff(path, old_prompt, text))
    return tuple(change for change in changes if change is not None)


def prompt_files(spec: ExperimentSpec) -> frozenset[str]:
    return frozenset(
        str(item.value) for item in spec.overrides if OPTIONS[item.setting].kind == "prompt"
    )


def read_spec(path: Path) -> tuple[ExperimentSpec, dict[str, str]]:
    """Read the YAML and prompt files that reside within the spec folder."""
    spec = ExperimentSpec.model_validate(yaml.safe_load(path.read_bytes()))
    prompts = {}
    for filename in prompt_files(spec):
        source = path.parent / filename
        if source.resolve().parent != path.parent.resolve() or not source.is_file():
            raise ValueError(f"Prompt {filename!r} must be a local file next to the spec")
        with source.open("rb") as file:
            data = file.read(MAX_PROMPT_BYTES + 1)
        if len(data) > MAX_PROMPT_BYTES:
            raise ValueError(f"Prompt {filename!r} exceeds {MAX_PROMPT_BYTES} bytes")
        prompts[filename] = data.decode("utf-8")
    return spec, prompts


def _safe_output(settings: Settings, output: Path) -> None:
    root = settings.repo_root.resolve()
    output = output.resolve()
    if not output.is_relative_to(root):
        return
    relative = output.relative_to(root).as_posix()
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "--", f"{relative}/"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if ignored.returncode:
        raise ValueError("Experiment output must be outside the checkout or inside an ignored home")


@dataclass(frozen=True)
class Experiment:
    directory: Path
    settings: Settings
    variant_settings: Settings
    selection: datasets.SuiteSelection
    detail: ExperimentDetail
    commit: str
    dataset_digest: str
    live_model: bool

    @property
    def cache_key(self) -> str:
        base = self.settings
        return _digest(
            {
                "version": 1,
                "commit": self.commit,
                "dataset": self.dataset_digest,
                "provider": base.model_provider,
                "models": base.models if base.model_provider != "offline" else {},
                "tuning": [
                    item.model_dump(mode="json")
                    for item in base.tuning
                    if OPTIONS[item.setting].kind != "subset"
                ],
                "prompts": prompt_hashes(PROMPT_NAMES, base.prompt_text),
                "engine_business_hours": base.business_hours,
                "approval_ttl_seconds": base.approval_ttl_seconds,
            }
        )


class ExperimentStore:
    """Prepare runs, read their state and reuse baselines across service and CLI processes."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = settings.home / "experiments"

    def list(self) -> tuple[ExperimentSummary, ...]:
        found = []
        for directory in sorted(
            self.root.glob("*"), key=lambda path: path.stat().st_mtime, reverse=True
        ):
            detail = self.get(directory.name)
            if detail is not None:
                found.append(detail.summary)
        return tuple(found)

    def get(self, experiment_id: str) -> ExperimentDetail | None:
        if not EXPERIMENT_ID.fullmatch(experiment_id):
            return None
        try:
            return ExperimentDetail.model_validate_json(
                (self.root / experiment_id / "detail.json").read_bytes()
            )
        except FileNotFoundError:
            return None

    def prepare(
        self,
        spec: ExperimentSpec,
        files: Mapping[str, str],
        *,
        allow_engine: bool = False,
        live_model: bool = False,
        variant_provider: ModelProvider | None = None,
    ) -> Experiment:
        """Validate a spec and create its experiment folder.

        `variant_provider` runs only the variant with that model provider; the baseline keeps
        the cached offline (or `live_model`) evaluation. The nightly experiment uses it (§14).
        """
        if variant_provider is not None and not allow_engine:
            raise ValueError("A model-provider override is CLI-only")
        if not spec.overrides and variant_provider is None:
            raise ValueError("An experiment needs at least one override")
        engine = any(target != "world" for target in spec.targets)
        if engine and not allow_engine:
            raise ValueError("Engine targets are CLI-only; the console can run world")
        if engine and (
            self.settings.engine_lock is None or not self.settings.engine_lock.is_file()
        ):
            raise ValueError(
                "Engine targets require AVK_AGENTS_ENGINE_LOCK pointing to the shared lock"
            )
        if live_model and self.settings.model_provider == "offline":
            raise ValueError("--live-model requires a configured live provider")
        if files.keys() != prompt_files(spec):
            raise ValueError("Provide exactly the .md files referenced by prompt overrides")
        for name, text in files.items():
            if not text.strip() or len(text.encode("utf-8")) > MAX_PROMPT_BYTES:
                raise ValueError(
                    f"Prompt {name!r} must contain 1 to {MAX_PROMPT_BYTES} UTF-8 bytes"
                )
        edits = tuple(item for item in spec.overrides if OPTIONS[item.setting].kind != "prompt")
        prompts = tuple(
            (item.setting.removeprefix("prompt."), files[str(item.value)])
            for item in spec.overrides
            if OPTIONS[item.setting].kind == "prompt"
        )
        current = replace(
            self.settings,
            regulatory_corpus=None,
            governance_store=None,
            model_provider=self.settings.model_provider if live_model else "offline",
        )
        variant = replace(
            current,
            tuning=_merge(current.tuning, edits),
            prompt_text=(*prompts, *current.prompt_text),
            model_provider=variant_provider or current.model_provider,
        )
        selection = datasets.select(variant, spec.targets)
        for name in ("world", "workspace"):
            if name in spec.targets and not any(
                name in example.expect for example in selection.examples
            ):
                raise ValueError(f"No selected examples for the {name} target")
        for item in edits:
            if OPTIONS[item.setting].kind != "subset":
                continue
            selected = item.setting.removeprefix("dataset.")
            if selected in ("planted_books", "asymmetry_books") and selected not in spec.targets:
                raise ValueError(f"{item.setting} requires the {selected} target")
            if selected in ("golden", "adversarial") and not {"world", "workspace"}.intersection(
                spec.targets
            ):
                raise ValueError(f"{item.setting} requires the world or workspace target")
            if (
                selected in ("golden", "adversarial")
                and isinstance(item.value, tuple)
                and not any(
                    example.id in item.value
                    and any(target in example.expect for target in spec.targets)
                    for example in selection.examples
                )
            ):
                raise ValueError(f"{item.setting} has no examples for the requested targets")
        digest = _digest(
            {
                "targets": sorted(spec.targets),
                "examples": [
                    item.model_dump(mode="json")
                    for item in selection.examples
                    if any(target in item.expect for target in spec.targets)
                ],
                "planted_books": selection.planted.model_dump(mode="json")
                if selection.planted
                else None,
                "asymmetry_books": selection.asymmetry.model_dump(mode="json")
                if selection.asymmetry
                else None,
                "thresholds": sha256(datasets.THRESHOLDS.read_bytes()).hexdigest(),
            }
        )
        commit = _commit(current)
        if not commit:
            raise ValueError("Cannot identify the checkout commit for the experiment baseline")
        _safe_output(current, self.root)
        experiment_id = uuid4().hex
        directory = self.root / experiment_id
        detail = ExperimentDetail(
            summary=ExperimentSummary(
                id=experiment_id, name=spec.name, status="running", targets=spec.targets
            ),
            spec=spec,
            promotion=_promotion(current, edits, prompts),
        )
        directory.mkdir(parents=True)
        (directory / "spec.yaml").write_text(
            _yaml(spec.model_dump(mode="json")), encoding="utf-8", newline="\n"
        )
        for name, text in files.items():
            (directory / name).write_bytes(text.encode("utf-8"))
        _json(directory / "detail.json", detail)
        live = live_model or variant.model_provider != "offline"
        return Experiment(directory, current, variant, selection, detail, commit, digest, live)

    def _evaluate(self, experiment: Experiment, *, baseline: bool) -> dict[str, Any]:
        targets = experiment.detail.spec.targets
        with TemporaryDirectory(dir=experiment.directory, ignore_cleanup_errors=True) as temporary:
            settings = replace(experiment.settings, home=Path(temporary))
            if "workspace" in targets:
                init_demo(settings)
            if experiment.selection.asymmetry is not None:
                for book in experiment.selection.asymmetry.books:
                    source = self.settings.home / "asymmetry-books" / book.name / "book"
                    if source.is_dir():
                        shutil.copytree(
                            source, settings.home / "asymmetry-books" / book.name / "book"
                        )
            if not baseline:
                settings = replace(experiment.variant_settings, home=settings.home)
            target = (
                ("all" if "workspace" in targets else "world")
                if "world" in targets
                else ("workspace" if "workspace" in targets else "books")
            )
            report = asyncio.run(
                evaluate_suite(
                    settings,
                    experiment.selection.examples,
                    target=target,
                    planted=experiment.selection.planted,
                    asymmetry=experiment.selection.asymmetry,
                    experiment=True,
                )
            )
        return report

    def _baseline(self, experiment: Experiment) -> dict[str, Any]:
        baseline_dir = self.root / "baseline"
        key = experiment.cache_key
        cache = baseline_dir / f"{key}.json"
        with engine_lock(baseline_dir / f"{key}.lock"):
            if cache.is_file():
                baseline: dict[str, Any] = json.loads(cache.read_bytes())
            else:
                baseline = self._evaluate(experiment, baseline=True)
                _json(cache, baseline)
        return baseline

    def run(
        self, experiment: Experiment, *, release: ReleaseSnapshot | None = None
    ) -> ExperimentDetail:
        """Evaluate and publish the terminal state; failures remain visible to the caller."""
        directory, detail = experiment.directory, experiment.detail
        try:
            baseline = self._baseline(experiment) if release is None else {}
            variant = self._evaluate(experiment, baseline=False)
            pair = compare(
                baseline,
                variant,
                commit=experiment.commit,
                dataset_digest=experiment.dataset_digest,
                targets=detail.spec.targets,
                live_model=experiment.live_model,
                release=release,
                inactive_settings=tuple(
                    item.setting
                    for item in detail.spec.overrides
                    if (
                        not experiment.live_model
                        and OPTIONS[item.setting].kind in ("prompt", "text")
                    )
                    or (detail.spec.targets == ("world",) and item.setting.startswith("guardrail."))
                ),
            )
            _json(directory / "report.json", variant)
            _json(directory / "pairwise.json", pair)
            detail = detail.model_copy(
                update={
                    "summary": detail.summary.model_copy(update={"status": "completed"}),
                    "pairwise": pair,
                }
            )
        except Exception:
            LOGGER.exception("Experiment %s failed", detail.summary.id)
            detail = detail.model_copy(
                update={
                    "summary": detail.summary.model_copy(
                        update={
                            "status": "failed",
                            "error": "Evaluation failed. See the runner logs for details.",
                        }
                    ),
                }
            )
        _json(directory / "detail.json", detail)
        return detail
