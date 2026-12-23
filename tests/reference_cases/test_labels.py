"""Values that only name something: another spelling, or a label the model does not project.
A policy written with them must give the same figures as the proven spelling."""

import json
from pathlib import Path

import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate
from avk.onboarding.contracts import policy_contract

from .stressed import case_output
from .universe import PRODUCTS

SPELLINGS = {"M": "Male", "F": "Female"}


@pytest.mark.parametrize("code", PRODUCTS)
def test_other_spellings_and_labels_change_nothing(tmp_path, code):
    generate(tmp_path, code, 12, 209)
    path = tmp_path / "valuation.json"
    cfg = json.loads(path.read_text())
    book = tmp_path / "policies.csv"
    plain = pl.read_csv(book)
    assert set(plain["Gender"]) <= set(SPELLINGS)
    labels = [pl.col("Gender").replace(SPELLINGS)]
    for column in {"Smoker", "Smoking Status"} & set(plain.columns):
        labels.append(pl.col(column).replace({"NS": "Non-Smoker", "S": "Smoker"}))
    for field in policy_contract(code).fields:
        if field.name in plain.columns or field.required:
            continue
        value = "INR" if field.name == "Currency" else next(iter(field.values))
        labels.append(pl.lit(value).alias(field.name))
    tables = []
    for name, frame in (("plain", plain), ("labelled", plain.with_columns(labels))):
        frame.write_csv(book)
        cfg["Output_path"] = str(tmp_path / name)
        path.write_text(json.dumps(cfg))
        run(path)
        tables.append(case_output(Path(cfg["Output_path"]), code, "Base", "seriatim_output"))
    assert tables[0].equals(tables[1])
