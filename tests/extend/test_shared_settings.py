"""Products made from Term read Term's settings; a case can still change one product alone."""

import json
import shutil
from pathlib import Path

import polars as pl
import pytest

from avk import api

EXAMPLES = Path(__file__).parents[2] / "docs" / "tutorials" / "extending" / "extensions"
SHARE = "Reinsurance Retention Limit proportion"
CEDED = "CASHFLOWS_REINS_SUM_ASSURED_RESERVING"


@pytest.mark.parametrize(
    "changed, other", [("DECREASING_TERM", "TERM"), ("TERM", "DECREASING_TERM")]
)
def test_a_case_changes_the_settings_of_the_product_it_names(tmp_path, trial, changed, other):
    """Cover of 100,000 above a retention of 60,000, at 75%, cedes 30,000 in the first month,
    less a little that the reserve funds."""
    folder = tmp_path / "extensions" / "decreasing-term"
    shutil.copytree(EXAMPLES / "decreasing-term", folder, ignore=shutil.ignore_patterns(".build"))
    trial(folder)
    book = tmp_path / "book"
    api.generate_demo(book, product="TERM", count=4)
    policies = pl.read_csv(book / "policies.csv")
    given = {"Sum Assured": 100_000.0, "Policy Start Date": "2026-01-01"}
    codes = pl.Series("Product_Code", ["TERM", "DECREASING_TERM"] * 2)
    policies.with_columns(codes, *(pl.lit(v).alias(k) for k, v in given.items())).write_csv(
        book / "policies.csv"
    )
    settings = json.loads((book / "valuation.json").read_text(encoding="utf-8"))
    table = Path(settings["Inputs"]["Replace"]["product_parameters"]["Path"])
    limits = {"Reinsurance Retention Limit abs": 60_000.0, SHARE: 0.75}
    own = pl.col("parameter").replace_strict(limits, default=None, return_dtype=pl.Float64)
    pl.read_csv(table).with_columns(own.fill_null(pl.col("value")).alias("value")).write_csv(table)
    settings.update(
        Products_to_run=["TERM", "DECREASING_TERM"],
        Output_path=str(tmp_path / "output"),
        Output_seriatim_cf_flag=1,
        Cases=[{"Name": "kept", "Overrides": {"Parameters": {changed: {SHARE: 0.0}}}}],
    )
    (book / "both.json").write_text(json.dumps(settings), encoding="utf-8")
    api.run(book / "both.json")

    def ceded(code, case):
        (file,) = (tmp_path / "output").rglob(f"{code}_{case}_output.csv")
        found = pl.read_csv(file)
        return found.filter(pl.col("Projection_Step") == 1)[CEDED].to_list()

    for code in (changed, other):
        assert ceded(code, "Base") == pytest.approx([30_000.0] * 2, rel=0.01)
    assert ceded(changed, "kept") == [0.0] * 2
    assert ceded(other, "kept") == ceded(other, "Base")
