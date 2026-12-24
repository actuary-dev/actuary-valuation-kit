"""The capability matrix and the analysis-of-change groups (plan section 6.1).

`load` is the curated matrix (`semantic/product_capabilities.yaml`, checked against the engine
by tests/test_capabilities_contract.py). `aoc_config` reads `semantic/aoc_groups.yaml`: per
product, the logical tables of each input group, the headline columns of an analysis of change
and the columns of a shock ladder.
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache
from importlib import resources
from typing import Any, get_args

import yaml
from pydantic import model_validator

from avk_agents.schemas.engine import AocGroup, CapabilityMatrix
from avk_agents.schemas.provenance import Frozen
from avk_agents.semantic.registry import capabilities as curated_capabilities


def load() -> CapabilityMatrix:
    return curated_capabilities()


AOC_GROUPS: tuple[str, ...] = get_args(AocGroup)


class ProductGroups(Frozen):
    step: int
    headline: tuple[str, ...]
    groups: dict[str, tuple[str, ...]]

    @model_validator(mode="after")
    def every_group(self) -> ProductGroups:
        if set(self.groups) != set(AOC_GROUPS):
            raise ValueError(f"groups must be exactly {AOC_GROUPS}")
        return self

    def tables(self, groups: Iterable[str]) -> tuple[str, ...]:
        return tuple(sorted({t for g in groups for t in self.groups[g]}))


class LadderColumns(Frozen):
    step: int
    columns: tuple[str, ...]


class AocConfig(Frozen):
    products: dict[str, ProductGroups]
    ladder: dict[str, LadderColumns]


@lru_cache(maxsize=1)
def aoc_config() -> AocConfig:
    text = (resources.files("avk_agents.semantic") / "aoc_groups.yaml").read_text("utf-8")
    raw: dict[str, Any] = yaml.safe_load(text)
    return AocConfig.model_validate(raw)
