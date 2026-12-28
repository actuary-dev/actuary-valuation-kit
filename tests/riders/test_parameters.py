"""Product parameters that the cession and the waiver of a product cannot use are refused."""

import json
from pathlib import Path

import polars as pl
import pytest

from avk.api import check
from avk.demo.generate import generate
from avk.runtime.errors import InputError

RETENTION = "Reinsurance Retention Limit abs"
SHARE = "Reinsurance Retention Limit proportion"
WAIVER = "Int rate to calculate PV of WOP"


def findings(folder: Path, product: str, name: str, value: float) -> list:
    file = generate(folder, product, 12, 209)
    path = Path(json.loads(file.read_text())["Inputs"]["Replace"]["product_parameters"]["Path"])
    row = (pl.col("product") == product) & (pl.col("parameter") == name)
    table = pl.read_csv(path)
    assert table.filter(row).height == 1
    table.with_columns(pl.when(row).then(value).otherwise("value").alias("value")).write_csv(path)
    try:
        check(file)
    except InputError as error:
        return [item for item in error.findings if item.severity == "error"]
    return []


@pytest.mark.parametrize("product", ["TERM", "CRITICAL_ILLNESS_RIDER", "CREDIT_LIFE"])
@pytest.mark.parametrize("value, accepted", [(-0.5, False), (0.0, True), (1.0, True), (2.0, False)])
def test_the_ceded_share_lies_between_nothing_and_everything(product, value, accepted, tmp_path):
    found = findings(tmp_path, product, SHARE, value)
    assert (found == []) is accepted
    if not accepted:
        (issue,) = found
        assert issue.code == "basis.invalid_parameter" and issue.column == SHARE
        assert f"{SHARE} is {value:g}, but must be a share between 0 and 1" in issue.message


@pytest.mark.parametrize("product", ["TERM", "ACCIDENTAL_DEATH_RIDER", "CREDIT_LIFE"])
def test_the_retention_is_never_below_zero(product, tmp_path):
    """A cover of 100,000 less a retention of -40,000, at 75%, would cede 105,000."""
    (issue,) = findings(tmp_path, product, RETENTION, -40_000.0)
    assert issue.code == "basis.invalid_parameter" and issue.column == RETENTION
    assert f"{RETENTION} is -40000, but must be an amount of 0 or more" in issue.message


@pytest.mark.parametrize("value, accepted", [(-1.1, False), (-1.0, False), (-0.99, True)])
def test_the_waiver_rate_leaves_a_discount_factor(value, accepted, tmp_path):
    found = findings(tmp_path, "CRITICAL_ILLNESS_RIDER", WAIVER, value)
    assert (found == []) is accepted
    assert accepted or "an annual rate above -1" in found[0].message
