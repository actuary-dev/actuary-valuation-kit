import hashlib
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

from avk.esg import supplied
from avk.inputs import formats, sources
from avk.inputs.registry import InputSpec, Location
from avk.runs import capital_settings, cases, stresses


def first_delivery(monkeypatch, path, original):
    # Only the first open sees the original delivery, even on Windows.
    open_file = Path.open
    opened = []

    def delivery(self, *args, **kwargs):
        if self == path:
            opened.append(self)
            if len(opened) == 1:
                handle = open_file(original, *args, **kwargs)
                read = handle.read

                def bounded(size=-1):
                    assert size >= 0
                    return read(size)

                handle.read = bounded
                return handle
        return open_file(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", delivery)
    return opened


def test_batches_use_the_open_delivery(tmp_path, monkeypatch):
    path = tmp_path / "policies.parquet"
    original = tmp_path / "first.parquet"
    pl.DataFrame({"id": [1, 2, 3]}).write_parquet(original)
    pl.DataFrame({"id": [4]}).write_parquet(path)
    expected = hashlib.sha256(original.read_bytes()).hexdigest()
    inputs = sources.ResolvedInputs(
        {"book": Location.model_validate({"Path": str(path), "Source": "parquet"})}
    )
    opened = first_delivery(monkeypatch, path, original)
    batches = list(inputs.policy_batches("book", 2))
    assert inputs.fingerprints["book"] == expected
    assert [batch["id"].to_list() for batch in batches] == [[1, 2], [3]]
    assert opened == [path]


def replace_after_hash(monkeypatch, path, *modules):
    expected = hashlib.sha256(path.read_bytes()).hexdigest()
    recorded = []

    def replace(file, digest=None):
        assert file == path
        recorded.append(digest)
        path.write_bytes(b"replacement\n")

    for module in modules:
        monkeypatch.setattr(module, "fingerprint", replace)
    return recorded, expected


def test_table_list_uses_fingerprinted_bytes(tmp_path, monkeypatch):
    path = tmp_path / "tables.csv"
    path.write_bytes(b"TableName,FolderName,FileName\nbook,,first.csv\n")
    recorded, expected = replace_after_hash(monkeypatch, path, sources)
    spec = InputSpec.model_validate({"Tables": path.name})
    inputs = sources.Sources.resolve(spec, base=tmp_path)
    assert inputs.location("book").path == str(tmp_path / "first.csv")
    assert recorded == [expected]


def test_cases_use_fingerprinted_bytes(tmp_path, monkeypatch):
    path = tmp_path / "cases.csv"
    path.write_bytes(b"Name,Mass_Lapse\nShock,0.25\n")
    recorded, expected = replace_after_hash(monkeypatch, path, cases)
    cfg = SimpleNamespace(_path=None, cases={"CSV": path.name}, products_to_run=["TERM"])
    assert cases.load_cases(cfg, tmp_path)[0].mass_lapse == 0.25
    assert recorded == [expected]


def test_stresses_use_fingerprinted_bytes(tmp_path, monkeypatch):
    path = tmp_path / "stress.yaml"
    path.write_bytes(b"Cases: []\n")
    recorded, expected = replace_after_hash(monkeypatch, path, stresses)
    cfg = SimpleNamespace(_path=None, stress_set=path.name)
    assert stresses._read(cfg, tmp_path) == {"Cases": []}
    assert recorded == [expected]


def test_scenario_tiles_use_the_open_delivery(tmp_path, monkeypatch):
    path = tmp_path / "scenarios.parquet"
    original = tmp_path / "first.parquet"
    rows = pl.DataFrame({"Scenario": [1, 2], "Seed": [1, 2], "Month": [0, 0], "roi": [0.1, 0.2]})
    rows.write_parquet(original)
    rows.with_columns(roi=0.3).write_parquet(path)
    expected = hashlib.sha256(original.read_bytes()).hexdigest()
    opened = first_delivery(monkeypatch, path, original)
    monkeypatch.setattr(supplied, "INGEST_BYTES", 1)
    roi = SimpleNamespace(name="roi", lower_bound=-1)
    result = supplied.SuppliedScenarios(path, [roi], {"Measure": "real_world"}).generate({}, 1)
    assert result.provenance["sha256"] == expected
    assert result.variables["roi"].tolist() == [[0.1], [0.2]]
    assert opened == [path]


@pytest.mark.parametrize("formatted", [False, True])
def test_correlation_uses_fingerprinted_bytes(tmp_path, monkeypatch, formatted):
    path = tmp_path / "correlation.csv"
    raw = {"Settings": {"Cost_of_Capital_Rate": 0.06, "Discount_Curve": "curve"}}
    labels = ("risk1",)
    if formatted:
        path.write_bytes(b"risk,other,value\nrisk1,risk1,1\n")
        raw["Correlation"] = {"CSV": path.name, "Format": "avk_correlations_v1"}
    else:
        path.write_bytes(b"risk,risk1\nrisk1,1\n")
        raw["Correlation"] = path.name
    recorded, expected = replace_after_hash(monkeypatch, path, capital_settings, formats)
    result = capital_settings.capital_settings(raw, labels, tmp_path)
    assert result.labels == labels
    assert recorded == [expected]
