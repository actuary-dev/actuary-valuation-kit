"""Where AVK's own source is. Only the standard library: `avk-mcp` asks before it loads the rest."""

from pathlib import Path


def is_avk_source(root: Path) -> bool:
    return (root / "src" / "avk").is_dir()


def source_root() -> Path | None:
    """The repository that this package runs from, or nothing for an installed copy."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "agentic").is_dir() and is_avk_source(parent):
            return parent
    return None
