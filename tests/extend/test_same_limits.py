"""A new product keeps every limit of the product it is made from."""

import json
import re
from itertools import product
from pathlib import Path

import pytest

from avk import api
from avk.extend.create import BASES, new_package
from avk.onboarding.basis import basis_checklist
from avk.onboarding.contracts import policy_contract
from avk.onboarding.tables import book_tables, table_contract
from avk.runs.capabilities import RUN_TYPES, support
from avk.runs.config import load_run_config
from avk.runtime.errors import ConfigError, InputError

SOURCES = Path(api.__file__).parent


@pytest.mark.parametrize("base", BASES)
def test_every_limit_of_the_starting_product_holds(base: str, tmp_path: Path, trial) -> None:
    folder = new_package(tmp_path, "made", base)
    factory = trial(folder)
    assert (factory.code, factory.made_from) == ("MADE", base)

    # No run that the starting product refuses, and no limit or condition left out.
    known = {item["code"]: item for item in api.capability_manifest()["products"]}
    limits = set(known[base]["restrictions"]) - {"Technical provisions are illustrative."}
    assert limits <= set(known["MADE"]["restrictions"])
    for run_type, cases, roll in product(RUN_TYPES, (False, True), (False, True)):
        mine, usual = (
            support(code, run_type, cases=cases, roll_forward=roll) for code in ("MADE", base)
        )
        assert usual.supported or not mine.supported, (run_type, cases, roll, usual.reasons)
        if mine.supported:
            assert set(mine.conditions) >= {c for c in usual.conditions if "declares no" not in c}

    # The same answer, in the same words, to a projection that ends too early.
    run_file = folder / "example" / "run.json"
    settings = json.loads(run_file.read_text(encoding="utf-8")) | {"Projection_Term": 2}
    run_file.write_text(json.dumps(settings), encoding="utf-8")

    def told(code: str) -> tuple[bool, str]:
        path = run_file
        if code == base:
            for table in run_file.parent.rglob("*.csv"):  # some name the product on each row
                table.write_text(table.read_text("utf-8").replace("MADE", base), "utf-8")
            path = run_file.with_name("base.json")
            path.write_text(json.dumps(settings | {"Products_to_run": [base]}), "utf-8")
        try:
            report = api.check(path)
            refused, text = False, " ".join([*report.notes])
        except InputError as error:
            refused, text = True, str(error)
        found = re.findall(r"Projection_Term 2 years ends before the [a-z ]+ of \d+", text)
        assert found, text
        return refused, found[0]

    assert told("MADE") == told(base)


def test_us_gaap_refuses_an_extension_before_reading_inputs(tmp_path, trial):
    folder = new_package(tmp_path, "made", "US_UNIVERSAL_LIFE")
    trial(folder)
    path = folder / "example" / "run.json"
    settings = json.loads(path.read_text(encoding="utf-8"))
    settings["Run_Type"] = "USGAAP"
    settings["US_GAAP"] = {"Current_Curve": [0.04] * settings["Projection_Term"]}
    path.write_text(json.dumps(settings), encoding="utf-8")

    verdict = support("MADE", "USGAAP")
    assert not verdict.supported
    with pytest.raises(ConfigError, match=re.escape(verdict.reasons[0])):
        api.check(path)
    with pytest.raises(ConfigError, match=re.escape(verdict.reasons[0])):
        api.run_kernels(path)


def test_the_settings_of_a_unit_linked_run_are_open_to_products_made_from_it(tmp_path, trial):
    folders = {base: new_package(tmp_path, base.lower().replace("_", "-") + "-two", base)
               for base in ("UNIT_LINKED", "TERM")}  # fmt: skip
    slope = {"enabled": True, "slope": 1.0, "floor": 0.5, "cap": 2.0}
    lapse = dict.fromkeys(("reserving", "be", "mc"), slope)
    for base, folder in folders.items():
        trial(folder)
        path = folder / "example" / "run.json"
        settings = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(settings | {"Dynamic_Lapse": lapse}), encoding="utf-8")
        if base == "UNIT_LINKED":
            assert load_run_config(path).dynamic_lapse is not None
        else:
            with pytest.raises(ConfigError, match="Dynamic_Lapse requires UNIT_LINKED"):
                load_run_config(path)


@pytest.mark.parametrize("base", BASES)
def test_policies_of_a_new_product_are_imported_like_the_starting_products(
    base: str, tmp_path: Path, trial
) -> None:
    folder = new_package(tmp_path, "made", base)
    trial(folder)
    # Its assumptions can be reviewed before the import is valued with them.
    items = basis_checklist(folder / "example" / "run.json", "MADE")
    assert any(item.present for item in items if item.file)
    if base in ("UNIT_LINKED", "PARTICIPATING"):
        with pytest.raises(ConfigError, match="MADE has a book of several tables"):
            policy_contract("MADE")
        assert book_tables("MADE") == book_tables(base)
        for table in book_tables(base):
            mine, usual = (table_contract(code, table) for code in ("MADE", base))
            assert mine.product == "MADE"
            assert [f.name for f in mine.fields] == [f.name for f in usual.fields]
        return
    mine, usual = policy_contract("MADE"), policy_contract(base)
    assert (mine.product, mine.made_from) == ("MADE", base)
    assert [f.name for f in mine.fields] == [f.name for f in usual.fields]
    label = next(f for f in mine.fields if f.name == "Product Code")
    assert set(label.values.values()) == {"MADE"}


def test_no_rule_of_a_run_asks_for_the_name_of_a_product() -> None:
    """A rule that asks `factory.code` or the end of a code misses every new product: it has to
    ask `made_from`. Technical provisions name their products on purpose."""
    asks = re.compile(r"\bcode\.endswith\(\"_|factory\.code (==|!=|in|not in) (?!self\._factories)")
    found = [
        f"{path.relative_to(SOURCES).as_posix()}: {line.strip()}"
        for part in ("runs", "products", "onboarding")
        for path in sorted((SOURCES / part).rglob("*.py"))
        for line in path.read_text(encoding="utf-8").splitlines()
        if asks.search(line) and "ELIGIBLE" not in line and path.name != "par_scenarios.py"
    ]
    assert found == []
