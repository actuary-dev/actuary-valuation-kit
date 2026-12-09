"""Run-file version dispatch: version 1 reads as before, version 2 uses canonical keys."""

import json
import warnings

import pytest
import yaml

from avk.api import ConfigError, RunConfig, load_run_config, run
from avk.demo.generate import generate
from avk.runs.run_file import RENAMED, v1_key, v2_key

V2 = {old: new for old, (new, _) in RENAMED.items()}


@pytest.fixture
def book(tmp_path):
    """A generated TERM valuation run file and its parsed version 1 settings."""
    path = generate(tmp_path, "TERM", 8, 209)
    return path, json.loads(path.read_text(encoding="utf-8"))


def as_v2(data):
    return {"Version": 2, **{V2.get(key, key): value for key, value in data.items()}}


def load(tmp_path, data, name="run.json"):
    path = tmp_path / name
    if name.endswith(".json"):
        path.write_text(json.dumps(data), encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return load_run_config(path)


def test_key_map_is_one_to_one():
    assert len(set(V2.values())) == len(V2)
    for old, new in V2.items():
        assert v2_key(old) == new and v1_key(new) == old
    assert v2_key("Inputs") == "Inputs" == v1_key("Inputs")


def test_a_file_without_version_is_version_one(tmp_path, book):
    path, data = book
    original = load_run_config(path)
    assert load(tmp_path, {"Version": 1, **data}).model_dump() == original.model_dump()


def test_version_two_normalizes_to_the_same_configuration(tmp_path, book):
    path, data = book
    assert load(tmp_path, as_v2(data)).model_dump() == load_run_config(path).model_dump()


def test_version_one_keeps_accepting_field_name_spellings(tmp_path, book):
    path, data = book
    mixed = {("projection_term" if k == "Projection_Term" else k): v for k, v in data.items()}
    assert load(tmp_path, mixed).model_dump() == load_run_config(path).model_dump()


@pytest.mark.parametrize("same", [True, False])
def test_two_spellings_of_one_setting_are_rejected(tmp_path, book, same):
    _, data = book
    value = data["Output_path"] if same else "elsewhere"
    with pytest.raises(ConfigError, match="Output_path and output_path both set one setting"):
        load(tmp_path, {**data, "output_path": value})


@pytest.mark.parametrize(
    ("version", "extra", "message"),
    [
        (
            2,
            {"Output_path": "elsewhere"},
            "Output_path is a version 1 key and Output_Path gives a different",
        ),
        (
            2,
            {"Products_to_run": ["TERM"]},
            "Products_to_run is a version 1 key and Products_To_Run gives the same",
        ),
        (
            1,
            {"Output_Path": "elsewhere"},
            "Output_Path is a Version: 2 key and Output_path gives a different",
        ),
    ],
)
def test_old_and_new_keys_together_are_rejected(tmp_path, book, version, extra, message):
    _, data = book
    with pytest.raises(ConfigError, match=message):
        load(tmp_path, {**(as_v2(data) if version == 2 else data), **extra})


def test_a_key_of_the_other_version_alone_names_the_spelling(tmp_path, book):
    _, data = book
    v2 = as_v2(data)
    v2["Output_path"] = v2.pop("Output_Path")
    with pytest.raises(ConfigError, match="version 2 file spells it Output_Path"):
        load(tmp_path, v2)
    v1 = dict(data)
    v1["Fiscal_Start_Month"] = v1.pop("fiscal_start_month")
    with pytest.raises(ConfigError, match="declare Version: 2 or spell it fiscal_start_month"):
        load(tmp_path, v1)


@pytest.mark.parametrize("version", [0, 3, "2", 2.0, True, None, [2]])
def test_unsupported_versions_are_rejected(tmp_path, book, version):
    _, data = book
    with pytest.raises(ConfigError, match=r"Unsupported run-file Version"):
        load(tmp_path, {**as_v2(data), "Version": version})


def test_a_lower_case_version_key_is_rejected(tmp_path, book):
    _, data = book
    with pytest.raises(ConfigError, match="spelled Version"):
        load(tmp_path, {"version": 2, **data})


@pytest.mark.parametrize("version", [1, 2])
def test_a_missing_required_field_is_named_in_the_file_spelling(tmp_path, book, version):
    _, data = book
    data = as_v2(data) if version == 2 else data
    key = "Output_Path" if version == 2 else "Output_path"
    del data[key]
    with pytest.raises(ConfigError, match=rf"{key}\s*\n?\s*:? ?Field required"):
        load(tmp_path, data)


@pytest.mark.parametrize("nested", [False, True])
def test_version_two_accepts_only_canonical_spellings(tmp_path, book, nested):
    _, data = book
    v2 = as_v2(data)
    if nested:
        v2["Inputs"] = {"replace": v2["Inputs"]["Replace"]}
        match = "Inputs.replace: a version 2 file spells this key Replace"
    else:
        v2["valuation_date"] = v2.pop("Valuation_Date")
        match = "valuation_date: a version 2 file spells this key Valuation_Date"
    with pytest.raises(ConfigError, match=match):
        load(tmp_path, v2)


@pytest.mark.parametrize("version", [1, 2])
def test_quoted_and_native_yaml_dates_read_alike(tmp_path, book, version):
    path, data = book
    data = as_v2(data) if version == 2 else data
    expected = load_run_config(path).model_dump()
    text = yaml.safe_dump({**data, "Valuation_Date": "DATE"}, sort_keys=False)
    for spelling in ("2025-12-31", "'2025-12-31'", '"31-12-2025"'):
        file = tmp_path / "dated.yaml"
        file.write_text(text.replace("DATE", spelling), encoding="utf-8")
        assert load_run_config(file).model_dump() == expected, spelling


def test_stream_parquet_path_is_retired(tmp_path, book):
    path, data = book
    with pytest.warns(FutureWarning, match="no run reads Stream_Parquet_Path"):
        config = load(tmp_path, {**data, "Stream_Parquet_Path": "stream.parquet"})
    assert config.model_dump() == load_run_config(path).model_dump()
    assert "stream_parquet_path" not in config.model_dump()
    with pytest.raises(ConfigError, match="Stream_Parquet_Path is retired"):
        load(tmp_path, {**as_v2(data), "Stream_Parquet_Path": "stream.parquet"})


def test_a_version_one_file_without_retired_keys_raises_no_warning(tmp_path, book):
    path, _ = book
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        load_run_config(path)


@pytest.mark.parametrize("suffix", ["json", "yaml"])
def test_a_repeated_key_is_rejected(tmp_path, book, suffix):
    path, data = book
    if suffix == "json":
        text = path.read_text(encoding="utf-8").replace(
            '"Batch_Size": 8192', '"Batch_Size": 8192, "Batch_Size": 4096'
        )
    else:
        text = yaml.safe_dump(data, sort_keys=False) + "Batch_Size: 4096\n"
    file = tmp_path / f"repeated.{suffix}"
    file.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="'Batch_Size' appears twice"):
        load_run_config(file)


def test_yaml_merge_keys_are_not_repeats(tmp_path, book):
    path, data = book
    text = yaml.safe_dump(data, sort_keys=False).replace(
        "Run_Type: Valuation", "Run_Type: Valuation\nShared: &shared {Batch_Size: 8192}"
    )
    file = tmp_path / "merged.yaml"
    file.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="Shared"):  # unknown key, not a repeat
        load_run_config(file)


@pytest.mark.parametrize("version", [1, 2])
def test_legacy_keys_stay_rejected(tmp_path, book, version):
    _, data = book
    data = as_v2(data) if version == 2 else data
    with pytest.raises(ConfigError, match="Unknown run-file key Sensitivities_Flag"):
        load(tmp_path, {**data, "Sensitivities_Flag": 1})


def test_run_config_validates_a_version_two_mapping(book):
    path, data = book
    assert RunConfig.model_validate(as_v2(data)).model_dump() == (
        load_run_config(path).model_dump()
    )


def test_invalid_version_two_settings_leave_audit_at_output_path(tmp_path, book):
    _, data = book
    v2 = {**as_v2(data), "Batch_Size": 0, "Output_Path": str(tmp_path / "v2-output")}
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(v2), encoding="utf-8")
    with pytest.raises(ConfigError, match="Batch_Size"):
        run(path)
    record = json.loads((tmp_path / "v2-output" / "run_record.json").read_text())
    assert record["status"] == "failed" and record["settings"] == {}
