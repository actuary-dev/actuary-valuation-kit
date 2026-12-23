"""Plain names for variables: `MCEV_BEL_BE` is read as Best estimate liability.

A result column or a formula column is a variable. People read its plain name, and the
variable itself, in capitals, is shown where they need to cite it. The vocabulary is
`labels.json`. The two web apps read the same file, and their tests keep them in step with
this module.
"""

import json
import re
from functools import cache
from importlib.resources import files
from typing import Any

# The unit of every amount of money whose currency is not stated.
MONEY = "$"
_BASIS = re.compile(r"_(RESERVING|BE|MC)$")
_CHANGES = (("_CHANGE_PCT", "change in %"), ("_CHANGE", "change"))


@cache
def _vocabulary() -> dict[str, Any]:
    text = files("avk.outputs").joinpath("labels.json").read_text(encoding="utf-8")
    return dict(json.loads(text))


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _inside(text: str) -> str:
    """A name inside a longer one: its first letter small, unless it starts an acronym."""
    return text if text[:2].isupper() else text[:1].lower() + text[1:]


def _fill(template: str, text: str) -> str:
    return template.format(text if template.startswith("{}") else _inside(text))


def _words(name: str) -> str:
    """A name the vocabulary does not hold as a whole, word by word."""
    capitals = name == name.upper()
    words = [word for word in re.split(r"[_\s]+", name) if word]
    # `_if` closes a name for an amount weighted by survival; `if` is no other word here.
    ending = ""
    if len(words) > 1 and words[-1].lower() == "if":
        words, ending = words[:-1], ", policies in force"
    # A leading `as_` is an asset share column of a participating product.
    if len(words) > 1 and words[0].lower() == "as":
        words[:1] = ["asset", "share"]
    known = _vocabulary()["words"]
    text = " ".join(
        known.get(word.lower(), word if word.isupper() and not capitals else word.lower())
        for word in words
    )
    # `dpf_fund`: the vocabulary's word for `dpf` already ends in "fund".
    return _sentence(re.sub(r"\b(\w+) \1\b", r"\1", text)) + ending


def readable(name: str) -> str:
    """A formula column in plain words: `reins_premiums` is Reinsurance premiums."""
    return _vocabulary()["names"].get(name.upper()) or _words(name)


def _core_label(name: str) -> str:
    """The plain name of a result column given in capitals, without its basis."""
    book = _vocabulary()
    names = book["names"]
    if name in names:
        return str(names[name])
    for group in ("CAPITAL_MODULE", "CAPITAL", "LIABILITY"):
        if name.startswith(f"{group}_"):
            return _fill(book["groups"][group], _words(name[len(group) + 1 :]))
    section, _, rest = name.partition("_")
    if section in book["sections"] and rest:
        return _core_label(rest)
    for group in ("RI", "NB", "EXPECTED"):
        if name.startswith(f"{group}_"):
            return _fill(book["groups"][group], _core_label(name[len(group) + 1 :]))
    for ending, template in book["endings"].items():
        if name.endswith(f"_{ending}") and name[: -len(ending) - 1] in names:
            return _fill(template, names[name[: -len(ending) - 1]])
    return _words(name)


def column_label(name: str) -> str:
    """A result column in plain words, with its basis where the words do not say it:
    `CASHFLOWS_NET_RESERVE_PP_RESERVING` is Net reserve per policy (reserving)."""
    core, _, part = name.partition("__")
    core = core.upper()
    after = f", {part.replace('_', ' ').lower()}" if part else ""
    for ending, words in _CHANGES:
        if core.endswith(ending):
            core, after = core[: -len(ending)], f", {words}{after}"
            break
    found = _BASIS.search(core)
    if found is None:
        return _core_label(core) + after
    core, basis = core[: found.start()], found[1]
    # Some best-estimate columns say so twice: CASHFLOWS_BE_PREMIUMS_BE.
    if basis == "BE":
        core = re.sub(r"^(CASHFLOWS_)BE_", r"\1", core)
    text, words = _core_label(core), str(_vocabulary()["bases"][basis])
    return (text if words in text.lower() else f"{text} ({words})") + after


def product_label(code: str) -> str:
    """A product code in plain words: `CREDIT_LIFE` is Credit life."""
    known = _vocabulary()["products"].get(code)
    return str(known) if known else _sentence(code.replace("_", " ").lower())


def run_type_label(run_type: str) -> str:
    """A run type in plain words: `StressCapital` is Stress capital."""
    return str(_vocabulary()["run_types"].get(run_type, run_type))


def in_currency(units: str, currency: str | None) -> str:
    """Units of money under the currency a run states. A run that states none shows `$`."""
    return units.replace(MONEY, currency) if currency else units
