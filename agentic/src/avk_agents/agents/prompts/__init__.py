"""Versioned prompt files (plan section 8.3); their hashes go into the AnswerRecord.

Each agent's system prompt is assembled from fixed parts, in the order the plan gives:

1. its role (`<agent>.md`);
2. the no-arithmetic rule, word for word (`common.md`);
3. the semantic measures and sign conventions it may use (generated from the semantic layer);
4. the capability rules (generated from the capability matrix);
5. the output schema (the JSON schema of its response model).

`load(name)` returns a file's text and the SHA-256 of its bytes, so a changed prompt is a new
version in every AnswerRecord that used it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import cache
from importlib.resources import files

from pydantic import BaseModel

from avk_agents.schemas.engine import CapabilityMatrix
from avk_agents.semantic.registry import SemanticLayer

NO_ARITHMETIC_RULE = (
    "You may not perform arithmetic. Every number you mention must be an evidence placeholder. "
    "If a number you need does not exist, request it with a tool."
)

PROMPT_NAMES = (
    "common",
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


@cache
def load(name: str) -> tuple[str, str]:
    """The prompt file `<name>.md` and the SHA-256 of its bytes."""
    if name not in PROMPT_NAMES:
        raise KeyError(f"unknown prompt {name!r}")
    data = files("avk_agents.agents.prompts").joinpath(f"{name}.md").read_bytes()
    return data.decode("utf-8"), hashlib.sha256(data).hexdigest()


def load_for(name: str, overrides: tuple[tuple[str, str], ...]) -> tuple[str, str]:
    """Read the prompt selected by the runtime (plan sections 8.3 and 14)."""
    for role, text in overrides:
        if role == name and role != "common":
            return text, hashlib.sha256(text.encode("utf-8")).hexdigest()
    return load(name)


def prompt_hashes(
    names: Iterable[str], overrides: tuple[tuple[str, str], ...] = ()
) -> dict[str, str]:
    """`{"<name>.md": sha256}` for the AnswerRecord's `prompt_hashes`."""
    return {f"{name}.md": load_for(name, overrides)[1] for name in names}


@dataclass(frozen=True)
class SystemPrompt:
    text: str
    hashes: dict[str, str] = field(default_factory=dict)


def measures_section(semantic: SemanticLayer, products: Iterable[str]) -> str:
    """The semantic measures that apply to the products in scope, with their sign conventions."""
    wanted = set(products)
    lines = ["## Semantic measures", ""]
    used_signs: set[str] = set()
    for key, measure in sorted(semantic.measures.items()):
        if wanted and not any(measure.applies_to(product) for product in wanted):
            continue
        step = "" if measure.step is None else f", step {measure.step}"
        lines.append(
            f"- `{key}`: {measure.label} ({measure.unit}, sign `{measure.sign}`{step}; "
            f"run types {', '.join(measure.run_types)})"
        )
        used_signs.add(measure.sign)
    lines += ["", "## Sign conventions", ""]
    for key in sorted(used_signs):
        lines.append(f"- `{key}`: {semantic.signs[key].explanation.strip()}")
    return "\n".join(lines)


def capability_section(capabilities: CapabilityMatrix, products: Iterable[str]) -> str:
    wanted = set(products)
    lines = ["## Capability rules", ""]
    for code, product in sorted(capabilities.products.items()):
        if wanted and code not in wanted:
            continue
        lines.append(
            f"- `{code}`: run types {', '.join(product.run_types)}; native cases "
            f"{'yes' if product.native_cases else 'no (shocks and AoC steps are separate runs)'}; "
            f"shocks {', '.join(product.supported_shocks)}; IFRS 17 model {product.ifrs17_model}"
        )
    return "\n".join(lines)


def schema_section(response_model: type[BaseModel]) -> str:
    schema = json.dumps(response_model.model_json_schema(), indent=1, sort_keys=True)
    return f"## Output schema\n\nReturn JSON matching this schema:\n\n```json\n{schema}\n```"


def system_prompt(
    agent: str,
    *,
    semantic: SemanticLayer,
    capabilities: CapabilityMatrix,
    products: Iterable[str],
    response_model: type[BaseModel] | None = None,
    extra: Mapping[str, str] | None = None,
    overrides: tuple[tuple[str, str], ...] = (),
) -> SystemPrompt:
    """Assemble an agent's system prompt in the order of plan section 8.3."""
    role, _ = load_for(agent, overrides)
    common, _ = load("common")
    scoped = tuple(products)
    parts = [
        role,
        common,
        measures_section(semantic, scoped),
        capability_section(capabilities, scoped),
    ]
    if response_model is not None:
        parts.append(schema_section(response_model))
    for heading, body in (extra or {}).items():
        parts.append(f"## {heading}\n\n{body}")
    return SystemPrompt(text="\n\n".join(parts), hashes=prompt_hashes((agent, "common"), overrides))
