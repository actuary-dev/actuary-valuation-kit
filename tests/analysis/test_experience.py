"""Actual against expected on hand figures, and a proposal that changes no current basis."""

import hashlib
import json
import math
import shutil

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from avk.api import (
    assumption_set,
    experience_study,
    generate_demo,
    propose_table,
    run,
    shadow_run,
)
from avk.cli import main
from avk.runtime.errors import ConfigError, InputError, OutputError

LAPSE = {(1, 0): 0.10, (1, 1): 0.05, (2, 0): 0.0, (2, 1): 0.04}  # 0.02 at the other keys
# Exposure and events by year and channel, with sums assured of 1,000 and 5,000 in the first cell.
ROWS = [
    (1, 0, 600.0, 50, 600_000.0, 70_000.0),
    (1, 0, 400.0, 30, 2_000_000.0, 90_000.0),
    (1, 1, 100.0, 4, 100_000.0, 4_000.0),
    (2, 0, 50.0, 1, 50_000.0, 1_000.0),
    (2, 1, 200.0, 0, 200_000.0, 0.0),
]
COLUMNS = ("year", "channel", "Exposure_Years", "Events", "Exposure_Amount", "Event_Amount")


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    folder = tmp_path_factory.mktemp("experience")
    generate_demo(folder / "book", "TERM", 20, 209)
    table = folder / "book" / "basis" / "lapse_rates_term.csv"
    lines = ["year,channel,value"]
    lines += [f"{y},{c},{LAPSE.get((y, c), 0.02)}" for y in range(1, 33) for c in (0, 1)]
    table.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8", newline="")
    return folder / "book"


@pytest.fixture
def book(made, tmp_path):
    """A private copy whose run files name their inputs relative to their own folder."""
    folder = tmp_path / "book"
    shutil.copytree(made, folder)
    path = folder / "cases.json"
    settings = json.loads(path.read_text(encoding="utf-8"))
    for source in settings["Inputs"]["Replace"].values():
        source["Path"] = source["Path"].replace("\\", "/").split("/book/")[1]
    path.write_text(json.dumps(settings), encoding="utf-8")
    return folder


def _data(book, rows=ROWS, columns=COLUMNS, name="lapses.csv"):
    path = book / name
    pl.DataFrame(rows, schema=list(columns), orient="row").write_csv(path)
    return path


def _lapses(book, rows=ROWS, columns=COLUMNS, **options):
    data = _data(book, rows, columns)
    return experience_study(book / "cases.json", data, table="lapse_rates_term", **options)


def _bytes(folder):
    return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("identifier", ["Policy Number", "Claim ID"])
def test_csv_identifiers_keep_their_leading_zeros(book, identifier):
    source = book / "observations.csv"
    source.write_text(
        f"age,field,Exposure_Years,Events,Loading,{identifier}\n"
        "130,male,100,6,2,001\n130,male,100,6,2,1\n130,male,100,6,2,001\n",
        encoding="utf-8",
    )
    study = experience_study(book / "cases.json", source, table="mortality")
    assert study.total["Events"] == 18
    assert [warning.split()[0] for warning in study.warnings if "repeat" in warning] == ["1"]


def test_experience_checks_all_output_paths_before_writing(book):
    data = _data(book, name="experience_by_group.csv")
    original = data.read_bytes()
    with pytest.raises(OutputError, match="experience_by_group.csv.*input"):
        experience_study(book / "cases.json", data, table="lapse_rates_term", output=book)
    assert data.read_bytes() == original
    assert not (book / "experience_by_cell.csv").exists()


def test_a_cell_compares_with_the_table_as_a_hand_calculation_does(book):
    study = _lapses(book, group_by=["year", "channel"])
    first, second, none_expected, no_events = study.by_cell.to_dicts()
    # 600 x 0.10 + 400 x 0.10 = 100 expected against 80; sqrt(80) = 8.94427191.
    assert (first["year"], first["channel"], first["Exposure_Years"]) == (1, 0, 1000.0)
    assert first["Events"] == 80 and first["Expected_Events"] == pytest.approx(100.0)
    assert first["AE_Events"] == pytest.approx(0.8)
    assert first["AE_Lower"] == pytest.approx(0.634296271, abs=1e-9)
    assert first["AE_Upper"] == pytest.approx(0.984911729, abs=1e-9)
    assert first["Credibility"] == pytest.approx(0.303978048, abs=1e-8)
    assert first["Factor"] == pytest.approx(1 - 0.2 * 0.303978048, abs=1e-8)
    # By amount: 160,000 paid against 2,600,000 x 0.10.
    assert first["Expected_Amount"] == pytest.approx(260_000.0)
    assert first["AE_Amount"] == pytest.approx(0.615384615, abs=1e-9)
    # Four events are too few for the interval.
    assert second["Expected_Events"] == pytest.approx(5.0)
    assert second["AE_Events"] == pytest.approx(0.8)
    assert second["AE_Lower"] is None and second["AE_Upper"] is None
    assert none_expected["AE_Events"] is None and none_expected["AE_Amount"] is None
    assert (none_expected["Factor"], none_expected["Reason"]) == (1.0, "no expected events")
    assert no_events["AE_Events"] == 0.0 and no_events["Reason"] is None
    assert no_events["Factor"] == pytest.approx(1 - math.sqrt(8 / 1082.22))


def test_groups_and_the_total_add_the_cells(book):
    by_year = _lapses(book, group_by=["year"])
    assert by_year.by_group["Events"].to_list() == [84.0, 1.0]
    assert by_year.by_group["Expected_Events"].to_list() == pytest.approx([105.0, 8.0])
    factors = by_year.by_group["Factor"].to_list()
    assert factors == pytest.approx(
        [1 - 0.2 * math.sqrt(105 / 1082.22), 1 - 0.875 * math.sqrt(8 / 1082.22)]
    )
    assert by_year.by_cell["Applied_Factor"].to_list() == [factors[0]] * 2 + [factors[1]] * 2
    by_channel = _lapses(book, group_by=["channel"])
    assert by_channel.by_group["channel"].to_list() == [0, 1]
    assert by_channel.by_group["Events"].to_list() == [81.0, 4.0]
    overall = _lapses(book)
    assert overall.by_group.height == 1
    assert overall.total["AE_Events"] == pytest.approx(85 / 113)
    assert overall.by_group["Factor"][0] == overall.total["Factor"]


def test_the_order_of_the_rows_changes_nothing(book):
    rows = [(1, 0, 0.1 * n, 0, 0.1 * n, 0.0) for n in range(1, 400)] + ROWS
    forward, backward = _lapses(book, rows), _lapses(book, rows[::-1])
    assert_frame_equal(forward.by_cell, backward.by_cell, check_exact=True)


def test_full_credibility_a_minimum_and_weight_by_amount(book):
    full = _lapses(book, group_by=["year"], full_credibility=100)
    assert full.by_group["Credibility"][0] == 1.0
    assert full.by_group["Factor"][0] == pytest.approx(0.8)
    few = _lapses(book, group_by=["year"], minimum_events=5)
    assert few.by_group["Factor"][1] == 1.0
    assert few.by_group["Reason"].to_list() == [None, "fewer than 5 events"]
    # The weight of the data still comes from the number of events: 105 expected in year 1.
    amounts = _lapses(book, group_by=["year"], weight="amounts")
    credibility = math.sqrt(105 / 1082.22)
    assert amounts.by_group["Factor"][0] == pytest.approx(
        credibility * 164_000 / 265_000 + 1 - credibility
    )


def test_keys_outside_the_table_follow_the_rule_of_the_model(book):
    # Policy years clamp at both ends; ages clamp above the table only.
    study = _lapses(book, [(0, 1, 10.0, 1), (40, 1, 10.0, 1)], COLUMNS[:4])
    assert study.by_cell["year"].to_list() == [1, 32]
    assert study.by_cell["Expected_Events"].to_list() == pytest.approx([0.5, 0.2])
    assert study.by_cell["Expected_Amount"].to_list() == [None, None]


def test_deaths_are_compared_with_the_loaded_rate(book):
    basis = pl.read_csv(book / "basis" / "mortality.csv")
    rate = dict(zip(basis["age"].cast(str) + basis["field"], basis["value"], strict=True))
    columns = ("age", "field", "Exposure_Years", "Events", "Loading")
    data = _data(book, [(40, "male", 1000.0, 2, 1.5), (130, "female", 2.0, 1, 1e9)], columns)
    study = experience_study(book / "cases.json", data, table="mortality")
    assert study.by_cell["age"].to_list() == [40, 120]
    assert study.by_cell["Expected_Events"].to_list() == pytest.approx(
        [1000 * 1.5 * rate["40male"], 2.0]  # a loaded rate stops at 1, as in the model
    )
    assert any("Loading column" in note for note in study.notes)
    data = _data(book, [(40, "male", 1000.0, 2)], columns[:4])
    notes = experience_study(book / "cases.json", data, table="mortality").notes
    assert any("a loading of 1 is assumed" in note for note in notes)


@pytest.mark.parametrize(
    ("rows", "columns", "problem"),
    [
        ([(1, 0, 9.0, 1), (1, 7, 9.0, 1)], COLUMNS[:4], "data row 2: channel not in"),
        ([(1.5, 0, 9.0, 1)], COLUMNS[:4], "data row 1: year must be a whole number"),
        ([(1, 0, -1.0, 0)], COLUMNS[:4], "data row 1: Exposure_Years is negative"),
        ([(1, 0, 1.0, 1), (1, 0, 0.5, 1)], COLUMNS[:4], "data row 2: Events are above"),
        ([(1, 0, 9.0, 1), (1, 0, None, 1)], COLUMNS[:4], "data row 2: Exposure_Years is missing"),
        ([(1, 0, 9.0, 0.5)], COLUMNS[:4], "data row 1: Events must be a whole number"),
        ([(1, 0, 9.0, 1, 5.0)], COLUMNS[:5], "are given together"),
        ([(1, 0, 9.0, 0, 5.0, 1.0)], COLUMNS, "Event_Amount without Events"),
        ([(1, 0, 9.0, 1, 2.0)], (*COLUMNS[:4], "Loading"), "applies to mortality only"),
        ([(1, 0, 9.0)], COLUMNS[:3], "missing column"),
        (
            [(1, 0, 9.0, 1, 5.0, 1.0, "GBP"), (1, 0, 9.0, 1, 5.0, 1.0, "USD")],
            (*COLUMNS, "Currency"),
            "amounts are in GBP, USD",
        ),
        ([], COLUMNS[:4], "no rows"),
    ],
)
def test_a_bad_row_is_refused_with_its_place(book, rows, columns, problem):
    with pytest.raises(InputError, match=problem):
        _lapses(book, rows, columns)


def test_an_age_or_a_sex_the_model_refuses_is_refused(book):
    columns = ("age", "field", "Exposure_Years", "Events")
    for row, problem in (((-1, "male"), "age is below 0"), ((40, "m"), "field not in")):
        with pytest.raises(InputError, match=problem):
            data = _data(book, [(*row, 9.0, 1)], columns)
            experience_study(book / "cases.json", data, table="mortality")


@pytest.mark.parametrize(
    ("options", "problem"),
    [
        ({"table": "commissions_term"}, "lapse_rates_term"),
        ({"product": "SAVINGS"}, "it takes TERM"),
        ({"group_by": ["age"]}, "key columns are"),
        ({"full_credibility": 0}, "above 0"),
        ({"minimum_events": -1}, "cannot be negative"),
        ({"weight": "lives"}, "events or amounts"),
    ],
)
def test_what_the_study_does_not_do_is_refused(book, options, problem):
    options = {"table": "lapse_rates_term"} | options
    with pytest.raises(ConfigError, match=problem):
        experience_study(book / "cases.json", _data(book), **options)


def test_grouped_rows_with_more_events_than_years_only_warn(book):
    study = _lapses(book, [(1, 0, 10.0, 12)], COLUMNS[:4])
    assert study.warnings == ("1 grouped rows have more events than exposure years.",)


def test_a_policy_year_entered_twice_is_noticed_and_equal_cells_are_not(book):
    rows = [(1, 0, 1.0, 1, "7"), (1, 0, 1.0, 1, "7"), (1, 0, 1.0, 1, "8")]
    study = _lapses(book, rows, (*COLUMNS[:4], "Policy_Number"))
    assert study.total["Events"] == 3
    [warning] = study.warnings
    assert warning.startswith("1 rows repeat an earlier row in every column, Policy_Number")
    # Without an identifier, equal rows are simply two policies alike.
    assert _lapses(book, [row[:4] for row in rows], COLUMNS[:4]).warnings == ()


def test_a_proposal_changes_only_the_values_and_no_input(book, tmp_path):
    before = _bytes(book)
    study = _lapses(book, group_by=["year"], output=tmp_path / "study")
    before[book / "lapses.csv"] = (book / "lapses.csv").read_bytes()
    proposal = propose_table(study, tmp_path / "study")
    current = (book / "basis" / "lapse_rates_term.csv").read_bytes().split(b"\r\n")
    proposed = proposal.path.read_bytes().split(b"\r\n")
    first, second = study.by_group["Factor"].to_list()
    assert float(proposed[1].split(b",")[2]) == 0.10 * first
    assert float(proposed[4].split(b",")[2]) == 0.04 * second
    assert [line.rsplit(b",", 1)[0] for line in proposed] == [
        line.rsplit(b",", 1)[0] for line in current
    ]
    assert proposed[5:] == current[5:]  # years without data keep their text
    assert _bytes(book) == before
    record = json.loads(proposal.record.read_text(encoding="utf-8"))
    assert record["status"] == proposal.status == "proposed"
    digest = hashlib.sha256(before[book / "basis" / "lapse_rates_term.csv"]).hexdigest()
    assert record["current_sha256"] == proposal.current_sha256 == digest
    assert record["proposed_sha256"] == hashlib.sha256(proposal.path.read_bytes()).hexdigest()
    assert record["experience_sha256"] == hashlib.sha256(before[book / "lapses.csv"]).hexdigest()
    assert [row["Factor"] for row in record["factors"]] == [first, second]


def test_a_rate_is_held_at_one_and_listed(book, tmp_path):
    columns = ("age", "field", "Exposure_Years", "Events")
    data = _data(book, [(119, "male", 100.0, 100), (119, "female", 100.0, 100)], columns)
    study = experience_study(
        book / "cases.json", data, table="mortality", group_by=["field"], full_credibility=1
    )
    proposal = propose_table(study, tmp_path / "study")
    current = pl.read_csv(book / "basis" / "mortality.csv")
    factor = dict(study.by_group.select("field", "Factor").iter_rows())
    raised = current["value"] * pl.Series([factor.get(name, 1.0) for name in current["field"]])
    capped = current.filter(raised > 1).select("age", "field").rows()
    assert capped and [(cell["age"], cell["field"]) for cell in proposal.capped] == capped
    assert pl.read_csv(proposal.path)["value"].max() == 1.0
    assert json.loads(proposal.record.read_text())["capped_cells"] == len(capped)


def test_nothing_is_written_over_an_input_or_another_study(book, tmp_path):
    study = _lapses(book, group_by=["year"])
    inside = book / "basis"
    target = inside / "lapse_rates_term_proposed.csv"
    path = book / "cases.json"
    settings = json.loads(path.read_text(encoding="utf-8"))
    shutil.copy(inside / "lapse_rates_term.csv", target)
    settings["Inputs"]["Replace"]["lapse_rates_term"]["Path"] = f"basis/{target.name}"
    path.write_text(json.dumps(settings), encoding="utf-8")
    with pytest.raises(OutputError, match="is an input"):
        propose_table(_lapses(book, group_by=["year"]), inside)
    propose_table(study, tmp_path / "study")
    propose_table(study, tmp_path / "study")  # the same proposal again
    with pytest.raises(OutputError, match="another study"):
        propose_table(_lapses(book), tmp_path / "study")


def test_a_table_changed_after_the_study_is_not_proposed(book, tmp_path):
    study = _lapses(book)
    table = book / "basis" / "lapse_rates_term.csv"
    table.write_text(table.read_text().replace("0.05", "0.06"))
    with pytest.raises(ConfigError, match="has changed since the study"):
        propose_table(study, tmp_path / "study")


def test_the_shadow_run_differs_from_the_base_by_the_table_alone(book, tmp_path):
    before = _bytes(book)
    study = _lapses(book, group_by=["year"], full_credibility=1, output=tmp_path / "study")
    before[book / "lapses.csv"] = (book / "lapses.csv").read_bytes()
    proposal = propose_table(study, tmp_path / "study")
    shadow = shadow_run(book / "cases.json", proposal, tmp_path / "study")
    assert not (tmp_path / "study" / "shadow_output").exists()  # checked, not run
    run(shadow)
    assert _bytes(book) == before
    # The same table multiplied by hand and valued as a base.
    own = tmp_path / "own"
    shutil.copytree(book, own)
    table = own / "basis" / "lapse_rates_term.csv"
    factor = dict(study.by_group.select("year", "Factor").iter_rows())
    pl.read_csv(table).with_columns(
        value=pl.col("value") * pl.col("year").replace_strict(factor, default=1.0)
    ).write_csv(table)
    settings = json.loads((own / "cases.json").read_text(encoding="utf-8"))
    del settings["Cases"]
    settings["Output_path"] = str(own / "output")
    (own / "own.json").write_text(json.dumps(settings), encoding="utf-8")
    run(own / "own.json")
    results = tmp_path / "study" / "shadow_output"
    case = next(results.rglob("TERM_*Proposed*basis*aggregate_output.csv"))
    base = next(results.rglob("TERM_Base_aggregate_output.csv"))
    expected = next((own / "output").rglob("TERM_Base_aggregate_output.csv"))
    assert_frame_equal(
        pl.read_csv(case, infer_schema_length=None),
        pl.read_csv(expected, infer_schema_length=None),
        check_exact=True,
    )
    assert case.read_bytes() != base.read_bytes()
    assert json.loads(proposal.record.read_text())["status"] == "proposed"
    assert not list(tmp_path.rglob("*approval*"))
    # The base set is what an approval of this run file would cover, not the proposed table.
    assert proposal.sha256 not in json.dumps(assumption_set(shadow).as_dict())


def test_a_shadow_run_needs_the_table_the_study_used(book, tmp_path):
    proposal = propose_table(_lapses(book), tmp_path / "study")
    with pytest.raises(ConfigError, match="Valuation or Sensitivities"):
        shadow_run(book / "capital.json", proposal, tmp_path / "study")
    table = book / "basis" / "lapse_rates_term.csv"
    table.write_text(table.read_text().replace("0.05", "0.06"))
    with pytest.raises(ConfigError, match="is not the table of the proposal"):
        shadow_run(book / "cases.json", proposal, tmp_path / "study")
    assert not (tmp_path / "study" / "shadow_run.json").exists()
    proposal.path.write_text(proposal.path.read_text() + "33,0,0.5\n")
    with pytest.raises(ConfigError, match="has changed since it was proposed"):
        shadow_run(book / "cases.json", proposal, tmp_path / "study")


def test_a_parquet_table_and_study_work_alike(book, tmp_path):
    table = book / "basis" / "lapse_rates_term.csv"
    pl.read_csv(table).write_parquet(table.with_suffix(".parquet"))
    path = book / "cases.json"
    settings = json.loads(path.read_text(encoding="utf-8"))
    source = settings["Inputs"]["Replace"]["lapse_rates_term"]
    source |= {"Source": "parquet", "Path": "basis/lapse_rates_term.parquet"}
    path.write_text(json.dumps(settings), encoding="utf-8")
    data = book / "lapses.parquet"
    pl.read_csv(_data(book)).write_parquet(data)
    study = experience_study(path, data, table="lapse_rates_term", group_by=["year"])
    proposal = propose_table(study, tmp_path / "study")
    values = pl.read_parquet(proposal.path)["value"]
    assert values[0] == 0.10 * study.by_group["Factor"][0]
    assert shadow_run(path, proposal, tmp_path / "study").exists()


@pytest.mark.parametrize("kind", [pl.String, pl.Decimal(10, 6)])
def test_a_table_with_its_rates_as_text_or_decimals_can_be_proposed(book, tmp_path, kind):
    table = book / "basis" / "lapse_rates_term.csv"
    frame = pl.read_csv(table).with_columns(pl.col("value").cast(kind))
    frame.write_parquet(table.with_suffix(".parquet"))
    settings = json.loads((book / "cases.json").read_text(encoding="utf-8"))
    source = settings["Inputs"]["Replace"]["lapse_rates_term"]
    source |= {"Source": "parquet", "Path": "basis/lapse_rates_term.parquet"}
    (book / "cases.json").write_text(json.dumps(settings), encoding="utf-8")
    study = _lapses(book, group_by=["year"])
    new = pl.read_parquet(propose_table(study, tmp_path / "study").path)
    assert new["value"][0] == pytest.approx(0.10 * study.by_group["Factor"][0])


@pytest.mark.parametrize("kind", [pl.String, pl.Float64])
def test_a_table_with_its_keys_as_text_or_decimals_gets_the_same_factors(book, tmp_path, kind):
    """The factors were not found under a text key, and the proposal kept every rate."""
    table = book / "basis" / "lapse_rates_term.csv"
    frame = pl.read_csv(table).with_columns(pl.col("year", "channel").cast(kind))
    frame.write_parquet(table.with_suffix(".parquet"))
    settings = json.loads((book / "cases.json").read_text(encoding="utf-8"))
    source = settings["Inputs"]["Replace"]["lapse_rates_term"]
    source |= {"Source": "parquet", "Path": "basis/lapse_rates_term.parquet"}
    (book / "cases.json").write_text(json.dumps(settings), encoding="utf-8")
    study = _lapses(book, group_by=["year"])
    new = pl.read_parquet(propose_table(study, tmp_path / "study").path)
    factors = dict(study.by_group.select("year", "Factor").iter_rows())
    assert min(factors.values()) < 1
    years = frame["year"].cast(pl.Int64)
    wanted = frame["value"] * years.replace_strict(factors, default=1.0)
    assert new["value"].to_list() == pytest.approx(wanted.to_list())


def test_the_command_proposes_and_names_the_next_steps(book, tmp_path, capsys):
    rows = [(*row, "P-000123") for row in ROWS]
    data = _data(book, rows, (*COLUMNS, "Policy_Number"))
    command = ["experience", str(book / "cases.json"), str(data), "--table", "lapse_rates_term"]
    folder = tmp_path / "study"
    options = ["--group-by", "year", "--output", str(folder), "--propose"]
    assert main([*command, *options]) == 0
    text = capsys.readouterr().out
    assert "proposed, not approved" in text and "avk run" in text and "avk approvals" in text
    assert "Columns not used: Policy_Number." in text
    for path in folder.iterdir():
        content = path.read_text(encoding="utf-8")
        assert "P-000123" not in content
        if path.name != "shadow_run.json":
            assert str(tmp_path) not in content and tmp_path.as_posix() not in content
            assert "\\\\" not in content
    assert main([*command, "--propose"]) != 0
    assert "--output" in capsys.readouterr().err
