"""Deterministic transforms that create derived artefacts (G-5): shocked curves, cohorts and
assumption-group swaps. Each output is content-addressed and recorded with its inputs."""

from __future__ import annotations

from avk_agents.analytics.evidence import package_version

TRANSFORM_PACKAGE = "avk_agents.transforms"


def transform_version() -> str:
    """The version recorded with every artefact: the agent-layer package version."""
    return package_version()
