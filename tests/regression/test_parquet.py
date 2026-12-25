"""Complete product runs: Parquet policy books preserve CSV output bytes."""

import json
from pathlib import Path

import polars as pl
import pytest

from avk.api import InputError, run
from avk.demo.generate import PRODUCTS, generate
from avk.testing.demo import MODES


def parquet_config(path: Path, suffix: str = "-parquet", own: str = "") -> Path:
    """A copy of the run file reading its policy books from Parquet, writing to the output
    folder and run file named with `suffix`. `own` keeps the Parquet books of tests that
    share the folder apart."""
    cfg = json.loads(path.read_text())
    for name, location in cfg["Inputs"]["Replace"].items():
        if "polic" not in name:
            continue
        source = Path(location["Path"])
        target = source.with_name(f"{source.stem}{own}.parquet")
        pl.read_csv(source, infer_schema_length=None).write_parquet(target, row_group_size=1703)
        cfg["Inputs"]["Replace"][name] = {**location, "Path": str(target), "Source": "parquet"}
    # Opening books are independent policy inputs for the roll-forward.
    opening = cfg.get("IFRS17", {}).get("Roll_Forward", {}).get("Opening", {})
    for name, source in opening.get("Policy_Data", {}).items():
        source = Path(source)
        target = source.with_name(f"{source.stem}{own}.parquet")
        pl.read_csv(source, infer_schema_length=None).write_parquet(target, row_group_size=1703)
        opening["Policy_Data"][name] = {"Path": str(target), "Source": "parquet"}
    cfg["Output_path"] += suffix
    result = path.with_name(path.stem + suffix + ".json")
    result.write_text(json.dumps(cfg))
    return result


@pytest.mark.parametrize("product", PRODUCTS)
@pytest.mark.parametrize("batch_size", [8192, 3073])
def test_parquet_product_bytes(demo_runs, product, batch_size):
    # The CSV runs are the session's shared 10k runs (see conftest.py), which
    # test_demo_suite also compares with the saved tables; only the Parquet runs are new.
    book = demo_runs.book(product)
    for mode in MODES:
        left = demo_runs.output(product, mode)
        suffix = f"-parquet-{batch_size}"
        alternate = parquet_config(book / f"{mode}.json", suffix, own=f"-{batch_size}")
        cfg = json.loads(alternate.read_text())
        cfg["Batch_Size"] = batch_size
        alternate.write_text(json.dumps(cfg))
        run(alternate)
        right = book / "output" / (mode + suffix)
        record = json.loads((right / "run_record.json").read_text())
        assert record["policy_sources"]
        for source in record["policy_sources"].values():
            assert source["batch_rows"] <= batch_size
            assert source["rows"] > 0
            assert source["batches"] == (source["rows"] + batch_size - 1) // batch_size

        expected = {p.relative_to(left): p.read_bytes() for p in left.rglob("*.csv")}
        actual = {p.relative_to(right): p.read_bytes() for p in right.rglob("*.csv")}
        assert actual and actual == expected


def test_parquet_cross_batch_duplicate_fails_with_record(tmp_path):
    path = generate(tmp_path, "TERM", 24, 209)
    alternate = parquet_config(path)
    cfg = json.loads(alternate.read_text())
    cfg["Batch_Size"] = 8
    alternate.write_text(json.dumps(cfg))
    location = next(v for k, v in cfg["Inputs"]["Replace"].items() if "polic" in k)
    book = Path(location["Path"])
    frame = pl.read_parquet(book)
    frame.with_columns(
        pl.when(pl.int_range(pl.len()) == 18)
        .then(pl.lit(frame["Policy Number"][0]))
        .otherwise(pl.col("Policy Number"))
        .alias("Policy Number")
    ).write_parquet(book, row_group_size=7)
    with pytest.raises(InputError, match="duplicate"):
        run(alternate)
    output = Path(cfg["Output_path"])
    assert json.loads((output / "run_record.json").read_text())["status"] == "failed"
    assert "duplicate" in (output / "error.log").read_text()


@pytest.mark.parametrize("product", PRODUCTS)
def test_parquet_streamed_policy_exports(tmp_path, product):
    config = generate(tmp_path, product, 17, 209)
    cfg = json.loads(config.read_text())
    cfg.update(Projection_Term=1, Output_seriatim_cf_flag=1, Batch_Size=7)
    config.write_text(json.dumps(cfg))
    run(config)
    alternate = parquet_config(config)
    run(alternate)
    left, right = tmp_path / "output/valuation", tmp_path / "output/valuation-parquet"
    assert {p.name: p.read_bytes() for p in left.glob("*.csv")} == {
        p.name: p.read_bytes() for p in right.glob("*.csv")
    }


@pytest.mark.parametrize(
    ("product", "columns"),
    [
        ("TERM", ("Policy Status",)),
        ("ACCIDENTAL_DEATH_RIDER", ("Policy Status",)),
        ("CRITICAL_ILLNESS_RIDER", ("Policy Status",)),
        ("DISABILITY_RIDER", ("Policy Status",)),
        ("CREDIT_LIFE", ("Mode", "Interest Accrue", "Mortality Table Loading Flag")),
    ],
)
@pytest.mark.parametrize("null_batch", [0, 3, None])
def test_parquet_nullable_policy_batches(tmp_path, product, columns, null_batch):
    config = generate(tmp_path, product, 32, 209)
    cfg = json.loads(config.read_text())
    cfg["Batch_Size"] = 8
    config.write_text(json.dumps(cfg))
    book = tmp_path / "policies.csv"
    frame = pl.read_csv(book, infer_schema_length=None)
    frame.with_columns(
        pl.when(pl.lit(True) if null_batch is None else pl.int_range(pl.len()) // 8 == null_batch)
        .then(None)
        .otherwise(pl.col(column))
        .alias(column)
        for column in columns
    ).write_csv(book)
    run(config)
    alternate = parquet_config(config)
    run(alternate)
    left, right = tmp_path / "output/valuation", tmp_path / "output/valuation-parquet"
    assert {p.name: p.read_bytes() for p in left.glob("*.csv")} == {
        p.name: p.read_bytes() for p in right.glob("*.csv")
    }


@pytest.mark.parametrize("operation", ["check", "run", "failure"])
def test_parquet_releases_temporary_mappings(tmp_path, monkeypatch, operation):
    import gc
    import tempfile

    from avk.api import check

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    config = parquet_config(generate(tmp_path / "book", "TERM", 17, 209))
    if operation == "check":
        report = check(config)
        frame = report.points.frame
        del report
        gc.collect()
        # A caller may retain a prepared frame beyond the report's lifetime.
        assert frame.height == 17
        del frame
    elif operation == "failure":

        def fail_after_preparation(state):
            if state["stage"] == "projecting":
                raise RuntimeError("cancel after preparation")

        with pytest.raises(RuntimeError, match="cancel after preparation"):
            run(config, progress=fail_after_preparation)
    else:
        run(config)
    gc.collect()
    assert not list(scratch.iterdir())


HELD = """
import os, sys, time
from avk.api import check
report = check(sys.argv[1])
assert report.points.frame["Policy_Number"].len() == 17
if sys.argv[2] == "stopped":
    print("ready", flush=True)
    time.sleep(60)
"""


@pytest.mark.parametrize("end", ["exit", "stopped"])
@pytest.mark.parametrize("product", ["TERM", "PARTICIPATING"])
def test_a_process_leaves_no_policy_data_behind(tmp_path, product, end):
    """A script may still hold the rows when it exits, and any process can be killed."""
    import os
    import subprocess
    import sys

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    config = parquet_config(generate(tmp_path / "book", product, 17, 209))
    env = os.environ | {"TEMP": str(scratch), "TMP": str(scratch), "TMPDIR": str(scratch)}
    process = subprocess.Popen(
        [sys.executable, "-c", HELD, str(config), end],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if end == "stopped":
        assert process.stdout.readline().strip() == "ready", process.stderr.read()
        process.kill()
    _, error = process.communicate(timeout=60)
    assert "PermissionError" not in error and (end == "stopped" or process.returncode == 0), error
    assert not list(scratch.iterdir())
