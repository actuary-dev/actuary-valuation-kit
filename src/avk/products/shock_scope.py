"""Rate channels used to report the reach of a case shock."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ShockChannel:
    """One rate a shock enters, with the cover and opening lives it drives."""

    side: Literal["direct", "ceded"]
    rate: str
    exposure: str
    lives: str
    effects: tuple[str, ...]
    flat: tuple[str, float] | None = None
