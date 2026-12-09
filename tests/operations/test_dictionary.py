"""The output dictionary covers every output column and reads TERM's columns as their
formulas define them."""

import polars as pl
import pytest

from avk.api import output_dictionary
from avk.cli import main
from avk.products.registry import ProductRegistry
from avk.runs.operator.dictionary import AGGREGATION, KINDS, reference_page


@pytest.fixture(scope="module")
def dictionary() -> pl.DataFrame:
    return output_dictionary()


def test_every_output_column_has_one_row_per_table(dictionary):
    registry = ProductRegistry.default()
    for code in registry.codes():
        factory = registry.for_code(code)
        schema = factory.output_schema("Valuation")
        rows = dictionary.filter(pl.col("Product") == code)
        both = rows.filter(pl.col("Table") != "seriatim")["Output"].to_list()
        assert both == [name for name, _, _ in (*schema.keys, *schema.entries)], code
        seriatim = rows.filter(pl.col("Table") == "seriatim")["Output"].to_list()
        assert seriatim == [name for name, _, _, _ in schema.seriatim], code
        assert set(rows["Kind"]) <= set(KINDS)
        known = tuple(AGGREGATION.values())
        assert all(text.startswith(known) for text in rows["Aggregation"]), code
        for name, (numerator, denominator, _basis, sign) in factory.aggregate_ratios(
            schema
        ).items():
            row = rows.filter((pl.col("Output") == name) & (pl.col("Table") != "seriatim"))
            assert row["Kind"].to_list() == ["book ratio"]
            assert row.row(0, named=True)["Numerator"] == numerator
            assert row.row(0, named=True)["Denominator"] == denominator
            assert row.row(0, named=True)["Ratio_Sign"] == sign


# Read from the TERM formulas (see docs/output-conventions.md): kind and units.
TERM = {
    "Projection_Step": ("key", None),
    "decrements_deaths_BE": ("flow", "lives"),
    "decrements_lives_so_begin_BE": ("opening stock", "lives"),
    "decrements_lives_so_end_BE": ("closing stock", "lives"),
    "cashflows_be_premiums_BE": ("flow", "currency"),
    "cashflows_be_death_benefits_BE": ("flow", "currency"),
    "cashflows_be_reserves_BE": ("closing stock", "currency"),
    "cashflows_increase_in_reserves_BE": ("flow", "currency"),
    "cashflows_interest_on_reserves_BE": ("flow", "currency"),
    "cashflows_required_solvency_capital_BE": ("closing stock", "currency"),
    "cashflows_gross_sar_BE": ("closing stock", "currency"),
    "cashflows_discounted_net_cf_reserving": ("present value", "currency"),
    "cashflows_discounted_cf_with_reins_reserving": ("present value", "currency"),
    "MCEV_bel_BE": ("present value", "currency"),
    "MCEV_pvfp_BE": ("present value", "currency"),
    "MCEV_interest_on_reserve_BE": ("flow", "currency"),
    "MCEV_bel_pp_BE": ("book ratio", "currency per life"),
    "cashflows_gross_reserve_pp_reserving": ("book ratio", "currency per life"),
}


def test_term_columns_read_as_their_formulas_define_them(dictionary):
    rows = dictionary.filter((pl.col("Product") == "TERM") & (pl.col("Table") != "seriatim"))
    found = {row["Output"]: row for row in rows.iter_rows(named=True)}
    for output, (kind, units) in TERM.items():
        assert found[output]["Kind"] == kind, output
        if units is not None:
            assert found[output]["Units"] == units, output
    bel = found["MCEV_bel_pp_BE"]
    assert (bel["Numerator"], bel["Denominator"], bel["Ratio_Sign"]) == (
        "bel",
        "eligible_reserve_lives",
        -1.0,
    )
    assert bel["Numerator_Output"] == "MCEV_bel_BE"
    assert found["cashflows_gross_reserve_pp_reserving"]["Numerator_Output"] is None
    assert found["cashflows_net_cashflows_reserving"]["Sign"].startswith("positive when")
    assert found["cashflows_be_reserves_BE"]["Owner"] == "ProfitSignature"
    assert found["cashflows_be_death_benefits_BE"]["Formula"] == (
        "policy.Sum_Assured * deaths@be * (t > 0)"
    )
    seriatim = dictionary.filter((pl.col("Product") == "TERM") & (pl.col("Table") == "seriatim"))
    gross = seriatim.filter(pl.col("Output") == "cashflows_gross_reserve_pp_reserving")
    assert gross.row(0, named=True)["Kind"] == "per-policy value"
    assert gross.row(0, named=True)["Step"] == "0"


def test_the_reference_page_lists_every_product(dictionary):
    page = reference_page(dictionary)
    for code in ProductRegistry.default().codes():
        assert f"\n## {code}\n" in page
    assert "| `MCEV_bel_pp_BE` | `bel` | `eligible_reserve_lives` | -1 | `MCEV_bel_BE` |" in page


def test_cli_writes_the_dictionary(tmp_path, capsys):
    target = tmp_path / "dictionary.csv"
    assert main(["outputs", "dictionary", "TERM", "--csv", str(target)]) == 0
    written = pl.read_csv(target)
    assert set(written["Product"]) == {"TERM"}
    assert main(["outputs", "dictionary", "TERM"]) == 0
    assert "TERM cashflows_be_reserves_BE: closing stock, currency" in capsys.readouterr().out
