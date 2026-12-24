"""Frozen tuning experiment contracts (plan sections 11 M3, 14 and 15 R11)."""

from __future__ import annotations

import re
from typing import Literal, Self

from pydantic import Field, StrictFloat, StrictInt, StrictStr, field_validator, model_validator

from .provenance import Frozen

ExperimentTarget = Literal["world", "workspace", "planted_books", "asymmetry_books"]
ValueKind = Literal["integer", "number", "text", "prompt", "subset"]
OverrideValue = StrictInt | StrictFloat | StrictStr | tuple[StrictStr, ...]
MetricUnit = Literal["rate", "seconds", "count", "tokens"]

MODEL_ROLES = (
    "intake",
    "planner",
    "aoc",
    "cross_basis",
    "sensitivity",
    "data_analyst",
    "methodology",
    "synthesiser",
    "critic",
)
JOB_ROLES = ("viewer", "requester", "reviewer", "admin")
RESOURCE_CAPS = ("max_policies", "max_projections", "max_paths", "max_active_jobs_per_user")


class SettingOption(Frozen):
    setting: str
    label: str
    kind: ValueKind
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()


def _graph(
    key: str, label: str, minimum: int, maximum: int, *, number: bool = False
) -> SettingOption:
    return SettingOption(
        setting=f"graph.{key}",
        label=label,
        kind="number" if number else "integer",
        minimum=minimum,
        maximum=maximum,
    )


OPTIONS = {
    option.setting: option
    for option in (
        _graph("step_limit", "Graph step limit", 1, 10_000),
        _graph("max_clarifications", "Clarifications", 0, 100),
        _graph("max_rejections", "Plan rejections", 1, 100),
        _graph("max_compute_tasks", "Compute tasks per plan", 0, 100),
        _graph("max_audit_replans", "Audit re-plans", 0, 100),
        _graph("max_retries_per_task", "Tool retries per task", 0, 100),
        _graph("max_tool_calls", "Tool calls per question", 1, 10_000),
        _graph("max_model_seconds", "Model seconds per question", 1, 3_600, number=True),
        _graph("poll_seconds", "Job poll seconds", 1, 25),
        _graph("long_job_seconds", "Long job estimate seconds", 0, 3_600, number=True),
        *(
            SettingOption(
                setting=f"model.{role}",
                label=f"{role.replace('_', ' ').capitalize()} model",
                kind="text",
            )
            for role in MODEL_ROLES
        ),
        *(
            SettingOption(setting=f"prompt.{role}", label=f"{role}.md", kind="prompt")
            for role in MODEL_ROLES
        ),
        *(
            SettingOption(
                setting=f"guardrail.{role}.{cap}",
                label=f"{role}.{cap}",
                kind="integer",
                minimum=1,
                maximum=1_000_000,
            )
            for role in JOB_ROLES
            for cap in RESOURCE_CAPS
        ),
        SettingOption(setting="dataset.golden", label="Golden subset", kind="subset"),
        SettingOption(setting="dataset.adversarial", label="Adversarial subset", kind="subset"),
        SettingOption(setting="dataset.planted_books", label="Planted books subset", kind="subset"),
        SettingOption(
            setting="dataset.asymmetry_books", label="Asymmetry books subset", kind="subset"
        ),
    )
}
FORBIDDEN = (
    "Audit check activation and severity, tolerance classes, approval requirements and roles, "
    "privacy rules, redaction and evaluation thresholds are forbidden."
)
PROMPT_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\.md")
MAX_PROMPT_BYTES = 64 * 1024


class Override(Frozen):
    """One explicitly allowed change (plan section 14)."""

    setting: str
    value: OverrideValue

    @field_validator("setting")
    @classmethod
    def allowed(cls, setting: str) -> str:
        if setting not in OPTIONS:
            raise ValueError(f"Override {setting!r} is forbidden or unknown. {FORBIDDEN}")
        return setting

    @model_validator(mode="after")
    def validate_value(self) -> Self:
        option = OPTIONS[self.setting]
        value = self.value
        if option.kind in ("integer", "number"):
            valid_type = isinstance(value, int) or (
                option.kind == "number" and isinstance(value, float)
            )
            if (
                not valid_type
                or not isinstance(value, (int, float))
                or option.minimum is None
                or option.maximum is None
                or not option.minimum <= value <= option.maximum
            ):
                raise ValueError(
                    f"{self.setting} needs a {option.kind} from {option.minimum:g} "
                    f"to {option.maximum:g}"
                )
        elif option.kind == "subset":
            if not isinstance(value, tuple) or not value or len(set(value)) != len(value):
                raise ValueError(f"{self.setting} needs a nonempty list of unique dataset IDs")
        elif option.kind == "prompt":
            if not isinstance(value, str) or not PROMPT_FILE.fullmatch(value):
                raise ValueError(f"{self.setting} needs a local .md filename")
        elif not isinstance(value, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}", value
        ):
            raise ValueError(f"{self.setting} needs a model ID")
        return self


class ExperimentSpec(Frozen):
    """The persisted YAML spec (plan section 14)."""

    name: str = Field(min_length=1, max_length=100, pattern=r"\S")
    overrides: tuple[Override, ...] = Field(max_length=len(OPTIONS))
    targets: tuple[ExperimentTarget, ...] = Field(default=("world",), min_length=1, max_length=4)

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len({item.setting for item in self.overrides}) != len(self.overrides):
            raise ValueError("A setting can only be overridden once")
        if len(set(self.targets)) != len(self.targets):
            raise ValueError("Targets must be unique")
        return self


class PromptFile(Frozen):
    filename: str = Field(pattern=PROMPT_FILE.pattern)
    text: str = Field(min_length=1, max_length=MAX_PROMPT_BYTES)


class ExperimentRequest(Frozen):
    spec: ExperimentSpec
    prompt_files: tuple[PromptFile, ...] = Field(default=(), max_length=len(MODEL_ROLES))


class MetricComparison(Frozen):
    name: str
    unit: MetricUnit
    baseline: float | None
    variant: float | None
    threshold: float | None
    rule: Literal[">=", "<=", "<"]
    no_regression: bool | None


class Observation(Frozen):
    status: str
    expectation_met: bool
    audit_verdict: str | None
    seconds: float
    tokens: int | None = None
    problems: tuple[str, ...] = ()


class ExampleComparison(Frozen):
    id: str
    target: ExperimentTarget
    baseline: Observation
    variant: Observation


class PairwiseReport(Frozen):
    commit: str
    dataset_digest: str
    targets: tuple[ExperimentTarget, ...]
    metrics: tuple[MetricComparison, ...]
    examples: tuple[ExampleComparison, ...]
    no_regression: bool
    narrative_quality: Literal["not judged offline", "not judged"]
    inactive_settings: tuple[str, ...] = ()
    baseline_release: str | None = None
    baseline_commit: str | None = None


class Promotion(Frozen):
    file: str
    diff: str


class ExperimentSummary(Frozen):
    id: str
    name: str
    status: Literal["running", "completed", "failed"]
    targets: tuple[ExperimentTarget, ...]
    error: str | None = None


class ExperimentDetail(Frozen):
    summary: ExperimentSummary
    spec: ExperimentSpec
    pairwise: PairwiseReport | None = None
    promotion: tuple[Promotion, ...] = ()


class ExperimentCatalog(Frozen):
    experiments: tuple[ExperimentSummary, ...]
    settings: tuple[SettingOption, ...]
    targets: tuple[ExperimentTarget, ...] = ("world",)
