"""The role Studio reads from the name of an output file."""

import pytest

from avk.ui.studio.results import classify


@pytest.mark.parametrize(
    ("name", "kind", "case"),
    [
        ("TERM_Base_output.csv", "policy_month", "Base"),
        ("TERM_more lapses_output.parquet", "policy_month", "more lapses"),
        ("TERM_Base_aggregate_output.csv", "aggregate", "Base"),
        ("TERM_Base_seriatim_output.csv", "seriatim", "Base"),
        ("TERM_IFRS17_group_output.csv", "ifrs17_group", None),
        ("TERM_Base_scenario_summary.csv", "table", None),
    ],
)
def test_the_kind_follows_the_file_name(name, kind, case):
    found = classify(name, ["TERM"])
    assert (found["kind"], found["case"], found["product"]) == (kind, case, "TERM")
