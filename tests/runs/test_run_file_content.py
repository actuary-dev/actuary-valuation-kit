"""An editor reads and writes run files of either version through the same key names."""

import json
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]

from avk.api import ConfigError, identifier_column, read_run_file_content, spell_run_file

V1 = {"Products_to_run": ["TERM"], "Output_path": "out", "Valuation_Date": "31-12-2025"}
V2 = {
    "Version": 2,
    "Products_To_Run": ["TERM"],
    "Output_Path": "out",
    "Valuation_Date": "31-12-2025",
}


def test_both_versions_read_as_the_same_settings_and_are_written_back_as_they_were(
    tmp_path: Path,
) -> None:
    one, two = tmp_path / "one.json", tmp_path / "two.yaml"
    one.write_text(json.dumps(V1), encoding="utf-8")
    two.write_text(yaml.safe_dump(V2, sort_keys=False), encoding="utf-8")
    a, b = read_run_file_content(one), read_run_file_content(two)
    assert (a.version, b.version) == (1, 2)
    assert a.settings == b.settings == V1
    assert spell_run_file(a.settings, 1) == V1
    assert spell_run_file(b.settings, 2) == V2


@pytest.mark.parametrize(
    "data", [{"Version": 2, "Products_to_run": ["TERM"]}, {"Version": 3}, ["not", "a", "mapping"]]
)
def test_a_mixed_or_unknown_version_is_refused(tmp_path: Path, data: object) -> None:
    path = tmp_path / "run.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ConfigError):
        read_run_file_content(path)
    with pytest.raises(ConfigError):
        spell_run_file({}, 3)


def test_the_identifier_column_is_found_as_the_table_spells_it() -> None:
    assert identifier_column(["Sum Assured", "Policy ID"]) == "Policy ID"
    assert identifier_column([" Policy Number", "Policy ID"]) == " Policy Number"
    assert identifier_column(["policy_number"]) == "policy_number"
    assert identifier_column(["Sum Assured"]) is None
