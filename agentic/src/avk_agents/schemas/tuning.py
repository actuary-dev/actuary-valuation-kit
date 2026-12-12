"""Read-only tuning inventory on the service wire (plan sections 8, 12, 14 and 15)."""

from avk_agents.schemas.provenance import Frozen

type TuningScalar = str | bool | int | float | None
type TuningValue = TuningScalar | tuple[TuningScalar, ...]


class TuningItem(Frozen):
    """One effective setting and its change location (plan sections 8, 12, 14 and 15)."""

    name: str
    value: TuningValue
    source: str
    affects: str
    plan_section: str


class TuningGroup(Frozen):
    """An ordered group of tuning settings (plan sections 8, 12, 14 and 15)."""

    name: str
    items: tuple[TuningItem, ...]


class TuningView(Frozen):
    """The agent service's tuning settings (plan sections 8, 12, 14 and 15)."""

    groups: tuple[TuningGroup, ...]
