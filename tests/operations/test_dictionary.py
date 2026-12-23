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
    "DECREMENTS_DEATHS_BE": ("flow", "lives"),
    "DECREMENTS_LIVES_SO_BEGIN_BE": ("opening stock", "lives"),
    "DECREMENTS_LIVES_SO_END_BE": ("closing stock", "lives"),
    "CASHFLOWS_BE_PREMIUMS_BE": ("flow", "$"),
    "CASHFLOWS_BE_DEATH_BENEFITS_BE": ("flow", "$"),
    "CASHFLOWS_BE_RESERVES_BE": ("closing stock", "$"),
    "CASHFLOWS_INCREASE_IN_RESERVES_BE": ("flow", "$"),
    "CASHFLOWS_INTEREST_ON_RESERVES_BE": ("flow", "$"),
    "CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE": ("closing stock", "$"),
    "CASHFLOWS_GROSS_SAR_BE": ("closing stock", "$"),
    "CASHFLOWS_DISCOUNTED_NET_CF_RESERVING": ("present value", "$"),
    "CASHFLOWS_DISCOUNTED_CF_WITH_REINS_RESERVING": ("present value", "$"),
    "MCEV_BEL_BE": ("present value", "$"),
    "MCEV_PVFP_BE": ("present value", "$"),
    "MCEV_INTEREST_ON_RESERVE_BE": ("flow", "$"),
    "MCEV_BEL_PP_BE": ("book ratio", "$"),
    "CASHFLOWS_GROSS_RESERVE_PP_RESERVING": ("book ratio", "$"),
}


def test_term_columns_read_as_their_formulas_define_them(dictionary):
    rows = dictionary.filter((pl.col("Product") == "TERM") & (pl.col("Table") != "seriatim"))
    found = {row["Output"]: row for row in rows.iter_rows(named=True)}
    for output, (kind, units) in TERM.items():
        assert found[output]["Kind"] == kind, output
        if units is not None:
            assert found[output]["Units"] == units, output
    bel = found["MCEV_BEL_PP_BE"]
    assert (bel["Numerator"], bel["Denominator"], bel["Ratio_Sign"]) == (
        "bel",
        "eligible_reserve_lives",
        -1.0,
    )
    assert bel["Numerator_Output"] == "MCEV_BEL_BE"
    assert found["CASHFLOWS_GROSS_RESERVE_PP_RESERVING"]["Numerator_Output"] is None
    assert found["CASHFLOWS_NET_CASHFLOWS_RESERVING"]["Sign"].startswith("positive when")
    assert found["CASHFLOWS_BE_RESERVES_BE"]["Owner"] == "ProfitSignature"
    assert found["CASHFLOWS_BE_DEATH_BENEFITS_BE"]["Formula"] == (
        "policy.Sum_Assured * deaths@be * (t > 0)"
    )
    seriatim = dictionary.filter((pl.col("Product") == "TERM") & (pl.col("Table") == "seriatim"))
    gross = seriatim.filter(pl.col("Output") == "CASHFLOWS_GROSS_RESERVE_PP_RESERVING")
    assert gross.row(0, named=True)["Kind"] == "per-policy value"
    assert gross.row(0, named=True)["Step"] == "0"


def test_the_reference_page_lists_every_product(dictionary):
    page = reference_page(dictionary)
    for code in ProductRegistry.default().codes():
        assert f"\n## {code}\n" in page
    assert "| `MCEV_BEL_PP_BE` | `bel` | `eligible_reserve_lives` | -1 | `MCEV_BEL_BE` |" in page


def test_cli_writes_the_dictionary(tmp_path, capsys):
    target = tmp_path / "dictionary.csv"
    assert main(["outputs", "dictionary", "TERM", "--csv", str(target)]) == 0
    written = pl.read_csv(target)
    assert set(written["Product"]) == {"TERM"}
    assert main(["outputs", "dictionary", "TERM"]) == 0
    line = "TERM Reserves (best estimate), CASHFLOWS_BE_RESERVES_BE: closing stock, $,"
    assert line in capsys.readouterr().out
