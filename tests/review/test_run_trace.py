"""Tracing an amount of a finished run to its formula, components, tables and policies."""

import json
import math
import shutil
from pathlib import Path

import polars as pl
import pytest

from avk.api import ComparisonError, InputError, run, trace_run
from avk.demo.generate import generate
from avk.products.registry import ProductRegistry
from avk.runs.operator.dictionary import product_entries, signed_terms

FLOW = "CASHFLOWS_NET_CASHFLOWS_RESERVING"
RESERVE = "CASHFLOWS_NET_RESERVE_PP_RESERVING"
MONTHS = "TERM_Base_output.csv"


@pytest.fixture(scope="module")
def detailed(tmp_path_factory):
    """Twelve Term policies with policy-month output and a case with its own lapse table."""
    root = tmp_path_factory.mktemp("trace")
    path = generate(root, "TERM", 12, 3)
    settings = json.loads(path.read_text())
    settings |= {"Output_seriatim_cf_flag": 1, "Projection_Term": 2}
    table = Path(settings["Inputs"]["Replace"]["lapse_rates_term"]["Path"])
    other = root / "other lapses.csv"
    pl.read_csv(table).with_columns(pl.col("value") * 1.2).write_csv(other)
    override = {"Tables": {"lapse_rates_term": str(other)}}
    settings["Cases"] = [{"Name": "more lapses", "Overrides": override}]
    path.write_text(json.dumps(settings))
    return run(path).files[0].parent


@pytest.fixture
def changed(detailed, tmp_path):
    """A copy of the run whose policy-month rows a test may alter."""

    def make(alter):
        folder = Path(shutil.copytree(detailed, tmp_path / "copy"))
        months = pl.read_csv(folder / MONTHS, infer_schema=False)
        alter(months).write_csv(folder / MONTHS)
        return folder

    return make


def _amount(folder, measure, step=1, name="TERM_Base_aggregate_output.csv"):
    frame = pl.read_csv(folder / name, infer_schema_length=None)
    return frame.filter(Projection_Step=step)[measure].item()


def test_a_flow_is_explained_by_its_columns_and_by_its_policies(detailed):
    found = trace_run(detailed, product="TERM", measure=FLOW, top=1)
    assert (found.step, found.case, found.file) == (1, "Base", "TERM_Base_aggregate_output.csv")
    assert found.amount == _amount(detailed, FLOW)
    assert found.formula == "net_cashflows@reserving"
    # The formula adds ports such as `premium_income`; the terms are the columns behind them.
    signs = {term.output: term.sign for term in found.terms}
    assert signs["CASHFLOWS_PREMIUMS_RESERVING"] == -1
    assert signs["CASHFLOWS_DEATH_BENEFITS_RESERVING"] == 1
    assert signs["CASHFLOWS_INITIAL_EXPENSE_RESERVING"] == 1
    assert found.terms_sum == pytest.approx(found.amount, rel=1e-12)
    assert found.terms_gap == pytest.approx(0, abs=1e-9)

    evidence = found.evidence
    assert (evidence.file, evidence.policies, evidence.missing) == (MONTHS, 12, 0)
    assert evidence.total == pytest.approx(found.amount, rel=1e-12)
    assert evidence.unresolved == pytest.approx(0, abs=1e-9)
    [row] = evidence.rows
    # What the other eleven policies add is known; it is not an unresolved difference.
    assert evidence.other == pytest.approx(evidence.total - row[FLOW])
    assert abs(evidence.other) > 1
    assert sum(sign * row[name] for name, sign in signs.items()) == pytest.approx(row[FLOW])


def test_the_largest_policies_come_first(detailed):
    rows = trace_run(detailed, product="TERM", measure=FLOW, top=12).evidence.rows
    sizes = [abs(row[FLOW]) for row in rows]
    assert len(sizes) == 12 and sizes == sorted(sizes, reverse=True)


def test_a_removed_policy_is_unresolved(changed):
    lost = {}

    def remove(months):
        at_step = months.filter(pl.col("Projection_Step") == "1")
        lost["amount"] = float(at_step[FLOW][0])
        first = pl.col("Policy_Number") == at_step["Policy_Number"][0]
        return months.filter(~first)

    found = trace_run(changed(remove), product="TERM", measure=FLOW)
    assert found.evidence.policies == 11
    assert found.evidence.unresolved == pytest.approx(lost["amount"])
    assert found.evidence.other == pytest.approx(
        found.evidence.total - math.fsum(row[FLOW] for row in found.evidence.rows)
    )
    assert found.terms_gap == pytest.approx(0, abs=1e-9)  # the book-level columns still agree


def test_a_changed_amount_is_unresolved_and_a_blank_one_is_missing(changed):
    def alter(months):
        first = pl.col("Policy_Number") == months["Policy_Number"][0]
        last = pl.col("Policy_Number") == months["Policy_Number"][-1]
        raised = (pl.col(FLOW).cast(pl.Float64) + 100).cast(pl.String)
        return months.with_columns(pl.when(first).then(raised).otherwise(FLOW).alias(FLOW)).select(
            pl.when(last).then(pl.lit("")).otherwise(FLOW).alias(FLOW),
            pl.exclude(FLOW),
        )

    folder = changed(alter)
    blank = pl.read_csv(folder / MONTHS, infer_schema=False).filter(Projection_Step="1")
    evidence = trace_run(folder, product="TERM", measure=FLOW, top=12).evidence
    assert evidence.missing == 1
    assert evidence.rows[-1][FLOW] is None and len(evidence.rows) == blank.height
    assert evidence.total == pytest.approx(math.fsum(float(v) for v in blank[FLOW] if v))
    assert evidence.unresolved == pytest.approx(_amount(folder, FLOW) - evidence.total)


def test_policies_missing_from_the_file_are_noticed_without_a_difference(changed):
    """Without the policies that add nothing, the sum still agrees."""
    month = {"measure": "decrements_maturities_reserving", "product": "TERM"}
    folder = changed(lambda months: months.filter(pl.col("Policy_Number") != "DEMO0"))
    found = trace_run(folder, **month)
    assert found.evidence.unresolved == 0
    assert any("holds 11 policies at this step, but the run valued 12" in n for n in found.notes)


def test_the_file_named_is_the_file_read(changed):
    folder = changed(lambda months: months)
    for name in (MONTHS, "TERM_Base_aggregate_output.csv"):
        path = folder / name
        text = {"Policy_Number": pl.String}
        frame = pl.read_csv(
            path, infer_schema_length=None, schema_overrides=text if name == MONTHS else {}
        )
        frame.with_columns(pl.col(FLOW) + 1.0).write_parquet(path.with_suffix(".parquet"))
    # The run did not write these Parquet files, and its record says so.
    found = trace_run(folder, product="TERM", measure=FLOW)
    assert found.file == "TERM_Base_aggregate_output.csv" and found.amount == _amount(folder, FLOW)
    record = json.loads((folder / "run_record.json").read_text(encoding="utf-8"))
    del record["outputs"]
    (folder / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    found = trace_run(folder, product="TERM", measure=FLOW)
    assert found.file == "TERM_Base_aggregate_output.parquet"
    assert found.evidence.file == "TERM_Base_output.parquet"
    assert found.amount == _amount(folder, FLOW) + 1.0


@pytest.mark.parametrize("column", ["Projection_Step", "Policy_Number"])
def test_a_file_without_its_key_column_is_named(changed, column):
    folder = changed(lambda months: months.drop(column))
    with pytest.raises(ComparisonError, match=f"{MONTHS} has no column {column}"):
        trace_run(folder, product="TERM", measure=FLOW)


def test_a_run_of_another_engine_build_says_so(changed):
    folder = changed(lambda months: months)
    assert not any("another build" in n for n in _notes(folder))
    record = json.loads((folder / "run_record.json").read_text(encoding="utf-8"))
    record["build"]["build_id"] = "0.0.1+old"
    (folder / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    assert any("used another build (0.0.1+old)" in n for n in _notes(folder))


def _notes(folder):
    return trace_run(folder, product="TERM", measure=FLOW).notes


def test_a_condition_on_the_policy_is_not_dropped_from_a_sum():
    """The payments end at the guarantee date of each policy, so the other columns do not
    add up to this one."""
    factory = ProductRegistry.default().for_code("IMMEDIATE_ANNUITY")
    label = {
        e.Output: e.Source if e.Basis is None else f"{e.Source}@{e.Basis}"
        for e in product_entries(factory)
        if e.Summable
    }

    def terms(output):
        others = set(label.values()) - {label[output]}
        return signed_terms(factory, *label[output].split("@"), others)

    assert terms("DECREMENTS_GUARANTEE_END_RESERVING") is None
    assert terms("DECREMENTS_CONTRACT_EXITS_RESERVING")  # no condition on the policy


def test_a_per_policy_amount_has_no_policy_total(detailed):
    found = trace_run(detailed, product="TERM", measure=RESERVE)
    assert found.evidence.total is found.evidence.unresolved is found.evidence.other is None
    assert found.terms == () and found.terms_gap is None
    assert any("do not add up to the book amount" in note for note in found.notes)
    by_name = {part.name: part for part in found.components}
    part = by_name["discounted_cf_with_reins@reserving"]
    assert part.output == "CASHFLOWS_DISCOUNTED_CF_WITH_REINS_RESERVING"
    assert part.amount == _amount(detailed, part.output)


def test_a_column_read_in_another_month_says_so(detailed):
    found = trace_run(detailed, product="TERM", measure="MCEV_BEL_BE", step=3)
    steps = {part.name: part.step for part in found.components}
    assert steps["pv_mcev_net_cf"] == 4
    assert found.terms == ()  # a present value is no sum of this month's columns


def test_a_case_uses_its_own_file_and_table(detailed):
    base = trace_run(detailed, product="TERM", measure=FLOW)
    case = trace_run(detailed, product="TERM", measure=FLOW, case="more lapses", step=13)
    assert case.file == "TERM_more lapses_aggregate_output.csv"
    name = "more lapses/TERM_more lapses_aggregate_output.csv"
    assert case.amount == _amount(detailed, FLOW, 13, name)
    assert case.evidence.unresolved == pytest.approx(0, abs=1e-9)
    tables = [{t["name"]: t["sha256"] for t in found.tables} for found in (base, case)]
    differ = {name for name in tables[0] if tables[0][name] != tables[1][name]}
    assert differ == {"lapse_rates_term"}
    assert all(len(value) == 64 for found in tables for value in found.values())


def test_no_local_path_leaves_the_trace(detailed):
    text = json.dumps(trace_run(detailed, product="TERM", measure=FLOW).as_dict())
    assert detailed.parent.parent.name not in text and ":\\\\" not in text


def test_the_replica_names_the_policies_shown(detailed):
    found = trace_run(detailed, product="TERM", measure=FLOW)
    assert found.replica["run_file"].endswith(".json")
    shown = [row["Policy_Number"] for row in found.evidence.rows]
    assert found.replica["policies"] == shown[:5]


def test_aggregate_visibility_shows_no_policy(detailed):
    found = trace_run(detailed, product="TERM", measure=FLOW, visibility="aggregate")
    assert found.evidence.rows == () and found.evidence.other is None
    assert found.evidence.unresolved == pytest.approx(0, abs=1e-9)
    assert found.replica["policies"] == []


def _written(written_run, **changes):
    aggregate = {"Projection_Step": [0, 1], FLOW: [0.0, 30.0], "MCEV_BEL_BE": [6.0, 5.0]}
    policies = {"Policy_Number": ["007", "7"], "MCEV_BEL_BE": [4.0, 1.5]}
    return written_run("run", aggregate | changes, policies)


def test_the_per_policy_file_serves_only_the_step_it_holds(written_run):
    folder = _written(written_run)
    found = trace_run(folder, product="TERM", measure="MCEV_BEL_BE", step=0)
    assert [row["Policy_Number"] for row in found.evidence.rows] == ["007", "7"]
    assert (found.evidence.total, found.evidence.unresolved) == (5.5, 0.5)
    one = trace_run(folder, product="TERM", measure="MCEV_BEL_BE", step=0, policy="7")
    assert [row["Policy_Number"] for row in one.evidence.rows] == ["7"]
    assert (one.evidence.other, one.evidence.unresolved) == (4.0, 0.5)

    later = trace_run(folder, product="TERM", measure="MCEV_BEL_BE")
    assert later.evidence is None
    assert any("at step 0. Trace step 0" in note for note in later.notes)
    flow = trace_run(folder, product="TERM", measure=FLOW)
    assert flow.evidence is None and any("No policy evidence" in note for note in flow.notes)
    # The columns of the sum are not in this file, so no sum is claimed.
    assert flow.terms == () and flow.terms_sum is None


def test_several_paths_need_a_choice(written_run):
    aggregate = {
        "Scenario": ["01", "01", "02", "02"],
        "Projection_Step": [0, 1, 0, 1],
        FLOW: [0.0, 10.0, 0.0, 20.0],
    }
    folder = written_run("run", aggregate)
    with pytest.raises(ComparisonError, match="2 economic paths. Choose one to trace: 01, 02"):
        trace_run(folder, product="TERM", measure=FLOW)
    found = trace_run(folder, product="TERM", measure=FLOW, path="02")
    assert (found.path, found.amount) == ("02", 20.0)
    with pytest.raises(ComparisonError, match="no economic path '2'"):
        trace_run(folder, product="TERM", measure=FLOW, path="2")


def test_an_undefined_amount_stays_blank(written_run):
    found = trace_run(_written(written_run, **{FLOW: [0.0, None]}), product="TERM", measure=FLOW)
    assert found.amount is None and "left this amount blank" in found.notes[0]


@pytest.mark.parametrize(
    ("asked", "message"),
    [
        ({"product": "CREDIT_LIFE"}, "no CREDIT_LIFE; it values TERM"),
        ({"case": "up"}, "no case 'up'; it has Base"),
        ({"measure": "bel"}, "TERM has no output BEL"),
        ({"measure": "Projection_Step"}, "no output Projection_Step"),
        ({"step": 9}, "Step 9 is outside the projection; its last step is 1"),
        ({"path": "01"}, "a single economic path"),
        ({"visibility": "all"}, "Unknown visibility"),
        ({"top": 0}, "at least one policy"),
        ({"policy": "7", "visibility": "aggregate"}, "not shown at aggregate visibility"),
        ({"measure": "MCEV_BEL_BE", "step": 0, "policy": "A-99"}, "no such policy"),
    ],
)
def test_refusals_name_the_problem(written_run, asked, message):
    with pytest.raises(ComparisonError, match=message) as caught:
        trace_run(_written(written_run), **({"product": "TERM", "measure": FLOW} | asked))
    assert "A-99" not in str(caught.value)


def test_only_a_completed_run_with_a_record_is_traced(written_run, tmp_path):
    failed = written_run("failed", {"Projection_Step": [1], FLOW: [1.0]}, status="failed")
    with pytest.raises(InputError, match="did not complete"):
        trace_run(failed, product="TERM", measure=FLOW)
    with pytest.raises(InputError, match="no run record"):
        trace_run(tmp_path, product="TERM", measure=FLOW)


def test_an_amount_is_in_the_currency_of_its_product_and_case(changed):
    """A run whose books are in two currencies records no single one."""
    folder = changed(lambda months: months)
    path = folder / "run_record.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["currency"] = None
    record["scope"]["currency"] = None
    record["scope"]["currencies"] = {"TERM": "INR", "PARTICIPATING": "GBP"}
    record["scope"]["case_inputs"] = {
        "more lapses": {"inputs": {}, "policies": {}, "currencies": {"TERM": "USD"}}
    }
    path.write_text(json.dumps(record), encoding="utf-8")
    asked = {"product": "TERM", "measure": FLOW, "step": 1}
    assert trace_run(folder, **asked).currency == "INR"
    assert trace_run(folder, **asked, case="more lapses").currency == "USD"
