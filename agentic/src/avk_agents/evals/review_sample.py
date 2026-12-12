"""Build a review workspace of released answers for an actuarial reviewer (plan §§11 M1 and 14).

`evals/datasets/review_sample.yaml` lists 30 questions. `build_sample` asks each in turn as a
service thread with the offline models (`evals.driver.Session`), decides every card as the
evaluation does (a reviewer releases, the example's policy approves or rejects compute), and
leaves the threads and released answers in the workspace's ledger. A reviewer then serves the
workspace and works through `#/review`. Nothing here records a review or a score.

Targets:
- `world`: the invented demo world of the agent tests, with no engine and no network;
- `workspace`: a demo workspace (`avk-agents demo init`), whose compute runs the engine under
  `AVK_AGENTS_ENGINE_LOCK`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import Field, model_validator

from avk_agents.config import Settings
from avk_agents.schemas.provenance import Frozen
from avk_agents.service.wiring import ServiceGateway

from .datasets import DATASETS, Example, examples
from .driver import Session

SAMPLE = DATASETS / "review_sample.yaml"
SAMPLE_SIZE = 30  # plan §11 M1: an actuarial reviewer signs off 30 answers


class SampleEntry(Frozen):
    """An evaluation example by id, or a phrasing variant with its own id and question."""

    example: str | None = None
    id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]*$")
    question: str | None = Field(default=None, min_length=3, max_length=2000)
    decide: Literal["approve", "reject"] = "approve"

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.example is None) == (self.question is None) or (
            self.question is not None and self.id is None
        ):
            raise ValueError("Name an example, or give a variant both an id and a question")
        return self


def sample_examples(path: Path = SAMPLE, root: Path = DATASETS) -> tuple[Example, ...]:
    """The sample's questions as evaluation examples, in file order, ids unique."""
    with path.open(encoding="utf-8") as stream:
        entries = [SampleEntry.model_validate(e) for e in yaml.safe_load(stream)["questions"]]
    known = {example.id: example for example in examples("golden", "adversarial", root=root)}
    chosen: list[Example] = []
    for entry in entries:
        if entry.example is not None:
            if entry.example not in known:
                raise ValueError(f"No evaluation example {entry.example!r}")
            base = known[entry.example]
            chosen.append(
                Example(id=base.id, kind=base.kind, question=base.question, decide=base.decide)
            )
        else:
            assert entry.id is not None and entry.question is not None
            chosen.append(
                Example(id=entry.id, kind="golden", question=entry.question, decide=entry.decide)
            )
    ids = [example.id for example in chosen]
    if len(set(ids)) != len(ids) or len({e.question for e in chosen}) != len(chosen):
        raise ValueError("Sample ids and questions must be unique")
    return tuple(chosen)


@dataclass(frozen=True)
class SampleAnswer:
    id: str
    question: str
    status: str
    verdict: str | None
    answer_id: str | None


class SampleError(Exception):
    """The workspace cannot take the sample."""


async def build_sample(
    settings: Settings,
    chosen: Sequence[Example],
    *,
    target: Literal["world", "workspace"],
    tools: ServiceGateway | None = None,
    worker: bool = True,
) -> list[SampleAnswer]:
    """Ask every question in one session over the workspace; refuse a workspace with answers."""
    results: list[SampleAnswer] = []
    async with Session(settings, target, tools=tools, worker=worker) as session:
        existing = session.wiring.ledger.answers()
        if existing:
            raise SampleError(
                f"{settings.home} already holds {len(existing)} answers; use a new --home."
            )
        for example in chosen:
            run = await session.run(example)
            answer = run.view.answer
            results.append(
                SampleAnswer(
                    id=example.id,
                    question=example.question,
                    status=run.status,
                    verdict=run.view.summary.verdict,
                    answer_id=answer.answer_id if answer and answer.status == "answered" else None,
                )
            )
    return results
