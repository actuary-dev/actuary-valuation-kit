"""Benefit illustrations of premium funding, settlement and pension variants are refused.

The illustration projects one survivor's fund and lump sums. It has no premium funding
after death, no maturity settlement in instalments and no pension vesting split or
post-lock-in surrender rule. Its input does not even carry those switches, so it used to
illustrate such a policy as a plain one. The reduction-in-yield reports remain valid for
these variants: their RIY basis excludes risk charges (which carry the premium funding
cost) and ends at maturity, before settlement instalments or vesting begin.
"""

import subprocess
import sys

import polars as pl
import pytest

from avk import api
from avk.demo.generate import generate
from avk.runs.ul_compliance import _load, case_from_row
from avk.runtime.errors import InputError

MESSAGE = (
    "UNIT_LINKED benefit illustration does not support top-ups, fund strategies, "
    "highest-NAV guarantees, premium funding, maturity settlement or pension vesting."
)
# The first premium-paying policy of each variant in the seeded feature demo.
VARIANTS = {
    "ULIP_CHILD_PFB": ("pfb_on", "UL0000001"),
    "ULIP_SETTLEMENT": ("settlement_on", "UL0000002"),
    "ULIP_PENSION": ("pension_on", "UL0000003"),
}


@pytest.fixture(scope="module")
def features(tmp_path_factory):
    folder = tmp_path_factory.mktemp("ul-features")
    return generate(folder, "UNIT_LINKED", 24, 209, features=True)


@pytest.fixture(scope="module")
def report(features):
    return _load(features, None)


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_illustration_input_cannot_see_the_variant(report, variant):
    """Why the variant is refused: the projected case is the same with its switch off."""
    flag, policy = VARIANTS[variant]
    row = report.points.frame.filter(pl.col("Policy_Number") == policy).row(0, named=True)
    assert row["Product Variant"] == variant and row["Policy_Status"] == 0
    assert row[f"V_{flag}"] == 1
    assert case_from_row(row, report.tables) == case_from_row(
        {**row, f"V_{flag}": 0.0}, report.tables
    )


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_illustration_refuses_the_variant(features, variant):
    with pytest.raises(InputError) as caught:
        api.ul_illustration(features, VARIANTS[variant][1])
    assert str(caught.value) == MESSAGE


def test_command_line_illustration_refuses_the_variant(features):
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from avk.cli import main; raise SystemExit(main())",
            "ul",
            "illustration",
            str(features),
            "--policy",
            VARIANTS["ULIP_PENSION"][1],
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert MESSAGE in result.stderr


def test_riy_reports_still_cover_the_variants(features):
    policies = [policy for _, policy in VARIANTS.values()]
    additions = api.ul_residual_additions(features)
    assert set(policies) <= set(additions.table["Policy_Number"])
    compliance = api.ul_compliance(features)
    assert set(VARIANTS) <= set(compliance.summary["Variant"])
