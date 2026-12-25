"""The role Studio reads from the name of an output file."""

import pytest

from avk.ui.studio.results import _sheet_name, classify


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


def test_a_long_sheet_name_keeps_what_the_sheet_holds():
    taken = {"results"}
    case = "Deaths 10 percent higher for ever"
    names = [_sheet_name(case, taken, what) for what in ("by month", "by policy", "by policy")]
    assert [name.split(" by ")[1] for name in names] == ["month", "policy", "policy"]
    assert len({name.casefold() for name in names}) == 3
    assert max(map(len, names)) <= 31
