"""Personal-data scanning (plan section 15 R9): addresses need an alphabetic top-level domain,
so versioned tool ids are not mistaken for e-mail addresses; tokens stay out of events."""

from __future__ import annotations

from avk_agents.agents.gateway import loggable
from avk_agents.governance.redaction import REDACTED, contains_private_text, scrub_text


def test_tool_ids_with_versions_are_not_email_addresses() -> None:
    assert not contains_private_text("methodology-docs/get_regulatory_reference@1.0.0")
    assert not contains_private_text("docs/products/unit-linked.md#stress-capital@f2148e0")
    assert contains_private_text("Contact fake@mail.test")
    assert contains_private_text("write to a.person+x@example.co.uk")
    assert scrub_text("ask fake@mail.test") == f"ask {REDACTED}"


def test_approval_tokens_are_masked_in_logged_arguments() -> None:
    arguments = {"approval_token": "tok_abc", "purpose": "Chained AoC", "request": {"x": 1}}
    assert loggable(arguments) == {
        "approval_token": REDACTED,
        "purpose": "Chained AoC",
        "request": {"x": 1},
    }
    assert loggable({"approval_token": None}) == {"approval_token": None}
