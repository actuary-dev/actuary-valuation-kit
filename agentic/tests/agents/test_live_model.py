"""One end-to-end question on real chat models (plan 8.3). Deselected by default (`-m "not
live_model"` in pyproject); run it by hand with `uv run pytest -m live_model` and an API key.

The tools still come from the invented demo world, so the only outside call is to the model
provider; the answer must still pass the real audit or end with a stated reason.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from avk_agents.agents.models import ModelFactory
from avk_agents.agents.text import assert_no_free_digits
from avk_agents.config import Settings

from . import support

pytestmark = pytest.mark.live_model


@pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), reason="needs ANTHROPIC_API_KEY")
def test_q1_on_live_models(tmp_path: Path) -> None:
    settings = Settings.from_env(home=tmp_path / "home")
    models = ModelFactory(settings, provider="anthropic")
    rt = support.runtime(tmp_path, models=models)
    outcome = asyncio.run(support.ask(rt, support.Q1))
    assert outcome.status in ("answered", "insufficient_evidence")
    if outcome.status == "answered":
        assert outcome.state["audit"].verdict in ("pass", "qualified")
        assert_no_free_digits(outcome.state["draft"].markdown, "live draft")
    else:
        assert outcome.state["reason"]
    (record,) = rt.ledger.answers("thread-1")
    assert set(record.models) == {"strong", "mid", "small"}
