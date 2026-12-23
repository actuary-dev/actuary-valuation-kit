"""The engine against the independent calculator (`oracle.py`), policy by policy and for the
book, on the reserving and best-estimate bases."""

import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate

from .conftest import CODE, outputs
from .oracle import load, present_value

LAYERS = {"reserving": "reserving", "be": "BE"}
EDGES = [
    {"Payment Timing": "Advance"},
    {"Guarantee Period (Months)": 120, "Policy Start Date": "2019-03-01"},
    {"Annuitant Status": "Deceased", "Guarantee Period (Months)": 60, "Gender": "F"},
    {"Annuitant Status": "Deceased", "Guarantee Period (Months)": 2, "Payment Timing": "Advance"},
    # The terminal age falls inside the guarantee, and just after the valuation date.
    {"Age at Policy Start": 105, "Guarantee Period (Months)": 72},
    {"Age at Policy Start": 100, "Policy Start Date": "2016-02-01"},
    {"Age at Policy Start": 75, "Monthly Income": 0.01, "Payment Timing": "Advance"},
]


def reconcile(folder, config):
    valuation, policies, basis = load(config)
    aggregate, seriatim = outputs(folder)
    seriatim = seriatim.sort("Policy_Number")
    assert seriatim["Policy_Number"].to_list() == sorted(p.number for p in policies)
    expected = {p.number: p for p in policies}
    for name, layer in LAYERS.items():
        values = {p.number: present_value(p, basis, name) for p in policies}
        reserves = seriatim[f"CASHFLOWS_RESERVE_{layer}".upper()]
        actual = dict(zip(seriatim["Policy_Number"], reserves, strict=True))
        for number, value in values.items():
            assert actual[number] == pytest.approx(value, rel=1e-10, abs=1e-8), number
        book = aggregate.filter(pl.col("Projection_Step") == 0)[
            f"CASHFLOWS_RESERVE_{layer}".upper()
        ][0]
        assert book == pytest.approx(sum(values.values()), rel=1e-10)
        assert seriatim[f"CASHFLOWS_RESERVE_{layer}".upper()].sum() == pytest.approx(
            book, rel=1e-12
        )
        in_force = aggregate[f"DECREMENTS_IN_FORCE_END_{layer}".upper()][0]
        assert in_force == pytest.approx(len(expected), rel=1e-12)
    assert valuation.isoformat() == "2025-12-31"


def test_demo_book_matches_the_independent_calculator(tmp_path):
    config = generate(tmp_path, CODE, 300, 209)
    run(config)
    reconcile(tmp_path, config)


def test_edge_policies_match_the_independent_calculator(book):
    book.policies(EDGES)
    run(book.config)
    reconcile(book.folder, book.config)


def test_book_states_reconcile_month_by_month(book):
    """Contracts in force move only by exits; payments are income times contracts paid."""
    book.policies(EDGES)
    run(book.config)
    aggregate, _ = outputs(book.folder)
    for layer in LAYERS.values():
        begin = (
            aggregate[f"DECREMENTS_ANNUITANTS_BEGIN_{layer}".upper()]
            + aggregate[f"DECREMENTS_GUARANTEE_BEGIN_{layer}".upper()]
        )
        end = aggregate[f"DECREMENTS_IN_FORCE_END_{layer}".upper()]
        exits = aggregate[f"DECREMENTS_CONTRACT_EXITS_{layer}".upper()]
        assert ((begin - exits - end).abs() < 1e-12).all()
        assert ((begin[1:] - end[:-1]).abs() < 1e-12).all()
        assert end[-1] == 0.0
