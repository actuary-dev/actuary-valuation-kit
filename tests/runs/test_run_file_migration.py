"""`avk config migrate`: a separate, verified file that keeps every setting."""

import json
import os
from pathlib import Path

import pytest
import yaml

from avk.api import ConfigError, migrate_run_file, run_file_settings
from avk.cli import main
from avk.demo.generate import generate
from avk.runs.run_file import file_version

COMMENT = "# Reviewed basis for the year-end valuation\n"


def relative(value, folder):
    """`value` with every absolute path under `folder` written relative to it."""
    if isinstance(value, dict):
        return {key: relative(item, folder) for key, item in value.items()}
    if isinstance(value, list):
        return [relative(item, folder) for item in value]
    if isinstance(value, str) and value.startswith(str(folder)):
        return Path(os.path.relpath(value, folder)).as_posix()
    return value


def write(path, data):
    if path.suffix == ".json":
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    else:
        path.write_text(COMMENT + yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def variants(product, folder):
    """Run files beyond the generated ones, for each product's own sections."""
    base = json.loads((folder / "valuation.json").read_text(encoding="utf-8"))
    if product == "TERM":
        cases = json.loads((folder / "cases.json").read_text(encoding="utf-8"))
        (folder / "cases.csv").write_text(
            "Name,mortality.Multiplicative,lapse.Additive\n"
            "heavier deaths,1.1,\nmore lapses,,0.01\n",
            encoding="utf-8",
        )
        ifrs = json.loads((folder / "measurement.json").read_text(encoding="utf-8"))["IFRS17"]
        ifrs = {k: v for k, v in ifrs.items() if k != "RA_Ratio"}
        return {
            "sensitivities": {**cases, "Run_Type": "Sensitivities"},
            "cases-csv": {**base, "Cases": {"CSV": "cases.csv"}},
            "summary": {
                **base,
                "Scenario_Summary": {"Percentiles": [0.5], "CTE_Levels": [0.9], "Tail": "upper"},
            },
            "multi-asset": {
                **base,
                "Inputs": {
                    **base["Inputs"],
                    "Scenarios": {
                        "Source": "generator",
                        "Generator": "MultiAssetLognormalESG",
                        "Settings": {
                            "Scenarios": 4,
                            "Seed": 7,
                            "Measure": "real_world",
                            "Assets": "basis/assets.csv",
                            "Correlations": "basis/asset_correlations.csv",
                        },
                    },
                },
            },
            "cost-of-capital": {
                **base,
                "Run_Type": "IFRS17",
                "IFRS17": {
                    **ifrs,
                    "RA_Method": "cost_of_capital",
                    "Stress_Set": "stress-source.yaml",
                },
            },
        }
    if product == "UNIT_LINKED":
        basis = {"Enabled": True, "Slope": 2, "Floor": 0.5, "Cap": 1.5}
        lapse = {"reserving": {**basis, "Enabled": False}, "be": basis, "mc": basis}
        return {"dynamic-lapse": {**base, "Dynamic_Lapse": lapse}}
    return {}


@pytest.fixture(scope="module")
def books(tmp_path_factory):
    """Generated books whose run files name their inputs relative to the book folder."""
    result = {}
    for product, count in (
        ("TERM", 8),
        ("CREDIT_LIFE", 8),
        ("UNIT_LINKED", 6),
        ("PARTICIPATING", 6),
    ):
        folder = tmp_path_factory.mktemp(product) / "book"
        folder.mkdir()
        generate(folder, product, count, 209)
        for path in folder.glob("*.json"):
            write(path, relative(json.loads(path.read_text(encoding="utf-8")), folder))
        for name, data in variants(product, folder).items():
            write(folder / f"{name}.json", relative(data, folder))
        for path in list(folder.glob("*.json")):
            write(path.with_suffix(".yaml"), json.loads(path.read_text(encoding="utf-8")))
        result[product] = folder
    return result


RUN_FILES = [
    *(("TERM", mode) for mode in ("valuation", "cases", "capital", "measurement", "rollforward")),
    *(
        ("TERM", name)
        for name in ("sensitivities", "cases-csv", "summary", "multi-asset", "cost-of-capital")
    ),
    *(("CREDIT_LIFE", mode) for mode in ("valuation", "capital", "measurement", "rollforward")),
    *(
        ("UNIT_LINKED", mode)
        for mode in ("valuation", "capital", "measurement", "rollforward", "dynamic-lapse")
    ),
    *(
        ("PARTICIPATING", mode)
        for mode in (
            "valuation",
            "capital",
            "measurement",
            "participating_static_paths",
            "participating_dynamic",
        )
    ),
]
# The participating stress set file names its correlation CSV relative to the run file's
# folder, so a run file in another folder would read another file.
STAYS_IN_FOLDER = {("PARTICIPATING", "capital")}


@pytest.mark.parametrize("suffix", [".json", ".yaml"])
@pytest.mark.parametrize(("product", "name"), RUN_FILES)
def test_every_run_type_migrates_to_the_same_settings(books, tmp_path, product, name, suffix):
    source = books[product] / f"{name}{suffix}"
    settings = run_file_settings(source)
    folders = [books[product]]
    if (product, name) in STAYS_IN_FOLDER:
        with pytest.raises(ConfigError, match="would read different files"):
            migrate_run_file(source, tmp_path / f"v2{suffix}")
        assert not (tmp_path / f"v2{suffix}").exists()
    else:
        folders.append(tmp_path / "elsewhere")
    for folder in folders:
        target = folder / f"{name}-{folder.name}-v2{suffix}"
        result = migrate_run_file(source, target)
        assert result.written and target.exists()
        assert file_version(yaml.safe_load(target.read_text(encoding="utf-8"))) == 2
        assert run_file_settings(target) == settings
        assert (result.rebased != ()) == (folder != books[product])
        if suffix == ".yaml":
            assert result.layout_kept and target.read_text(encoding="utf-8").startswith(COMMENT)
        # Reversible: back to version 1, the same settings and, in place, the same keys.
        back = target.with_name(f"{name}-{folder.name}-v1{suffix}")
        migrate_run_file(target, back, to_version=1)
        assert run_file_settings(back) == settings
        if folder == books[product]:
            assert yaml.safe_load(back.read_text(encoding="utf-8")) == yaml.safe_load(
                source.read_text(encoding="utf-8")
            )


def test_the_key_map_and_rebased_paths_are_reported(books, tmp_path):
    source = books["TERM"] / "valuation.json"
    result = migrate_run_file(source, tmp_path / "v2.json", dry_run=True)
    assert not result.written and not (tmp_path / "v2.json").exists()
    assert ("fiscal_start_month", "Fiscal_Start_Month") in result.renamed
    assert ("Output_seriatim_cf_flag", "Output_Seriatim_Cashflows") in result.renamed
    assert result.removed == ()
    rebased = dict((name, new) for name, _, new in result.rebased)
    policies = rebased["Inputs.Replace.policies_term.Path"]
    assert (tmp_path / policies).resolve() == (books["TERM"] / "policies.csv").resolve()
    lines = result.lines()
    assert lines[-1] == "Dry run: nothing written"
    assert "  rename Products_to_run -> Products_To_Run" in lines
    assert "  settings verified identical" in lines


def test_output_path_and_root_folder_are_not_rebased(books, tmp_path):
    data = json.loads((books["TERM"] / "valuation.json").read_text(encoding="utf-8"))
    source = books["TERM"] / "rooted.json"
    write(source, {**data, "Output_path": "out/valuation", "root_folder": "."})
    migrate_run_file(source, tmp_path / "rooted.json")
    written = json.loads((tmp_path / "rooted.json").read_text(encoding="utf-8"))
    assert written["Output_Path"] == "out/valuation" and written["Root_Folder"] == "."


def test_a_relative_destination_is_relative_to_the_working_directory(books, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = Path(os.path.relpath(books["TERM"] / "cases.json", tmp_path))
    result = migrate_run_file(source, "sub/cases.json")
    assert result.destination == (tmp_path / "sub/cases.json").resolve()
    assert run_file_settings("sub/cases.json") == run_file_settings(books["TERM"] / "cases.json")


def test_an_existing_destination_needs_force(books, tmp_path):
    source = books["TERM"] / "valuation.json"
    target = tmp_path / "v2.json"
    target.write_text("keep me", encoding="utf-8")
    with pytest.raises(ConfigError, match="already exists; pass --force"):
        migrate_run_file(source, target)
    assert target.read_text(encoding="utf-8") == "keep me"
    migrate_run_file(source, target, force=True)
    assert run_file_settings(target) == run_file_settings(source)
    assert [p.name for p in tmp_path.iterdir()] == ["v2.json"]  # no temporary file left


@pytest.mark.parametrize("force", [False, True])
def test_the_source_is_never_replaced(books, force):
    source = books["TERM"] / "valuation.json"
    before = source.read_bytes()
    with pytest.raises(ConfigError, match="never replaces its source"):
        migrate_run_file(source, source, force=force)
    assert source.read_bytes() == before


@pytest.mark.parametrize(
    ("destination", "message"),
    [("v2.yaml", "keep the source format"), ("folder", "is a folder")],
)
def test_bad_destinations_are_refused(books, tmp_path, destination, message):
    (tmp_path / "folder").mkdir()
    target = tmp_path / destination
    if destination == "folder":
        target = target.with_suffix(".json")
        target.mkdir()
    with pytest.raises(ConfigError, match=message):
        migrate_run_file(books["TERM"] / "valuation.json", target)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.pop("Output_path"), "Output_path"),
        (lambda d: d.update(output_path="x"), "both set one setting"),
        (lambda d: d.update(Version=3), "Unsupported run-file Version"),
        (lambda d: d.update(Output_Path="x"), "Output_Path is a Version: 2 key"),
    ],
)
def test_an_invalid_source_writes_nothing(books, tmp_path, change, message):
    data = json.loads((books["TERM"] / "valuation.json").read_text(encoding="utf-8"))
    change(data)
    source = tmp_path / "invalid.json"
    write(source, data)
    with pytest.raises(ConfigError, match=message):
        migrate_run_file(source, tmp_path / "v2.json")
    assert not (tmp_path / "v2.json").exists()


def test_the_retired_stream_key_is_removed(books, tmp_path):
    data = json.loads((books["TERM"] / "valuation.json").read_text(encoding="utf-8"))
    source = books["TERM"] / "streamed.yaml"
    write(source, {**data, "Stream_Parquet_Path": "stream.parquet"})
    result = migrate_run_file(source, books["TERM"] / "streamed-v2.yaml")
    assert result.removed == ("Stream_Parquet_Path",) and result.layout_kept
    assert "Stream_Parquet_Path" not in (books["TERM"] / "streamed-v2.yaml").read_text()
    with pytest.warns(FutureWarning):
        assert run_file_settings(source) == run_file_settings(books["TERM"] / "streamed-v2.yaml")


def test_paths_inside_named_files_keep_a_relocation_out(books, tmp_path):
    folder = books["TERM"]
    (folder / "override-cases.csv").write_text(
        "Name,Overrides.Tables.mortality\nlighter,basis/mortality.csv\n", encoding="utf-8"
    )
    data = json.loads((folder / "valuation.json").read_text(encoding="utf-8"))
    source = folder / "override-cases.json"
    write(source, {**data, "Cases": {"CSV": "override-cases.csv"}})
    with pytest.raises(ConfigError, match=r"Overrides.Tables.mortality = basis/mortality.csv"):
        migrate_run_file(source, tmp_path / "v2.json")
    migrate_run_file(source, folder / "override-cases-v2.json")  # the same folder is safe


def test_settings_of_an_unknown_generator_keep_a_relocation_out(books, tmp_path):
    data = json.loads((books["TERM"] / "valuation.json").read_text(encoding="utf-8"))
    data["Inputs"]["Scenarios"] = {
        "Source": "generator",
        "Generator": "CompanyESG",
        "Settings": {"Calibration": "basis/calibration.csv"},
    }
    source = books["TERM"] / "company-esg.json"
    write(source, data)
    with pytest.raises(ConfigError, match="cannot tell is a file name"):
        migrate_run_file(source, tmp_path / "v2.json")


def test_yaml_keeps_comments_dates_and_quoting(tmp_path, books):
    data = json.loads((books["TERM"] / "valuation.json").read_text(encoding="utf-8"))
    text = yaml.safe_dump(data, sort_keys=False)
    native = COMMENT + text.replace("Valuation_Date: '2025-12-31'", "Valuation_Date: 2025-12-31")
    for label, body in (("native", native), ("quoted", COMMENT + text)):
        source = books["TERM"] / f"{label}.yaml"
        source.write_text(body, encoding="utf-8")
        target = books["TERM"] / f"{label}-v2.yaml"
        result = migrate_run_file(source, target)
        written = target.read_text(encoding="utf-8")
        assert result.layout_kept and written.startswith(COMMENT + "Version: 2\n")
        expected = "2025-12-31" if label == "native" else "'2025-12-31'"
        assert f"Valuation_Date: {expected}\n" in written
        assert run_file_settings(target) == run_file_settings(source)


def test_yaml_with_nested_spellings_is_rewritten(tmp_path, books):
    data = json.loads((books["TERM"] / "valuation.json").read_text(encoding="utf-8"))
    data["inputs"] = {"replace": data.pop("Inputs")["Replace"]}
    source = books["TERM"] / "snake.yaml"
    write(source, data)
    result = migrate_run_file(source, tmp_path / "snake-v2.yaml")
    assert result.layout_kept is False
    assert ("Inputs.replace", "Inputs.Replace") in result.renamed
    assert run_file_settings(tmp_path / "snake-v2.yaml") == run_file_settings(source)


def test_line_endings_are_kept(books, tmp_path):
    source = tmp_path / "crlf.json"
    source.write_bytes((books["TERM"] / "valuation.json").read_bytes().replace(b"\n", b"\r\n"))
    migrate_run_file(source, tmp_path / "crlf-v2.json")
    assert b"\r\n" in (tmp_path / "crlf-v2.json").read_bytes()


def test_cli_migrate(books, tmp_path, capsys):
    source = str(books["TERM"] / "capital.json")
    target = str(tmp_path / "capital-v2.json")
    assert main(["config", "migrate", source, "--out", target, "--dry-run"]) == 0
    assert "Dry run: nothing written" in capsys.readouterr().out
    assert not Path(target).exists()
    assert main(["config", "migrate", source, "--out", target]) == 0
    assert f"Wrote {Path(target).resolve()}" in capsys.readouterr().out
    assert main(["config", "migrate", source, "--out", target]) == 1
    assert "already exists" in capsys.readouterr().err
    assert (
        main(["config", "migrate", target, "--out", target + ".v1.json", "--to-version", "1"]) == 0
    )
    assert run_file_settings(target + ".v1.json") == run_file_settings(source)
