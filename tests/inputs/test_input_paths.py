import os
import warnings

import pytest

from avk.inputs import sources


def _table_list(folder, count=6):
    tables = folder / "Tables"
    tables.mkdir()
    lines = ["TableName,FolderName,FileName"]
    for k in range(count):
        (tables / f"T{k}.csv").write_text("a\n1\n")
        lines.append(f"t{k},Tables,T{k}.csv")
    index = folder / "index.csv"
    index.write_text("\n".join(lines) + "\n")
    return index


def test_each_folder_is_listed_once(tmp_path, monkeypatch):
    index = _table_list(tmp_path)
    listed = []
    real = os.listdir
    monkeypatch.setattr(sources.os, "listdir", lambda path: listed.append(path) or real(path))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        spec = sources.InputSpec.model_validate({"Tables": str(index)})
        found = sources.Sources.resolve(spec, base=tmp_path)
    assert len(found.locations) == 6
    assert len(listed) == len(set(listed))


@pytest.mark.skipif(os.name != "nt", reason="needs a file system that ignores case")
def test_another_spelling_of_a_path_warns(tmp_path):
    index = _table_list(tmp_path, 1)
    index.write_text("TableName,FolderName,FileName\nt0,tables,t0.csv\n")
    spec = sources.InputSpec.model_validate({"Tables": str(index)})
    with pytest.warns(UserWarning, match=r"case mismatch: .*t0\.csv \(on disk: T0\.csv\)"):
        sources.Sources.resolve(spec, base=tmp_path)
