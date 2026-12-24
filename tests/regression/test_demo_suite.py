"""Seeded public book regressions, using the public saved reporting tables."""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import polars as pl
import pytest

from avk.api import ConfigError, InputError, check, run, with_column_names
from avk.demo.generate import PRODUCTS, generate
from avk.testing.demo import MODES, PRODUCT_MODES, tables
from avk.testing.parity import compare

SAVED = Path(__file__).resolve().parents[1] / "saved/demo"


def test_participating_dynamic_demo_uses_the_same_book_and_paths(tmp_path):
    base = generate(tmp_path, "PARTICIPATING", 20, 209)
    static = check(base.with_name("participating_static_paths.json"))
    dynamic = check(base.with_name("participating_dynamic.json"))
    assert static.scenarios.ids == dynamic.scenarios.ids == tuple(map(str, range(1, 9)))
    assert dynamic.scenarios.provenance["central_id"] == "1"
    columns = ["B_dynamic_bonus", "B_dynamic_lapses"]
    assert static.points.frame.drop(columns).equals(dynamic.points.frame.drop(columns))
    for name in columns:
        assert (static.points.frame[name] == 0).all()
        assert (dynamic.points.frame[name] == 1).all()
    result = run(dynamic.config)
    summary = pl.read_csv(
        next(p for p in result.files if p.name == "PARTICIPATING_supportability.csv")
    )
    assert summary.filter(pl.col("IS_TOTAL")).height == 1


def regression(folder, product, count, mode):
    run(folder / f"{mode}.json")
    verify(folder, product, count, mode)


def verify(folder, product, count, mode):
    """The completed run's audit files, and its reporting tables against the saved ones."""
    output = folder / "output" / mode
    record = json.loads((output / "run_record.json").read_text())
    assert record["status"] == "completed"
    assert record["engine_version"]
    assert record["kernel_identities"]
    assert "fix_set" not in record
    assert record["settings"]["Products_to_run"] == [product]
    assert record["cases"]
    assert record["timings"]
    for item in record["inputs"].values():
        assert item["sha256"] == hashlib.sha256(Path(item["path"]).read_bytes()).hexdigest()
    assert str(folder / f"{mode}.json") in {v["path"] for v in record["inputs"].values()}
    assert (output / "main.log").is_file()
    assert (output / "error.log").read_text() == ""
    assert json.loads((output / "run_status.json").read_text())["status"] == "completed"
    actual = tables(output)
    home = SAVED / str(count) / product / mode
    expected = {
        p.relative_to(home).with_suffix(".csv").as_posix(): p for p in home.rglob("*.parquet")
    }
    assert actual.keys() == expected.keys(), (actual.keys(), expected.keys())
    assert expected, "Generate saved results with python -m avk.testing.demo"
    for name, golden in expected.items():
        compare(actual[name], golden).assert_ok()


def assert_par_demo_supportability(folder, seriatim):
    """Weight the BE P10 diagnostic by contractual maturity payouts."""
    variant, term, ppt = "Product Variant", "Policy Term (Years)", "Premium Payment Term (Years)"
    book = pl.read_csv(folder / "policies.csv")
    rates = pl.read_csv(folder / "basis/par_bonus_rates.csv").filter(pl.col("field") == "rate_be")
    variants = pl.read_csv(folder / "basis/par_variants.csv").filter(
        pl.col("field") == "variant_id"
    )
    scale = (
        pl.read_csv(folder / "basis/par_bonus_scales.csv")
        .filter(pl.col("field") == "terminal_in_force")
        .with_columns(
            pl.col("key").replace_strict(
                dict(zip(variants["value"].cast(pl.Int64), variants["key"], strict=True)),
                return_dtype=pl.String,
            )
        )
    )
    paying = (
        book.join(seriatim, left_on="Policy Number", right_on="Policy_Number", validate="1:1")
        .filter((pl.col("Policy Status") != 1) & (pl.col("POLICY_MONTH") < pl.col(ppt) * 12))
        .join(
            rates.select("key", pl.col("value").alias("rate")),
            left_on=variant,
            right_on="key",
            validate="m:1",
        )
        .join(
            scale.select("year", "key", pl.col("value").alias("scale")),
            left_on=[term, variant],
            right_on=["year", "key"],
            validate="m:1",
        )
        .with_columns(
            (
                pl.col("SUM_ASSURED")
                + (1 + pl.col("scale"))
                * (
                    (pl.col("SUM_ASSURED") + pl.col("VESTED_BONUS"))
                    * (1 + pl.col("rate")) ** (pl.col(term) - pl.col("POLICY_MONTH") // 12)
                    - pl.col("SUM_ASSURED")
                )
            ).alias("payout")
        )
        .sort("PAYOUT_RATIO")
    )
    weight = paying["payout"].sum()
    in_band = paying.filter((pl.col("PAYOUT_RATIO") - 1).abs() <= 0.15)
    share = in_band["payout"].sum() / weight
    assert share >= 0.70, f"Premium-paying P10 payout weight is {share:.2%}"
    median = paying.filter(pl.col("payout").cum_sum() >= weight / 2)["PAYOUT_RATIO"][0]
    assert abs(median - 1) <= 0.05, f"Premium-paying weighted median ratio is {median:.4f}"


@pytest.mark.parametrize(
    ("product", "mode"),
    [
        (product, mode)
        for product in (
            *PRODUCTS,
            "PARTICIPATING",
            "IMMEDIATE_ANNUITY",
            "NONPAR_SAVINGS",
            "DEFERRED_ANNUITY",
            "UNIVERSAL_LIFE",
        )
        for mode in PRODUCT_MODES[product]
    ],
)
def test_public_10k(demo_runs, product, mode):
    # The run is shared with test_parquet's byte comparison (see conftest.py).
    output = demo_runs.output(product, mode)
    if product == "PARTICIPATING" and mode == "valuation":
        aggregate = pl.read_csv(output / "PARTICIPATING_Base_aggregate_output.csv")
        assert aggregate["CASHFLOWS_ESTATE_BE"].min() > 0
        assert_par_demo_supportability(
            demo_runs.book(product), pl.read_csv(output / "PARTICIPATING_Base_seriatim_output.csv")
        )
    verify(demo_runs.book(product), product, 10000, mode)


@pytest.mark.parametrize("mode", PRODUCT_MODES["UNIT_LINKED"])
def test_public_10k_unit_linked(demo_runs, mode):
    demo_runs.output("UNIT_LINKED", mode)
    verify(demo_runs.book("UNIT_LINKED"), "UNIT_LINKED", 10000, mode)


@pytest.mark.slow
@pytest.mark.parametrize("product", PRODUCTS)
def test_public_100k(tmp_path, product):
    generate(tmp_path, product, 100000, 209)
    for mode in MODES:
        regression(tmp_path, product, 100000, mode)


@pytest.mark.slow
def test_public_100k_batch_thread_bytes(tmp_path):
    generate(tmp_path, "TERM", 100000, 209)
    cfg = json.loads((tmp_path / "valuation.json").read_text())
    outputs = []
    for batch, threads in ((1024, 1), (8192, 4)):
        folder = tmp_path / f"output-{threads}"
        cfg.update(Batch_Size=batch, Output_path=str(folder))
        path = tmp_path / f"run-{threads}.json"
        path.write_text(json.dumps(cfg))
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from avk.api import ConfigError, run; import sys; run(sys.argv[1])",
                str(path),
            ],
            env={**os.environ, "NUMBA_NUM_THREADS": str(threads)},
            capture_output=True,
            text=True,
            timeout=900,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        outputs.append(
            {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*.csv")}
        )
    assert outputs[0] and outputs[0] == outputs[1]


def test_rider_event_perturbation_fails(tmp_path):
    """The manifest must reject an event-count drift below the monetary floor."""
    golden = (
        SAVED
        / "10000/ACCIDENTAL_DEATH_RIDER/valuation"
        / "ACCIDENTAL_DEATH_RIDER_Base_aggregate_output.parquet"
    )
    frame = with_column_names(pl.read_parquet(golden))
    candidate = tmp_path / "perturbed.parquet"
    frame.with_columns(
        pl.when(pl.col("Projection_Step") == 1)
        .then(pl.col("DECREMENTS_ADB_BE") + 0.000005)
        .otherwise(pl.col("DECREMENTS_ADB_BE"))
        .alias("DECREMENTS_ADB_BE")
    ).write_parquet(candidate)
    report = compare(candidate, golden)
    assert not report.ok
    result = next(c for c in report.columns if c.name.upper() == "DECREMENTS_ADB_BE")
    assert result.tolerance_class == "decrement"
    assert result.mismatches == 1


def test_failed_run_leaves_audit(tmp_path):
    generate(tmp_path, "TERM", 8, 209)
    path = tmp_path / "valuation.json"
    cfg = json.loads(path.read_text())
    cfg["Products_to_run"] = ["UNKNOWN_PRODUCT"]
    path.write_text(json.dumps(cfg))
    with pytest.raises(ConfigError, match="Unknown product"):
        run(path)
    output = tmp_path / "output/valuation"
    record = json.loads((output / "run_record.json").read_text())
    assert record["status"] == "failed"
    assert record["error"]
    assert (output / "error.log").read_text().strip()
    assert json.loads((output / "run_status.json").read_text())["status"] == "failed"


@pytest.mark.parametrize(
    "key, value",
    [("Sensitivities_Flag", 0), ("Sensitivities_Flag", 1), ("data_source", {})],
)
def test_unknown_run_file_keys_tell_reader_to_delete_them(tmp_path, key, value):
    path = generate(tmp_path, "TERM", 8, 209)
    cfg = json.loads(path.read_text())
    cfg[key] = value
    path.write_text(json.dumps(cfg))

    with pytest.raises(ConfigError, match=rf"Unknown run-file key {key}.*Delete it"):
        check(path)


def test_check_requires_explicit_inputs(tmp_path):
    path = generate(tmp_path, "TERM", 8, 209)
    cfg = json.loads(path.read_text())
    del cfg["Inputs"]
    path.write_text(json.dumps(cfg))

    with pytest.raises(ConfigError, match="Inputs is required"):
        check(path)


def _without_measurements(record: dict) -> dict:
    """The record without what a run reads off the clock and the computer. The resource plan,
    the kernels and every digest stay."""
    for key in ("started_at", "finished_at", "timings"):
        record.pop(key)
    for build in record["kernel_builds"]:
        for key in ("seconds", "cache_hit"):
            build.pop(key)
    resources = record["resources"]
    for key in ("peak_working_set", "excess", "warnings"):  # warnings compare with free memory
        resources.pop(key)
    for key in ("available_memory", "output_free", "temporary_free"):
        resources["limits"].pop(key)
    return record


@pytest.mark.parametrize("mode", ["valuation", "cases"])
def test_repeat_run_audit_is_deterministic(tmp_path, mode):
    generate(tmp_path, "TERM", 8, 209)
    path = tmp_path / f"{mode}.json"
    records = []
    generated_records = []
    for _ in range(2):
        run(path)
        record = json.loads((tmp_path / "output" / mode / "run_record.json").read_text())
        generated = record.get("generated_files", {})
        generated_records.append(generated)
        for item in generated.values():
            assert item["sha256"] == hashlib.sha256(Path(item["name"]).read_bytes()).hexdigest()
        records.append(_without_measurements(record))
    assert records[0] == records[1]
    assert records[0]["resources"]["products"] and records[0]["kernel_builds"]
    if mode == "cases":
        assert all(generated_records), "Generated aggregates must be separate from supplied inputs"


def test_failed_progress_callback_leaves_audit(tmp_path):
    path = generate(tmp_path, "TERM", 8, 209)

    def observer(state):
        raise RuntimeError("observer stopped")

    with pytest.raises(RuntimeError, match="observer stopped"):
        run(path, progress=observer)
    output = tmp_path / "output/valuation"
    assert json.loads((output / "run_record.json").read_text())["status"] == "failed"
    assert "observer stopped" in (output / "error.log").read_text()


def test_run_records_effective_paths(tmp_path):
    path = generate(tmp_path, "TERM", 8, 209)
    cfg = json.loads(path.read_text())
    cfg["Output_path"] = "relative-output"
    path.write_text(json.dumps(cfg))
    root = tmp_path / "effective-root"
    diagnostics = tmp_path / "diagnostics"
    run(path, root=root, diagnostics=diagnostics)
    record = json.loads((root / "relative-output/run_record.json").read_text())
    assert record["resolved_root"] == str(root)
    assert record["output_path"] == str(root / "relative-output")
    assert record["diagnostics_path"] == str(diagnostics)


@pytest.mark.parametrize("entry", ["api", "cli"])
@pytest.mark.parametrize("format_name", ["json", "yaml"])
def test_invalid_settings_leave_audit(tmp_path, entry, format_name):
    path = generate(tmp_path, "TERM", 8, 209)
    cfg = json.loads(path.read_text())
    cfg["Batch_Size"] = 0
    if format_name == "yaml":
        from datetime import date

        import yaml

        cfg["Valuation_Date"] = date(2025, 12, 31)
        path = path.with_suffix(".yaml")
        path.write_text(yaml.safe_dump(cfg))
    else:
        path.write_text(json.dumps(cfg))
    output = tmp_path / "output/valuation"
    if entry == "cli":
        output = tmp_path / "requested-output"
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from avk.cli import main; raise SystemExit(main())",
                "run",
                str(path),
                "--output",
                str(output),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 1, result.stdout + result.stderr
    else:
        with pytest.raises(ConfigError, match="Batch_Size"):
            run(path)
    record = json.loads((output / "run_record.json").read_text())
    assert record["status"] == "failed"
    # The rejected value is not recorded; the error names the field.
    assert record["settings"] == {}
    assert record["output_path"] == str(output)
    assert record["inputs"][str(path)]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert "Batch_Size" in record["error"]
    assert str(path) in {v["path"] for v in record["inputs"].values()}
    assert "Batch_Size" in (output / "error.log").read_text()
    assert json.loads((output / "run_status.json").read_text())["status"] == "failed"


@pytest.mark.parametrize("damage", ["missing", "malformed"])
def test_bad_configuration_with_explicit_output_leaves_audit(tmp_path, damage):
    path = generate(tmp_path, "TERM", 8, 209)
    if damage == "missing":
        path.unlink()
    else:
        path.write_text("{broken")
    output = tmp_path / "requested-output"
    with pytest.raises(ConfigError):
        run(path, output=output)
    record = json.loads((output / "run_record.json").read_text())
    assert record["status"] == "failed"
    expected = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
    assert record["inputs"][str(path)]["sha256"] == expected
    assert (output / "error.log").read_text().strip()


def test_policy_parse_failure_audit_excludes_row_contents(tmp_path):
    path = generate(tmp_path, "TERM", 8, 209)
    book = tmp_path / "policies.csv"
    header, rows = book.read_text().split("\n", 1)
    book.write_text(header + '\n"PRIVATE_POLICY_123,' + rows)
    with pytest.raises(InputError):
        run(path)
    output = tmp_path / "output/valuation"
    for name in ("error.log", "run_record.json"):
        text = (output / name).read_text()
        assert "PRIVATE_POLICY_123" not in text
        path_text = json.loads(text)["error"] if name == "run_record.json" else text
        assert str(book) in path_text and "policies_term" in path_text
        assert "ComputeError" in text
        assert re.search(r"; (?:line|row) [0-9]+", text)
        assert "DEMO1" not in text
