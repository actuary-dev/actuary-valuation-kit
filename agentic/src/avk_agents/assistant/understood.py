"""What the assistant understood before a run, in one line that a person can correct by typing.

The line is written from the setup as the engine checked it, so it also names what nobody said:
the book, the date and the settings that count."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

from .reading import listed

Json = dict[str, Any]
CORRECT = "If that is not right, type what should be different."
SHOWN_CASES = 4


def on_date(day: str) -> str:
    then = date.fromisoformat(day[:10])
    return f"{then.day} {then:%B %Y}"


def line(
    seen: Sequence[Json],
    names: Sequence[str],
    run_file: str,
    changed: Sequence[str] = (),
    *,
    how: str = "",
    measure: str | None = None,
    besides: str = "",
) -> str:
    """`seen` holds the engine's check of each book in `names`. `changed` are the changes in
    words, and `how` says whether they come together or one at a time."""
    books, dates, terms, paths = [], [], [], []
    for name, check in zip(names, seen, strict=True):
        policies = (check.get("work") or {}).get("policies")
        books.append(f"the {policies:,} policies of {name}" if policies else name)
        scope = check.get("scope") or {}
        dates.append(scope.get("valuation_date"))
        terms.append(scope.get("projection_term"))
        paths += [int(path.get("count") or 1) for path in (scope.get("paths") or {}).values()]
    said = f"I understood: value {listed(books)}"
    if len(set(dates)) == 1 and dates[0]:
        said += f" at {on_date(str(dates[0]))}"
    if len(set(terms)) == 1 and terms[0]:
        said += f", {terms[0]} years ahead"
    if max(paths, default=1) > 1:
        said += f" on {max(paths):,} scenarios"
    said += f", with the settings in {run_file}"
    words = [f"{text[0].lower()}{text[1:]}" for text in changed]
    if words:
        said += f", and with {listed(words)}{f', {how}' if how and len(words) > 1 else ''}"
    cases = [
        str(name) for name in (seen[0].get("scope") or {}).get("cases") or () if name != "Base"
    ]
    if cases and not words:
        more = f" and {len(cases) - SHOWN_CASES} more" if len(cases) > SHOWN_CASES else ""
        shown = cases[:SHOWN_CASES]
        said += f", and with its own cases {', '.join(shown) if more else listed(shown)}{more}"
    said += f". Then show the {measure}" if measure else ""
    rest = besides or ("Nothing else changes." if words else "Nothing is changed.")
    return f"{said}. {rest} {CORRECT}"


def invented(label: str, policies: int, later: Sequence[str] = ()) -> str:
    """The same line for a book that is made up first. `later` are changes that wait for it."""
    rest = "Nothing in it is about your own policies."
    if words := [f"{text[0].lower()}{text[1:]}" for text in later]:
        rest = f"The run with {listed(words)} comes after it."
    return (
        f"I understood: make {policies:,} invented {label} policies, fill in every assumption with "
        f"invented values, and value them as they are. {rest} {CORRECT}"
    )
