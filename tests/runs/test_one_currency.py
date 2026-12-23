"""A run that adds or subtracts amounts takes them in one currency only."""

import copy
import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from avk import api
from avk.demo.generate import generate


class Books:
    """Invented Term and credit life books, each with a currency of its own."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        for code in ("TERM", "CREDIT_LIFE"):
            generate(folder / code, code, 12, 209)

    def settings(self, name: str, code: str = "TERM") -> dict[str, Any]:
        path = self.folder / code / f"{name}.json"
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data

    def currency(self, name: str, *files: str) -> None:
        for file in files:
            path = self.folder / file
            frame = pl.read_csv(path, infer_schema=False)
            frame.with_columns(pl.lit(name).alias("Currency")).write_csv(path)

    def both(self, settings: dict[str, Any]) -> dict[str, Any]:
        """The run of Term with credit life beside it."""
        settings = copy.deepcopy(settings)
        for key, value in self.settings("capital", "CREDIT_LIFE")["Inputs"]["Replace"].items():
            settings["Inputs"]["Replace"].setdefault(key, value)
        return settings | {"Products_to_run": ["TERM", "CREDIT_LIFE"]}

    def check(self, settings: dict[str, Any]) -> None:
        path = self.folder / "TERM" / "checked.json"
        path.write_text(json.dumps(settings), encoding="utf-8")
        api.check(path)

    def refused(self, settings: dict[str, Any], *parts: str) -> None:
        with pytest.raises(api.ConfigError) as error:
            self.check(settings)
        for part in (*parts, "AVK does not convert currencies"):
            assert part in str(error.value)


@pytest.fixture
def books(tmp_path: Path) -> Books:
    return Books(tmp_path)


def test_capital_over_products_needs_one_currency(books: Books) -> None:
    books.currency("GBP", "TERM/policies.csv", "CREDIT_LIFE/policies.csv")
    capital = books.both(books.settings("capital"))
    books.check(capital)
    books.currency("USD", "CREDIT_LIFE/policies.csv")
    books.refused(
        capital,
        "over the products",
        "TERM in the base is in GBP",
        "in USD",
    )
    # The products of a valuation stand side by side: nothing adds them up.
    books.check(books.both(books.settings("valuation")))


@pytest.mark.parametrize("name", ["mortality", "the base", "Base case"])
def test_a_stress_needs_the_currency_of_the_base(books: Books, name: str) -> None:
    books.currency("GBP", "TERM/policies.csv")
    path = books.folder / "TERM" / "policies.csv"
    (path.parent / "stressed.csv").write_bytes(path.read_bytes())
    capital = books.settings("capital")
    case = {
        "Name": name,
        "Risk": "mortality",
        "Shocks": {"mortality": {"Multiplicative": 1.15}},
        "Overrides": {"Policy_Data": {"policies_term": str(path.parent / "stressed.csv")}},
    }
    capital["Stress_Set"] = {"Cases": [case]}
    books.check(capital)
    books.currency("USD", "TERM/stressed.csv")
    books.refused(capital, "TERM: stress capital", "the base is in GBP", "is in USD")


@pytest.mark.parametrize("changed", ["opening_policies.csv", "closing_policies.csv"])
def test_a_roll_forward_needs_one_currency(books: Books, changed: str) -> None:
    books.currency("GBP", "TERM/opening_policies.csv", "TERM/closing_policies.csv")
    books.check(books.settings("rollforward"))
    books.currency("USD", f"TERM/{changed}")
    books.refused(books.settings("rollforward"), "TERM: the roll-forward", "Opening is in ")


def test_a_risk_adjustment_over_products_needs_one_currency(books: Books) -> None:
    books.currency("GBP", "TERM/policies.csv", "CREDIT_LIFE/policies.csv")
    capital = books.both(books.settings("capital"))
    stress = capital.pop("Stress_Set")
    measured = capital | {"Run_Type": "IFRS17", "IFRS17": books.settings("measurement")["IFRS17"]}
    del measured["IFRS17"]["RA_Ratio"]
    stress["Settings"]["Discount_Curve"] = measured["IFRS17"]["Current_Curve"]
    measured["IFRS17"] |= {"RA_Method": "cost_of_capital", "Stress_Set": stress}
    books.check(measured)
    books.currency("USD", "CREDIT_LIFE/policies.csv")
    assert stress["Settings"]["Aggregation"] == "portfolio"
    books.refused(measured, "risk adjustment over the products", "CREDIT_LIFE is in USD")
    stress["Settings"]["Aggregation"] = "policy"  # nothing is added over products
    books.check(measured)


def test_two_products_that_each_name_a_currency_in_one_state_only(books: Books) -> None:
    """Term says GBP in the base, credit life USD under stress: the pool still holds both."""
    term, credit = (books.folder / code / "policies.csv" for code in ("TERM", "CREDIT_LIFE"))
    (term.parent / "silent.csv").write_bytes(term.read_bytes())
    (credit.parent / "dollar.csv").write_bytes(credit.read_bytes())
    books.currency("GBP", "TERM/policies.csv")
    books.currency("USD", "CREDIT_LIFE/dollar.csv")
    capital = books.both(books.settings("capital"))
    replaced = {
        "policies_term": str(term.parent / "silent.csv"),
        "policies_credit_life": str(credit.parent / "dollar.csv"),
    }
    case = {
        "Name": "higher",
        "Risk": "mortality",
        "Shocks": {"mortality": {"Multiplicative": 1.15}},
        "Overrides": {"Policy_Data": replaced},
    }
    capital["Stress_Set"] |= {"Cases": [case], "Correlation": {"mortality": {"mortality": 1.0}}}
    books.refused(capital, "TERM in the base is in GBP", "CREDIT_LIFE in stress higher is in USD")


def test_contributions_and_movement_need_one_currency(books: Books) -> None:
    folder = books.folder / "TERM"
    (folder / "other.csv").write_bytes((folder / "policies.csv").read_bytes())
    books.currency("GBP", "TERM/policies.csv")
    books.currency("USD", "TERM/other.csv")
    settings = books.settings("valuation")
    replaced = {"Policy_Data": {"policies_term": str(folder / "other.csv")}}
    settings["Cases"] = [{"Name": "Alt", "Overrides": replaced}]
    first, second = folder / "first.json", folder / "second.json"
    first.write_text(json.dumps(settings), encoding="utf-8")
    with pytest.raises(api.ConfigError, match="case 'Alt' replaces policy data; compare two runs"):
        api.policy_contributions(first, case="Alt", output=books.folder / "out")
    # The two run files declare their currency; the policies do not name one.
    for path, currency, date in ((first, "GBP", "2025-12-31"), (second, "USD", "2026-03-31")):
        data = books.settings("valuation") | {"Currency": currency, "Valuation_Date": date}
        data["Inputs"]["Replace"]["policies_term"]["Path"] = str(folder / "plain.csv")
        path.write_text(json.dumps(data), encoding="utf-8")
    plain = pl.read_csv(folder / "policies.csv", infer_schema=False)
    plain.drop("Currency").write_csv(folder / "plain.csv")
    with pytest.raises(api.InputError, match="several currencies"):
        api.explain_movement(first, second, output=books.folder / "moved")
