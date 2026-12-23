"""A split job may take the unchanged shard results of earlier jobs. Whatever it takes, its
published files are those of a clean run; whatever changed is projected again."""

import json
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from avk.api import (
    JobError,
    cancel_job,
    check,
    combine_job,
    job_result,
    job_shards,
    split_job,
    submit_job,
    verify_job,
    work_job,
)
from avk.cli import main
from avk.demo.generate import generate
from avk.esg.base import DeferredScenarios
from avk.esg.library import write_parquet
from avk.model import fingerprint
from avk.runs.jobs import shards
from avk.runs.jobs.records import Contribution, ShardOutcome, ShardSummary
from avk.runs.jobs.store import Job, store_folder, write_atomic

from .test_job_shards import path_run, same_results


def shards_of(job_id: str, store: Path) -> ShardSummary:
    summary = job_result(job_id, store=store).manifest.shards
    assert summary is not None
    return summary


class Book:
    """A run file whose settings and tables a test changes between jobs."""

    def __init__(self, file: Path, store: Path) -> None:
        self.file, self.store = file, store

    @property
    def config(self) -> dict:
        return json.loads(self.file.read_text())

    def set(self, **values: object) -> None:
        self.file.write_text(json.dumps(self.config | values))

    def table(self, name: str) -> Path:
        return Path(self.config["Inputs"]["Replace"][name]["Path"])

    def edit(self, name: str, change) -> None:
        path = self.table(name)
        change(pl.read_csv(path, infer_schema_length=None)).write_csv(path)

    def job(self, *reuse: str, blocks: int = 1, paths: int | None = None) -> str:
        split = split_job(
            self.file, store=self.store, blocks_per_shard=blocks, paths_per_shard=paths, reuse=reuse
        )
        work_job(split.job_id, store=self.store)
        status = combine_job(split.job_id, store=self.store)
        assert status.state == "succeeded", status.error
        return split.job_id

    def clean(self) -> str:
        status = submit_job(self.file, store=self.store)
        assert status.state == "succeeded", status.error
        return status.job_id

    def outcome(self, job_id: str) -> tuple[dict[str, str], dict[str, list[str]]]:
        """From the manifest: shard to the job that projected it, and shard to what changed."""
        summary = shards_of(job_id, self.store)
        assert summary.reused is not None and summary.recomputed is not None
        assert len(summary.reused) + len(summary.recomputed) == summary.shards
        return {k: v.projected_in for k, v in summary.reused.items()}, summary.recomputed


def scaled(column: str, factor: float, row: int | None = None):
    where = pl.lit(True) if row is None else pl.int_range(pl.len()) == row
    return lambda table: table.with_columns(
        pl.when(where).then(pl.col(column) * factor).otherwise(pl.col(column)).alias(column)
    )


@pytest.fixture
def term(tmp_path) -> Book:
    """2,100 policies: two whole blocks and a part of a third."""
    book = Book(generate(tmp_path / "book", "TERM", 2100, 209), tmp_path / "store")
    book.set(Projection_Term=3)
    return book


def test_three_cycles_equal_a_clean_replay(term):
    first = term.job()
    same_results(term.store, term.clean(), first)
    assert shards_of(first, term.store).reused is None  # nothing was asked for

    # Second cycle: one policy of the second block is corrected and one is added at the end.
    term.edit("policies_term", scaled("Sum Assured", 2.0, row=1500))
    added = {"Policy Number": pl.lit("NEW1")}
    term.edit("policies_term", lambda t: pl.concat([t, t.tail(1).with_columns(**added)]))
    second = term.job(first)
    same_results(term.store, term.clean(), second)
    reused, recomputed = term.outcome(second)
    assert reused == {"s0001": first}
    assert recomputed["s0002"] == ["policies"]
    assert recomputed["s0003"] == ["no earlier shard covers these paths and policies"]

    # Third cycle: another policy of the second block. The first shard's result comes from the
    # second job, which had it from the first.
    term.edit("policies_term", scaled("Premium Amount", 1.5, row=1100))
    third = term.job(second)
    same_results(term.store, term.clean(), third)
    reused, recomputed = term.outcome(third)
    assert reused == {"s0001": first, "s0003": second}
    assert recomputed == {"s0002": ["policies"]}
    named = shards_of(third, term.store).reused["s0001"]
    assert (named.job_id, named.shard_id, named.projected_in) == (second, "s0001", first)
    assert verify_job(third, store=term.store).ok


def test_a_change_to_one_product_leaves_the_other(term, tmp_path):
    other = json.loads(generate(tmp_path / "other", "CREDIT_LIFE", 1100, 209).read_text())
    inputs = term.config["Inputs"]
    name = next(n for n in other["Inputs"]["Replace"] if n.startswith("policies"))
    inputs["Replace"][name] = other["Inputs"]["Replace"][name]
    term.set(Inputs=inputs, Products_to_run=["TERM", "CREDIT_LIFE"])
    first = term.job()
    term.edit("lapse_rates_term", scaled("value", 1.1))
    second = term.job(first)
    same_results(term.store, term.clean(), second)
    reused, recomputed = term.outcome(second)
    products = {s.shard_id: s.product for s in job_shards(second, store=term.store).shards}
    assert {products[shard] for shard in reused} == {"CREDIT_LIFE"}
    assert {products[shard] for shard in recomputed} == {"TERM"}
    assert all(names == ["table lapse_rates_term"] for names in recomputed.values())


def _parameter(book: Book) -> None:
    def change(table: pl.DataFrame) -> pl.DataFrame:
        margin = pl.col("parameter") == "prudent_margin_mortality"
        assert table.filter(margin).height
        value = pl.when(margin).then(0.2).otherwise(pl.col("value")).alias("value")
        return table.with_columns(value)

    book.edit("product_parameters", change)


CHANGES = {
    "rate": (lambda b: b.edit("mortality", scaled("value", 1.01)), {"table mortality"}),
    "margin": (_parameter, {"reserving parameters"}),
    "date": (lambda b: b.set(Valuation_Date="2026-01-31"), {"policies"}),
    "horizon": (lambda b: b.set(Projection_Term=4), {"outputs"}),
}


@pytest.mark.parametrize("kind", CHANGES)
def test_a_changed_input_is_projected_again(term, kind):
    change, expected = CHANGES[kind]
    first = term.job(blocks=3)
    change(term)
    second = term.job(first, blocks=3)
    same_results(term.store, term.clean(), second)
    reused, recomputed = term.outcome(second)
    assert not reused and expected <= set(recomputed["s0001"]), recomputed


@pytest.mark.parametrize("kind", ["engine", "environment", "formulas"])
def test_another_engine_or_environment_reuses_nothing(term, monkeypatch, kind):
    first = term.job(blocks=3)
    if kind == "engine":
        monkeypatch.setattr(shards, "build_identity", lambda: {"source_sha256": "0" * 64})
    elif kind == "environment":
        original = shards.environment
        monkeypatch.setattr(
            shards,
            "environment",
            lambda backend: original(backend).model_copy(update={"numba": "0.0"}),
        )
    else:  # as if the earlier job had run another kernel
        source = shards.Shard(Job(store_folder(term.store), first), "s0001")
        outcome = source.outcome()
        work = shards.work_record(
            {k: v for k, v in outcome.contribution.work.parts.items() if " " in k},
            kernel="another",
            engine_source="",
            environment="",
        )
        _rewrite(source, outcome, work=work)
    reused, recomputed = term.outcome(term.job(first, blocks=3))
    assert not reused and kind in recomputed["s0001"]


def _rewrite(shard, outcome: ShardOutcome, **changes: object) -> None:
    contribution = outcome.contribution.model_copy(update=changes)
    write_atomic(shard.outcome_path, outcome.model_copy(update={"contribution": contribution}))
    write_atomic(shard.result / shards.CONTRIBUTION, contribution)


def test_paths_are_compared_one_range_at_a_time(tmp_path):
    book = Book(path_run(tmp_path / "book", 1100, 3), tmp_path / "store")
    first = book.job(paths=1)
    source = Path(book.config["Inputs"]["Scenarios"]["Path"])
    paths = check(book.file).scenarios
    assert paths is not None
    variables = {name: np.array(values) for name, values in paths.variables.items()}
    variables["roi"][1, 5] += 0.001
    source.unlink()
    write_parquet(replace(paths, variables=variables), source)
    second = book.job(first, paths=1)
    same_results(book.store, book.clean(), second)
    reused, recomputed = book.outcome(second)
    planned = shards.read_plan(Job(store_folder(book.store), second)).shards
    changed = {s.shard_id for s in planned if s.paths == (1, 2)}
    assert set(recomputed) == changed and len(reused) == 4
    assert all(names == ["scenarios"] for names in recomputed.values())


def test_generated_paths_are_compared_by_their_values(tmp_path, monkeypatch):
    """A generated set is never held whole; new paths leave the others alone."""
    book = Book(generate(tmp_path / "book", "TERM", 1100, 209), tmp_path / "store")

    def rates(seed: int, scenarios: int) -> dict:
        settings = {"Scenarios": scenarios, "Seed": seed, "Measure": "risk_neutral"}
        settings |= {"Mean_Reversion": 0.05, "Volatility": 0.01}
        generated = {"Source": "generator", "Generator": "HullWhiteRatesESG", "Settings": settings}
        return book.config["Inputs"] | {"Scenarios": generated}

    summary = {"Percentiles": [0.5], "CTE_Levels": [0.8], "Tail": "upper"}
    book.set(Projection_Term=2, Scenario_Summary=summary, Inputs=rates(5, 4))
    monkeypatch.setattr(
        DeferredScenarios, "variables", property(lambda self: pytest.fail("held every path"))
    )
    first = book.job(blocks=2, paths=2)
    # Two more paths: those already projected are the same paths.
    book.set(Inputs=rates(5, 6))
    second = book.job(first, blocks=2, paths=2)
    same_results(book.store, book.clean(), second)
    reused, recomputed = book.outcome(second)
    assert reused == {"s0001": first, "s0002": first} and set(recomputed) == {"s0003"}
    book.set(Inputs=rates(6, 6))
    third = book.job(second, blocks=2, paths=2)
    same_results(book.store, book.clean(), third)
    assert book.outcome(third) == ({}, {f"s000{n}": ["scenarios"] for n in (1, 2, 3)})


def test_what_the_kernel_does_not_read_changes_nothing(tmp_path):
    """Renamed policies, other statistics and a shard at another place."""
    book = Book(path_run(tmp_path / "book", 2048, 2), tmp_path / "store")
    first = book.job()
    renamed = pl.concat_str(pl.lit("X"), pl.col("Policy Number")).alias("Policy Number")
    book.edit("policies_term", lambda t: pl.concat([t.tail(1024), t.head(1024)]))
    book.edit("policies_term", lambda t: t.with_columns(renamed))
    book.set(Scenario_Summary={"Percentiles": [0.75], "CTE_Levels": [0.5], "Tail": "lower"})
    second = book.job(first)
    same_results(book.store, book.clean(), second)
    named = shards_of(second, book.store).reused
    assert {k: v.shard_id for k, v in named.items()} == {"s0001": "s0002", "s0002": "s0001"}


def test_streaming_and_memory_settings_do_not_change_a_digest(tmp_path):
    whole = Book(path_run(tmp_path / "book", 2100, 2), tmp_path / "store")
    streamed = Book(path_run(tmp_path / "streamed", 2100, 2, streamed=True), whole.store)
    second = streamed.job(whole.job(blocks=3), blocks=3)
    assert set(streamed.outcome(second)[0]) == {"s0001"}
    same_results(whole.store, streamed.clean(), second)


@pytest.mark.parametrize(
    "damage, reason",
    [
        ("changed", "has changed since publication"),
        ("missing", "is missing"),
        ("unreadable", "cannot be read"),
    ],
)
def test_a_damaged_result_is_never_used(term, damage, reason):
    first = term.job(blocks=3)
    file = Job(store_folder(term.store), first).folder / "shards" / "s0001" / "result"
    partials = file / shards.PARTIALS
    if damage != "changed":
        partials.unlink()
        if damage == "unreadable":
            partials.mkdir()  # opening it fails, as for a file that is locked or refused
    else:
        content = bytearray(partials.read_bytes())
        content[-1] ^= 1
        partials.write_bytes(content)
    second = term.job(first, blocks=3)
    same_results(term.store, term.clean(), second)
    reused, recomputed = term.outcome(second)
    assert not reused
    assert recomputed["s0001"] == [
        f"shard s0001 of job {first} cannot be used: its partials.npy {reason}"
    ]


def test_only_a_combined_split_job_can_be_reused(term):
    whole = term.clean()
    waiting = split_job(term.file, store=term.store).job_id
    cancelled = split_job(term.file, store=term.store).job_id
    work_job(cancelled, store=term.store)
    cancel_job(cancelled, store=term.store)
    before = {path.name for path in (term.store / "jobs").iterdir()}
    for job_id, reason in (
        (whole, "was not split"),
        (waiting, "is queued"),
        (cancelled, "is cancelled"),
        ("j20000101-000000-000000", "j20000101"),
    ):
        with pytest.raises(JobError, match=reason):
            split_job(term.file, store=term.store, reuse=[job_id])
    assert {path.name for path in (term.store / "jobs").iterdir()} == before


def test_results_without_digests_are_refused(term):
    first = term.job(blocks=3)
    source = shards.Shard(Job(store_folder(term.store), first), "s0001")
    _rewrite(source, source.outcome(), work=None)
    with pytest.raises(JobError, match="do not record what they read"):
        split_job(term.file, store=term.store, reuse=[first])


def test_an_earlier_job_deleted_after_the_split_is_reported(term):
    first, other = term.job(blocks=3), term.job(blocks=3)
    split = split_job(term.file, store=term.store, blocks_per_shard=3, reuse=[first])
    both = split_job(term.file, store=term.store, blocks_per_shard=3, reuse=[first, other])
    shutil.rmtree(term.store / "jobs" / first)
    (shard,) = work_job(split.job_id, store=term.store).shards
    assert shard.state == "succeeded" and shard.reused_from is None
    assert len(shard.changed) == 1 and first in shard.changed[0]
    (shard,) = work_job(both.job_id, store=term.store).shards
    assert shard.reused_from == other


def test_the_command_names_what_was_reused(term, capsys):
    first = term.job(blocks=2)
    term.edit("policies_term", scaled("Sum Assured", 2.0, row=2099))
    words = [str(term.file), "--store", str(term.store), "--blocks-per-shard", "2"]
    assert main(["job", "split", *words, "--reuse", first]) == 0
    second = capsys.readouterr().out.split()[1]
    assert main(["job", "work", second, "--store", str(term.store), "--processes", "2"]) == 0
    shown = capsys.readouterr().out
    assert f"s0001 TERM paths 0-0 blocks 0-1 succeeded; reused from {first}" in shown
    assert "s0002 TERM paths 0-0 blocks 2-2 succeeded; not reused: policies" in shown


def test_every_array_the_kernel_reads_changes_a_digest(term, monkeypatch):
    """Take the lowered inputs of a real run and change each array in turn."""
    seen = []
    original = fingerprint.InputDigests

    class Recording(original):
        def __init__(self, kernel, request):
            super().__init__(kernel, request)
            self.made = (kernel, request)

        def add_policies(self, inputs):
            seen.append((*self.made, inputs))
            super().add_policies(inputs)

    monkeypatch.setattr("avk.runs.valuation.InputDigests", Recording)
    split = split_job(term.file, store=term.store, blocks_per_shard=3)
    work_job(split.job_id, store=term.store)
    kernel, request, inputs = seen[0]
    layout = kernel.layout

    def digests(given, asked=request):
        found = original(kernel, asked)
        found.add_policies(given)
        found.add_paths(given.scenarios, range(given.paths))
        return found.result()

    base = digests(inputs)
    assert digests(inputs) == base

    def bumped(values):
        copy = np.array(values)
        copy.flat[-1] += 1
        return copy

    def swapped(name, key, value):
        return replace(inputs, **{name: {**getattr(inputs, name), key: value}})

    table = {name: inputs.tables[name] for name, _ in layout.tables}
    variants = {f"field {n}": swapped("fields", n, bumped(inputs.fields[n])) for n in layout.fields}
    variants |= {f"key {k}": swapped("keys", k, bumped(inputs.keys[k])) for k in layout.keymaps}
    variants |= {
        f"table {n}": swapped("tables", n, replace(t, values=bumped(t.values)))
        for n, t in table.items()
    }
    variants |= {f"basis {b}": swapped("params", b, bumped(inputs.params[b])) for b in layout.bases}
    variants |= {
        f"scenario {n}": swapped("scenarios", n, bumped(inputs.scenarios[n]))
        for n in layout.scen_vars
    }
    variants |= {
        f"run {n}": swapped("run_params", n, inputs.run_params[n] + 1) for n in layout.run_params
    }
    variants |= {
        f"curve {n}": swapped("curves", n, bumped(inputs.curves[n])) for n, _ in layout.curves
    }
    assert len(variants) > 20
    missed = [name for name, given in variants.items() if digests(given) == base]
    assert not missed
    fewer = replace(request, aggregate=request.aggregate[1:])
    assert fingerprint.changed_parts(digests(inputs, fewer), base) == ["outputs"]


def test_the_number_of_paths_and_policies_counts_even_when_nothing_of_them_is_read():
    """A company product may read no scenario variable; its files still have one row a path."""
    layout = SimpleNamespace(
        fields=(), keymaps=(), tables=(), starts=(), bases=(), run_params=(), curves=(),
        monthly_params=(), scen_vars=(),
    )  # fmt: skip
    kernel = SimpleNamespace(layout=layout, manifest={})
    request = SimpleNamespace(aggregate=("deaths",), slices=())

    def parts(policies: int, *paths: int) -> dict[str, str]:
        digests = fingerprint.InputDigests(kernel, request)
        digests.add_policies(SimpleNamespace(months=12, policies=policies))
        for stop, start in zip(paths, (0, *paths), strict=False):
            digests.add_paths({}, range(start, stop))
        return digests.result()

    assert parts(5, 4) == parts(5, 2, 4)  # however they are fed
    assert fingerprint.changed_parts(parts(5, 4), parts(5, 3)) == ["scenarios"]
    assert fingerprint.changed_parts(parts(5, 4), parts(6, 4)) == ["policies"]


def test_a_contribution_of_an_older_engine_is_still_read(term):
    first = term.job(blocks=3)
    folder = Job(store_folder(term.store), first).folder / "shards" / "s0001" / "result"
    record = json.loads((folder / shards.CONTRIBUTION).read_text())
    for name in ("work", "reused", "changed"):
        del record[name]
    assert Contribution.model_validate(record).work is None
    assert job_result(first, store=term.store).names


def test_a_second_worker_leaves_a_shard_alone_while_the_first_copies(term, monkeypatch):
    first = term.job(blocks=3)
    split = split_job(term.file, store=term.store, blocks_per_shard=3, reuse=(first,))
    copy, seen = shards.copy_verified, []

    def paused(folder, files, staging):
        problem = copy(folder, files, staging)
        if not seen:  # the copy is complete and not yet published
            seen.append(None)
            seen[0] = work_job(split.job_id, store=term.store).counts()
        return problem

    monkeypatch.setattr(shards, "copy_verified", paused)
    work_job(split.job_id, store=term.store)
    assert seen[0]["running"] == 1 and seen[0].get("succeeded", 0) == 0
    assert combine_job(split.job_id, store=term.store).state == "succeeded"
    summary = shards_of(split.job_id, term.store)
    assert (len(summary.reused), len(summary.recomputed)) == (1, 0)
    attempts = Job(store_folder(term.store), split.job_id).folder / "shards" / "s0001" / "attempts"
    assert len([item for item in attempts.iterdir() if item.is_dir()]) == 1
    assert verify_job(split.job_id, store=term.store).ok


def test_two_worker_processes_reuse_what_a_clean_run_gives(term):
    first = term.job(blocks=1)
    split = split_job(term.file, store=term.store, blocks_per_shard=1, reuse=(first,))
    count = len(job_shards(split.job_id, store=term.store).shards)
    assert count > 1
    work_job(split.job_id, store=term.store, processes=2)
    assert combine_job(split.job_id, store=term.store).state == "succeeded"
    summary = shards_of(split.job_id, term.store)
    assert (len(summary.reused), len(summary.recomputed)) == (count, 0)
    same_results(term.store, term.clean(), split.job_id)
