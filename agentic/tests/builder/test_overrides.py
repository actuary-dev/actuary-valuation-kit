"""The builder extends the assistant by replacing some of its methods. A replaced method that no
longer takes what the assistant passes would fail only in a running conversation."""

import inspect

import pytest

from avk_agents.assistant.loop import Assistant
from avk_agents.assistant.tools import Toolbox
from avk_agents.builder.chat import BuildingAssistant, BuildingToolbox

REPLACED = [
    (child, parent, name)
    for child, parent in ((BuildingAssistant, Assistant), (BuildingToolbox, Toolbox))
    for name in vars(child)
    if name != "__init__" and callable(getattr(parent, name, None))
]


def test_the_builder_replaces_these_and_no_more() -> None:
    """It names its tools in `specs` and its words in `system`; a turn is the assistant's own."""
    assert {name for *_, name in REPLACED} == {"status", "_approved", "_outcome", "edited"}


@pytest.mark.parametrize(
    ("child", "parent", "name"), REPLACED, ids=[f"{c.__name__}.{n}" for c, _, n in REPLACED]
)
def test_a_replaced_method_takes_what_the_assistant_passes(
    child: type, parent: type, name: str
) -> None:
    mine, theirs = (inspect.signature(getattr(cls, name)).parameters for cls in (child, parent))
    assert [(p.name, p.kind, p.default) for p in mine.values()] == [
        (p.name, p.kind, p.default) for p in theirs.values()
    ]
