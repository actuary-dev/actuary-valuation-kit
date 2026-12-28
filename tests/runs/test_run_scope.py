"""A checked specification identifies the same run at the projection boundary."""

import hashlib
import json
import logging
import shutil
from pathlib import Path
from typing import Any

import pytest

from avk import api
from avk.runs import build


def read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: dict[str, Any]) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def books(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("scope")
    term = api.generate_demo(folder / "term", "TERM", 40)
    api.generate_demo(folder / "ul", "UNIT_LINKED", 40)
    rider = api.generate_demo(folder / "rider", "ACCIDENTAL_DEATH_RIDER", 40)
    data = read(term)
    data["Products_to_run"].append("ACCIDENTAL_DEATH_RIDER")
    name = "policies_accidental_death"
    data["Inputs"]["Replace"][name] = read(rider)["Inputs"]["Replace"][name]
    write(term.with_name("both.json"), data)
    return folder


@pytest.fixture
def book(books: Path, tmp_path: Path) -> Path:
    original = books / "term"
    copy = shutil.copytree(original, tmp_path / "book")
    data = read(copy / "valuation.json")
    for location in data["Inputs"]["Replace"].values():
        location["Path"] = str(Path(location["Path"]).relative_to(original))
    return write(copy / "valuation.json", data)


@pytest.mark.parametrize("name", ["valuation", "cases", "capital", "measurement", "both"])
def test_run_records_checked_scope_before_projection(books: Path, tmp_path: Path, name: str):
    path = books / "term" / f"{name}.json"
    scope = api.resolve_scope(path)
    record = tmp_path / "run_record.json"
    seen = []

    def progress(state):
        if state["stage"] == "projecting" and not seen:
            seen.append(read(record)["scope_digest"])
            if name == "valuation":
                api.check(path.with_name("cases.json"))

    api.run(path, output=tmp_path, expected_scope=scope.digest, progress=progress)
    saved = read(record)
    assert seen == [scope.digest]
    assert saved["scope_digest"] == scope.digest
    assert saved["scope"] == scope.as_dict()
    assert saved["build"] == build.build_identity()
    assert saved["currency"] == "INR"  # of the policy data
    assert saved["scope"]["products"] == read(path)["Products_to_run"]
    assert saved["scope"]["policies"] == dict.fromkeys(read(path)["Products_to_run"], 40)
    assert saved["scope"]["cases"] == saved["cases"]
    if name == "capital":
        assert saved["scope"]["stresses"]
        matrix = path.with_name("correlations.csv").read_bytes()
        identified = saved["scope"]["settings"]["Stress_Set"]["Correlation"]["CSV"]
        assert identified == hashlib.sha256(matrix).hexdigest()
    if name == "both":
        assert scope.digest != api.resolve_scope(path.with_name("valuation.json")).digest
    old = {k: v for k, v in saved.items() if k not in {"scope", "scope_digest", "currency"}}
    checks = {c.aspect: c.status for c in api.pair_checks(saved, old)}
    assert checks["Run scope"] == checks["Policies · TERM"] == "unknown"
    assert checks["Cases and settings"] == "same"


def test_scope_is_portable_immutable_and_private(book: Path, books: Path, tmp_path: Path):
    data = read(book)
    data["Inputs"]["Connections"] = {"private": {"Kind": "sql", "Host": "secret", "Database": "x"}}
    data.update(Output_path=str(tmp_path / "elsewhere"), Device="cpu")
    write(book, data)
    target = tmp_path / "v2.json"
    api.migrate_run_file(book, target)
    assert {"Currency", "Scope_Digest"}.isdisjoint(api.run_file_settings(target))
    before = set(tmp_path.rglob("*"))
    scope = api.resolve_scope(book)
    assert isinstance(scope, api.RunScope)
    assert scope.digest == api.resolve_scope(target).digest
    assert scope.digest == api.resolve_scope(books / "term" / "valuation.json").digest
    assert before == set(tmp_path.rglob("*"))
    report = api.check(book)
    assert scope.notes == tuple(report.notes)
    assert scope.summaries == report.product_summaries
    body = scope.as_dict()
    assert body.pop("digest") == scope.digest
    text = json.dumps(body, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(text.encode()).hexdigest() == scope.digest
    assert not any(
        s in text for s in ("secret", "DEMO0", "policies.csv", "basis/", "\\", "elsewhere")
    )
    assert body["inputs"]["policies_term"]["role"] == "policies"
    assert body["inputs"]["mortality"]["role"] == "assumptions"
    assert set(body["inputs"]) == set(report.inputs.fingerprints)
    assert set(body["paths"]["TERM"]) == {"count", "measure", "sha256"}
    assert set(body["build"]) == {"build_id", "version", "source_sha256"}
    assert api.scope_differences(scope.body, scope.as_dict()) == ()
    body["settings"]["Batch_Size"] = 1
    assert scope.body["settings"]["Batch_Size"] == 8192
    with pytest.raises(TypeError):
        scope.body["settings"]["Batch_Size"] = 1


@pytest.mark.parametrize(
    "change",
    [
        {"Valuation_Date": "2026-01-31"},
        {"Batch_Size": 32},
        {"Output_seriatim_cf_flag": 1},
        {"Output_Request": {"Aggregate_Only": True}},
        {"fiscal_start_month": 4},
        {"Cases": [{"Name": "increase", "Shocks": {"mortality": {"Multiplicative": 1.2}}}]},
    ],
)
def test_changed_settings_change_the_scope(book: Path, change: dict[str, Any]):
    original = api.resolve_scope(book)
    changed = api.resolve_scope(write(book, read(book) | change))
    assert changed.digest != original.digest
    assert api.scope_differences(original.body, changed.as_dict())


def test_scope_tracks_used_content_and_source_only(book: Path, monkeypatch: pytest.MonkeyPatch):
    original = api.resolve_scope(book)
    book.with_name("balances.csv").write_bytes(b"unused")
    identity = build.build_identity()
    monkeypatch.setattr(build, "build_identity", lambda: identity)
    identity["python"] = "another version"
    assert api.resolve_scope(book).digest == original.digest
    identity["source_sha256"] = "f" * 64
    assert api.resolve_scope(book).digest != original.digest
    monkeypatch.undo()
    policies = book.with_name("policies.csv")
    rows = policies.read_bytes().splitlines(keepends=True)
    policies.write_bytes(b"".join(rows[:-1]))
    selected = api.resolve_scope(book)
    assert selected.digest != original.digest
    assert selected.body["policies"]["TERM"] == 39
    params = book.parent / read(book)["Inputs"]["Replace"]["product_parameters"]["Path"]
    assert b"0.025" in params.read_bytes()
    params.write_bytes(params.read_bytes().replace(b"0.025", b"0.026", 1))
    assert api.resolve_scope(book).digest != selected.digest


def test_case_override_is_identified_by_content(book: Path):
    data = read(book)
    alternate = book.with_name("alternative.csv")
    alternate.write_bytes(book.with_name("policies.csv").read_bytes())
    data["Cases"] = [
        {"Name": "other", "Overrides": {"Policy_Data": {"policies_term": alternate.name}}}
    ]
    data["Cases"][0]["Overrides"]["Policy_Data"]["policies_term"] = "policies.csv"
    same = api.resolve_scope(write(book, data))
    data["Cases"][0]["Overrides"]["Policy_Data"]["policies_term"] = alternate.name
    original = api.resolve_scope(write(book, data))
    assert original.digest == same.digest  # a copy holds the same policies
    sha = hashlib.sha256(alternate.read_bytes()).hexdigest()
    assert sha in json.dumps(original.as_dict()["settings"])
    assert alternate.name not in json.dumps(original.as_dict())
    alternate.write_bytes(alternate.read_bytes().replace(b"\n", b"\r\n"))
    assert api.resolve_scope(book).digest != original.digest


def test_currency_from_policies_and_conflict(books: Path, tmp_path: Path):
    path = books / "ul" / "valuation.json"
    scope = api.resolve_scope(path)
    assert scope.body["currency"] == scope.body["currencies"]["UNIT_LINKED"] == "INR"
    conflict = write(tmp_path / "run.json", read(path) | {"Currency": "USD"})
    for action in (api.resolve_scope, api.run):
        with pytest.raises(api.ConfigError) as error:
            action(conflict)
        assert all(word in str(error.value) for word in ("USD", "INR", "Currency"))


@pytest.mark.parametrize("key,value", [("Currency", "usd"), ("Scope_Digest", "F" * 64)])
def test_invalid_freeze_settings(book: Path, key: str, value: str):
    with pytest.raises(api.ConfigError, match=key):
        api.load_run_config(write(book, read(book) | {key: value}))


def test_file_and_caller_pins_must_agree(book: Path, tmp_path: Path):
    data = read(book) | {"Currency": "INR"}
    digest = api.resolve_scope(write(book, data)).digest
    write(book, data | {"Scope_Digest": digest})
    target = book.with_name("approved.json")
    api.migrate_run_file(book, target)
    assert api.resolve_scope(target).digest == digest
    with pytest.raises(api.ConfigError, match="Scope_Digest"):
        api.run(target, output=tmp_path, expected_scope="a" * 64)

    def stop(state):
        if state["stage"] == "projecting":
            raise InterruptedError

    with pytest.raises(InterruptedError):
        api.run(target, output=tmp_path, progress=stop, expected_scope=digest)
    record = read(tmp_path / "run_record.json")
    assert record["currency"] == "INR" and record["scope_digest"] == digest


@pytest.mark.parametrize("pin", ["file", "caller", "job"])
def test_edited_assumption_stops_before_writing_tables(book: Path, tmp_path: Path, pin: str):
    digest = api.resolve_scope(book).digest
    data = read(book)
    if pin != "caller":
        write(book, data | {"Scope_Digest": digest})
    table = book.parent / data["Inputs"]["Replace"]["mortality"]["Path"]
    table.write_bytes(table.read_bytes().replace(b"\n", b"\r\n"))
    current = api.resolve_scope(book).digest
    assert current != digest
    if pin == "job":
        job = api.submit_job(book, store=tmp_path / "store", detach=False)
        assert job.state == "failed" and job.result is None
        message = job.error or ""
    else:
        output = tmp_path / "results"
        with pytest.raises(api.ConfigError) as error:
            api.run(book, output=output, expected_scope=digest if pin == "caller" else None)
        assert read(output / "run_record.json")["scope_digest"] == current
        assert not list(output.rglob("*.csv")) and not list(output.rglob("*.parquet"))
        message = str(error.value)
    assert digest[:12] in message and current[:12] in message
    assert "approve" in message and "/" not in message and "\\" not in message


def test_explicit_output_defaults(book: Path):
    data = read(book)
    implicit = api.resolve_scope(book)
    data["Output_Request"] = {"Aggregate_Only": False}
    assert api.resolve_scope(write(book, data)).digest == implicit.digest


def test_override_omits_private_location_metadata(book: Path):
    data = read(book)
    location = {
        "Path": "policies.csv",
        "Connection": "private-connection",
        "Query": "private-query",
        "Settings": {"Password": "private-password"},
    }
    data["Cases"] = [
        {"Name": "alternative", "Overrides": {"Policy_Data": {"policies_term": location}}}
    ]
    scope = api.resolve_scope(write(book, data))
    assert "private-" not in json.dumps(scope.as_dict())


def test_technical_provisions_currency(books: Path, tmp_path: Path):
    data = read(books / "term" / "capital.json")
    data["Run_Type"] = "TechnicalProvisions"
    data["Technical_Provisions"] = {
        "Currency": "INR",
        "Basis_Version": "demo",
        "Current_Curve": "reference_forward",
    }
    path = write(tmp_path / "provisions.json", data)
    assert api.resolve_scope(path).body["currency"] == "INR"
    with pytest.raises(api.ConfigError, match="USD.*INR"):
        api.resolve_scope(write(path, data | {"Currency": "USD"}))


def first_policies(book: Path, name: str, count: int) -> Path:
    lines = book.with_name("policies.csv").read_bytes().splitlines(keepends=True)
    path = book.with_name(name)
    path.write_bytes(b"".join(lines[: count + 1]))
    return path


def swap(a: Path, b: Path) -> None:
    first, second = a.read_bytes(), b.read_bytes()
    a.write_bytes(second)
    b.write_bytes(first)


def test_each_case_is_bound_to_the_inputs_it_values(book: Path, tmp_path: Path):
    a, b = first_policies(book, "a.csv", 4), first_policies(book, "b.csv", 7)
    book.with_name("cases.csv").write_text(
        "Name,Overrides.Policy_Data.policies_term\nFirst,a.csv\nSecond,b.csv\n"
    )
    write(book, read(book) | {"Cases": {"CSV": "cases.csv"}})
    before = api.resolve_scope(book)
    assert before.body["case_inputs"]["First"]["policies"]["TERM"] == 4
    assert before.body["case_inputs"]["Second"]["policies"]["TERM"] == 7
    assert {Path(path).name for path in before.files} >= {"cases.csv", "a.csv", "b.csv"}
    assert "a.csv" not in json.dumps(before.as_dict())
    swap(a, b)
    after = api.resolve_scope(book)
    assert after.digest != before.digest
    assert api.scope_differences(before.body, after.body) == (
        "Inputs of case First changed.",
        "Inputs of case Second changed.",
    )
    with pytest.raises(api.ConfigError, match="frozen"):
        api.run(book, output=tmp_path / "out", expected_scope=before.digest)
    checks = {
        check.aspect: check
        for check in api.pair_checks(
            {"scope": before.as_dict()}, {"scope": after.as_dict()}, ["TERM"]
        )
    }
    assert checks["Policies · TERM"].status == "differs"
    assert "First" in checks["Policies · TERM"].detail


def test_a_stress_file_is_bound_to_the_inputs_it_names(book: Path):
    path = book.with_name("measurement.json")
    data = read(path)
    source = Path(data["Inputs"]["Replace"]["mortality"]["Path"])
    a, b = book.with_name("a.csv"), book.with_name("b.csv")
    a.write_bytes(source.read_bytes())
    b.write_bytes(source.read_bytes().replace(b"\n", b"\r\n"))
    stresses = book.with_name("ra.json")
    write(
        stresses,
        {
            "Cases": [
                {"Name": name, "Risk": name, "Overrides": {"Tables": {"mortality": file.name}}}
                for name, file in (("Level", a), ("Trend", b))
            ],
            "Correlation": {
                "Level": {"Level": 1, "Trend": 0.25},
                "Trend": {"Level": 0.25, "Trend": 1},
            },
            "Settings": {
                "Aggregation": "policy",
                "Cost_of_Capital_Rate": 0.06,
                "Discount_Curve": data["IFRS17"]["Current_Curve"],
            },
        },
    )
    del data["IFRS17"]["RA_Ratio"]
    data["IFRS17"] |= {"RA_Method": "cost_of_capital", "Stress_Set": stresses.name}
    before = api.resolve_scope(write(path, data))
    swap(a, b)
    assert api.resolve_scope(path).digest != before.digest
    assert not any(file.name in json.dumps(before.as_dict()) for file in (a, b, stresses))


def test_a_replacement_default_generator_keeps_its_settings(
    book: Path, monkeypatch: pytest.MonkeyPatch
):
    from avk.esg import registry
    from avk.esg.deterministic import DeterministicCurveESG

    class Scaled(DeterministicCurveESG):
        """Registered under the default name, with a setting the built-in one refuses."""

        def __init__(self, variables, settings=None, *, base=None):
            super().__init__(variables)

    data = read(book)
    data["Inputs"]["Scenarios"] = {"Source": "generator", "Generator": registry.DEFAULT}
    builtin = api.resolve_scope(write(book, data))
    monkeypatch.setitem(registry.GENERATORS, registry.DEFAULT, Scaled)
    digests = {builtin.digest}
    for factor in (1, 3):
        data["Inputs"]["Scenarios"]["Settings"] = {"Factor": factor}
        digests.add(api.resolve_scope(write(book, data)).digest)
    assert len(digests) == 3
    module = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    assert api.resolve_scope(book).body["build"]["generator"] == module


def test_own_policies_without_a_currency_are_named(book: Path):
    """Someone adds policies of their own to a list whose policies are in INR."""
    path = book.with_name("policies.csv")
    header, first, *rest = path.read_text(encoding="utf-8").splitlines()
    column = header.split(",").index("Currency")

    def own(number: str, currency: str) -> str:
        cells = first.split(",")
        cells[0], cells[column] = number, currency
        return ",".join(cells)

    def refused(*rows: str) -> str:
        path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
        with pytest.raises(api.ConfigError) as error:
            api.resolve_scope(book)
        assert "A1" not in json.dumps([item.to_dict() for item in error.value.findings])
        return str(error.value)

    total = len(rest) + 3
    message = refused(first, *rest, own("A1", ""), own("A2", " "))
    assert message == (
        f"No Currency for 2 of {total} policies: A1, A2. The others are in INR. "
        "Write the Currency of every policy."
    )
    assert "The others" not in refused(own("A1", ""))
    assert "INR and USD. Split the book" in refused(first, own("A1", "USD"))


def test_policy_column_on_term_and_case_currency_conflict(book: Path):
    import polars as pl

    data = read(book)
    path = book.with_name("policies.csv")
    frame = pl.read_csv(path).with_columns(pl.lit("GBP").alias("Currency"))
    frame.write_csv(path)
    assert api.resolve_scope(book).body["currency"] == "GBP"
    other = book.with_name("other.csv")
    frame.with_columns(pl.lit("USD").alias("Currency")).write_csv(other)
    data["Currency"] = "GBP"
    data["Cases"] = [{"Name": "other", "Overrides": {"Policy_Data": {"policies_term": other.name}}}]
    with pytest.raises(api.ConfigError, match="USD.*GBP"):
        api.resolve_scope(write(book, data))
    del data["Currency"]
    mixed = api.resolve_scope(write(book, data))
    assert mixed.body["currency"] is None
    assert mixed.body["currencies"] == {"TERM": "GBP"}
    assert mixed.body["case_inputs"]["other"]["currencies"] == {"TERM": "USD"}


def _with_books(run_file: Path) -> Path:
    """The run file in GBP with two cases on five of its policies, one of them in USD."""
    import polars as pl

    data = read(run_file)
    path = run_file.with_name("policies.csv")
    frame = pl.read_csv(path).with_columns(pl.lit("GBP").alias("Currency"))
    frame.write_csv(path)
    for name, currency in (("same", "GBP"), ("other", "USD")):
        part = frame.head(5).with_columns(pl.lit(currency).alias("Currency"))
        part.write_csv(run_file.with_name(f"{name}.csv"))
    data["Cases"] = [
        {"Name": name, "Overrides": {"Policy_Data": {"policies_term": f"{name}.csv"}}}
        for name in ("same", "other")
    ]
    return write(run_file, data)


def _changes_only_in_one_currency(path: Path) -> None:
    import polars as pl

    rows = {row["Case"]: row for row in pl.read_csv(path).to_dicts()}
    changes = [name for name in rows["Base"] if name.endswith("_CHANGE")]
    percentages = [f"{name}_PCT" for name in changes]
    assert changes and all(rows["same"][name] is not None for name in changes)
    assert all(rows["other"][name] is None for name in (*changes, *percentages))
    values = [name.removesuffix("_CHANGE") for name in changes]
    assert all(rows["other"][name] == rows["same"][name] for name in values)
    assert any(rows["other"][name] != rows["Base"][name] for name in values)


def test_a_measurement_case_in_another_currency_has_no_change(books: Path, tmp_path: Path):
    copy = Path(shutil.copytree(books / "term", tmp_path / "book"))
    path = copy / "measurement.json"
    data = read(path)
    for location in data["Inputs"]["Replace"].values():
        location["Path"] = str(Path(location["Path"]).relative_to(books / "term"))
    data |= {"Output_path": "output"}
    result = api.run(_with_books(write(path, data)), root=copy)
    _changes_only_in_one_currency(
        next(file for file in result.files if file.name == "cases_impact.csv")
    )
    assert any("other: its amounts are in USD" in note for note in result.notes)


def test_amounts_of_a_case_in_another_currency_are_not_subtracted(book: Path, tmp_path: Path):
    import polars as pl

    store = tmp_path / "store"
    job = api.submit_job(_with_books(book), store=store)
    assert job.state == "succeeded", job.error
    result = api.job_result(job.job_id, store=store)
    _changes_only_in_one_currency(result.csv("cases_impact"))
    value = "CASHFLOWS_BE_RESERVES_BE"
    notes = read(result.folder / "run_record.json")["notes"]
    assert any("other: its amounts are in USD" in note and "GBP" in note for note in notes)

    changed = api.compare_jobs(job.job_id, store=store, shock_scenario="same")
    assert changed.row("TERM", value)["Status"] == "ok" and not changed.warnings
    mixed = api.compare_jobs(job.job_id, store=store, shock_scenario="other")
    row = mixed.row("TERM", value)
    assert (row["Status"], row["Change"], row["Relative_Change"]) == ("different currency",) + (
        None,
    ) * 2
    assert row["Shock"] == changed.row("TERM", value)["Shock"]
    lives = mixed.rows.filter(pl.col("Units") == "lives")
    assert lives.height and lives["Change"].null_count() == 0
    assert mixed.warnings == (
        "TERM: the base is in GBP and the shock in USD, so no amount is subtracted",
    )


def test_observer_check_cannot_supply_run_scope(books: Path, tmp_path: Path):
    path = books / "term" / "valuation.json"
    digest = api.resolve_scope(path).digest

    def progress(state):
        if state["stage"] == "validating":
            api.check(path.with_name("capital.json"))
        elif state["stage"] == "projecting":
            raise InterruptedError

    with pytest.raises(InterruptedError):
        api.run(path, output=tmp_path, progress=progress, expected_scope=digest)
    assert read(tmp_path / "run_record.json")["scope_digest"] == digest


def test_observer_messages_stay_in_the_run_log(books: Path, tmp_path: Path):
    path = books / "term" / "valuation.json"
    logger = logging.getLogger("avk.observer")

    def progress(state):
        if state["stage"] == "projecting":
            logger.warning("observer saw projecting")
            api.resolve_scope(path.with_name("capital.json"))

    api.run(path, output=tmp_path, progress=progress)
    log = (tmp_path / "main.log").read_text(encoding="utf-8")
    assert "observer saw projecting" in log
    assert "stresses" not in log


def test_external_product_module_contributes_its_digest(
    book: Path, monkeypatch: pytest.MonkeyPatch
):
    from avk.products.registry import ProductRegistry
    from avk.products.term.factory import TermFactory

    class ExternalTerm(TermFactory):
        """A product defined outside the installed package."""

    registry = ProductRegistry()
    registry.register(ExternalTerm())
    original = api.resolve_scope(book)
    monkeypatch.setattr(ProductRegistry, "default", lambda: registry)
    external = api.resolve_scope(book)
    assert external.digest != original.digest
    module = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    assert external.body["build"]["factories"]["TERM"] == module


@pytest.mark.parametrize("product", ["PARTICIPATING", "UNIVERSAL_LIFE"])
def test_a_pin_does_not_bind_runs_derived_from_the_pinned_file(
    product: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Sensitivities and guarantee legs change the settings the pin covers, so they are run
    without it: a frozen file stays usable for them."""
    from avk.runs import guarantee_cost, par_sensitivities

    path = api.generate_demo(tmp_path / "book", product, 12)
    digest = api.resolve_scope(path).digest
    write(path, read(path) | {"Scope_Digest": digest})
    derived = []

    class Derived(Exception):
        """The configuration of the derived run has been seen."""

    def capture(config, **_):
        derived.append(config)
        raise Derived

    module = par_sensitivities if product == "PARTICIPATING" else guarantee_cost
    monkeypatch.setattr(module, "run", capture)
    with pytest.raises(Derived):
        if product == "PARTICIPATING":
            par_sensitivities.par_sensitivities(path)
        else:
            guarantee_cost.guarantee_cost(path)
    assert derived[0].scope_digest is None
    assert api.load_run_config(path).scope_digest == digest


def test_guarantee_cost_rejects_policy_changes_between_check_and_legs(tmp_path, monkeypatch):
    import polars as pl

    from avk.demo.generate import generate
    from avk.runs import guarantee_cost
    from avk.runs.check import run_factory
    from avk.runtime.errors import InputError

    file = generate(tmp_path / "book", "UNIVERSAL_LIFE", 8, 209)
    check = guarantee_cost.check

    def change_policies(*args, **kwargs):
        report = check(*args, **kwargs)
        location = report.inputs.location(run_factory(report.config).policy_table)
        policies = Path(location.path)
        pl.read_csv(policies, infer_schema_length=0).head(7).write_csv(policies)
        return report

    monkeypatch.setattr(guarantee_cost, "check", change_policies)
    output = tmp_path / "cost"
    with pytest.raises(InputError, match="Guarantee cost inputs changed"):
        guarantee_cost.guarantee_cost(file, output=output)
    assert not list(output.rglob("*aggregate_output.csv"))
