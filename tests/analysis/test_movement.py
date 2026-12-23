"""The movement between two valuations: amounts worked by hand, both ends equal to published
figures, and every line accounted for."""

import json
import math
from pathlib import Path

import numba
import polars as pl
import pytest

from avk.analysis.movement_policies import group_effects
from avk.api import ConfigError, InputError, MovementStep, explain_movement, run
from avk.cli import main
from avk.demo.generate import generate
from avk.runs.check import check
from avk.runtime.errors import OutputError

from .conftest import settings

PREMIUM = "cashflows_be_premiums_BE"
BEL = "MCEV_bel_BE"
RESERVE_PP = "cashflows_gross_reserve_pp_reserving"
IN_FORCE = "Continuing policies: in force against expected exits"
CHANGED = "Continuing policies: changed contract data"
RESTARTED = "Continuing policies: restarted at the closing date"
CLOSING_DATE = "2026-03-31"  # three months after the demo's 2025-12-31


def edit(path: Path, *expressions: pl.Expr) -> None:
    pl.read_csv(path).with_columns(*expressions).write_csv(path)


def policies(path: Path, *rows: tuple[str, str, float, int]) -> None:
    """A policy file of 20-year policies: number, start date, premium a year, instalments."""
    template = pl.read_csv(path).head(1).drop("Policy Number", "Policy Start Date")
    template = template.drop("Premium Amount", "Premium Frequency")
    columns = ["Policy Number", "Policy Start Date", "Premium Amount", "Premium Frequency"]
    pl.DataFrame(rows, schema=columns, orient="row").join(template, how="cross").with_columns(
        pl.lit(20).alias("Policy Term (Years)"), pl.lit(20).alias("Premium Payment Term")
    ).write_csv(path)


def two_dates(folder: Path, count: int) -> tuple[Path, Path]:
    """An opening and a closing run file of the same invented book and basis."""
    opening = generate(folder / "opening", "TERM", count, 209)
    closing = generate(folder / "closing", "TERM", count, 209)
    return opening, settings(closing, "valuation.json", Valuation_Date=CLOSING_DATE)


def exact_factors(run_file: Path) -> None:
    edit(
        run_file.parent / "basis" / "premium_frequency_factors.csv",
        (1 / pl.col("frequency")).alias("value"),
    )


def no_exits(run_file: Path, lapse: float = 0.0) -> None:
    """No deaths, and one annual lapse rate for every year."""
    basis = run_file.parent / "basis"
    edit(basis / "mortality.csv", pl.lit(0.0).alias("value"))
    edit(basis / "lapse_rates_term.csv", pl.lit(lapse).alias("value"))


def effects(result, measure: str) -> dict[str, float | None]:
    rows = result.walk.filter(pl.col("Measure") == measure)
    return dict(zip(rows["Step"], rows["Effect"], strict=True))


@pytest.mark.parametrize("side", ["opening", "closing"])
def test_movement_refuses_to_remove_either_runs_policy_input(tmp_path, side):
    opening, closing = two_dates(tmp_path, 2)
    folder = tmp_path / side
    source = folder / "movement_groups.csv"
    original = (folder / "policies.csv").read_bytes()
    source.write_bytes(original)
    config = opening if side == "opening" else closing
    inputs = json.loads(config.read_text())["Inputs"]
    inputs["Replace"]["policies_term"]["Path"] = str(source)
    changed = settings(config, "collision.json", Inputs=inputs)
    opening, closing = (changed, closing) if side == "opening" else (opening, changed)
    with pytest.raises(OutputError, match="movement_groups.csv.*input"):
        explain_movement(opening, closing, measures=[PREMIUM], output=folder / "basis" / "..")
    assert source.read_bytes() == original
    assert not (folder / "movement.csv").exists()


def test_movement_refuses_to_overwrite_a_run_file(tmp_path):
    opening, closing = two_dates(tmp_path, 2)
    closing = settings(closing, "movement.json")
    original = closing.read_bytes()
    with pytest.raises(OutputError, match="movement.json.*input"):
        explain_movement(opening, closing, measures=[PREMIUM], output=closing.parent)
    assert closing.read_bytes() == original
    assert not (closing.parent / "movement.csv").exists()


def test_movement_refuses_another_name_for_a_closing_table(tmp_path):
    opening, closing = two_dates(tmp_path, 2)
    table = closing.parent / "basis" / "mortality.csv"
    original = table.read_bytes()
    destination = tmp_path / "movement.csv"
    destination.hardlink_to(table)
    with pytest.raises(OutputError, match="movement.csv.*input"):
        explain_movement(opening, closing, measures=[PREMIUM], output=tmp_path)
    assert destination.samefile(table) and table.read_bytes() == original
    assert not (tmp_path / "movement.json").exists()


def test_movement_ratio_is_unavailable_with_zero_lives_in_the_walk(tmp_path, capsys):
    opening, closing = two_dates(tmp_path, 2)
    opening = settings(opening, "jan.json", Valuation_Date="2024-01-30")
    closing = settings(closing, "apr.json", Valuation_Date="2024-04-02")
    for config in (opening, closing):
        exact_factors(config)
        no_exits(config)
    policies(opening.parent / "policies.csv", ("M", "2004-03-01", 900.0, 12))
    policies(closing.parent / "policies.csv", ("N", "2024-02-29", 240.0, 12))
    output = tmp_path / "out"
    result = explain_movement(opening, closing, measures=[RESERVE_PP, PREMIUM], output=output)
    ratio, amount = result.residuals.to_dicts()
    assert result.reconciled
    assert ratio["Opening"] == ratio["Closing"] == 0
    assert ratio["Residual"] is None and ratio["Within_Rounding"] is None
    assert "denominator is zero" in ratio["Reason"]
    assert amount["Residual"] == 0 and amount["Within_Rounding"]
    assert (
        main(
            [
                "movement",
                str(opening),
                str(closing),
                "--measure",
                RESERVE_PP,
                "--output",
                str(output),
            ]
        )
        == 0
    )
    printed = capsys.readouterr().out
    assert "denominator is zero" in printed
    assert "LARGER THAN ROUNDING" not in printed


def published(run_file: Path, measure: str) -> float:
    cfg = json.loads(run_file.read_text(encoding="utf-8"))
    frame = pl.read_csv(Path(cfg["Output_path"]) / "TERM_Base_aggregate_output.csv")
    return frame.filter(pl.col("Projection_Step") == 1)[measure][0]


def test_every_policy_line_worked_by_hand(tmp_path):
    """Premiums due in January 2026 (opening) and April 2026 (closing), with no exits.

    P1 pays 1,200 a year monthly: 100 in both months; corrected at closing to 1,500: 125.
    P2 pays 900 each January: 900, then nothing.
    P3 pays 700 each April: nothing, then 700 expected; it has left.
    P4 pays 600 each April and started in April 2025, but only the closing file has it.
    P5 started in February 2026 and pays 240 a year monthly: 20.
    """
    opening, closing = two_dates(tmp_path, 3)
    for run_file in (opening, closing):
        exact_factors(run_file)
        no_exits(run_file)
    p2 = ("P2", "2025-01-01", 900.0, 1)
    policies(
        opening.parent / "policies.csv",
        ("P1", "2025-02-01", 1200.0, 12),
        p2,
        ("P3", "2024-04-01", 700.0, 1),
    )
    policies(
        closing.parent / "policies.csv",
        ("P5", "2026-02-01", 240.0, 12),
        ("P1", "2025-02-01", 1500.0, 12),
        ("P4", "2025-04-01", 600.0, 1),
        p2,
    )
    result = explain_movement(opening, closing, measures=[PREMIUM], output=tmp_path / "out")
    assert result.months == 3
    found = effects(result, PREMIUM)
    assert found == {
        "Opening value": None,
        "Expected movement over 3 months": pytest.approx(800.0 - 1000.0, rel=1e-12),
        "Policies that left": pytest.approx(-700.0, rel=1e-12),
        "New business": pytest.approx(20.0, rel=1e-12),
        "Policies added in force": pytest.approx(600.0, rel=1e-12),
        IN_FORCE: pytest.approx(0.0, abs=1e-12),
        CHANGED: pytest.approx(25.0, rel=1e-12),
        RESTARTED: pytest.approx(0.0, abs=1e-12),
        "Residual": pytest.approx(0.0, abs=1e-12),
        "Closing value": None,
    }
    rows = result.walk
    assert rows["Value_After"][0] == pytest.approx(1000.0, rel=1e-12)
    assert rows["Value_After"][-1] == pytest.approx(745.0, rel=1e-12)
    assert rows["Policies"].to_list() == [None, None, 1, 1, 1, 2, 1, 1, None, None]
    assert result.data_changes == {"Premium Amount": 1}
    table = pl.read_parquet(tmp_path / "out" / "movement_policies.parquet")
    assert dict(zip(table["Policy_Number"], table["Status"], strict=True)) == {
        "P1": "continuing",
        "P2": "continuing",
        "P3": "left",
        "P4": "added in force",
        "P5": "new business",
    }
    assert table.filter(pl.col("Data_Changed"))["Policy_Number"].to_list() == ["P1"]


def test_expected_exits_that_did_not_happen_worked_by_hand(tmp_path):
    """One policy pays 100 a month and lapses at 36% a year, spread over twelve months. After
    three months 0.64 ** (3 / 12) of a life is expected; the policy is still whole."""
    opening, closing = two_dates(tmp_path, 1)
    for run_file in (opening, closing):
        exact_factors(run_file)
        no_exits(run_file, lapse=0.36)
        policies(run_file.parent / "policies.csv", ("P1", "2025-02-01", 1200.0, 12))
    result = explain_movement(opening, closing, measures=[PREMIUM], output=tmp_path / "out")
    expected = 100 * 0.8**0.5
    found = effects(result, PREMIUM)
    assert found["Expected movement over 3 months"] == pytest.approx(expected - 100, rel=1e-12)
    assert found[IN_FORCE] == pytest.approx(100 - expected, rel=1e-12)
    assert found[RESTARTED] == pytest.approx(0.0, abs=1e-11)
    table = pl.read_parquet(tmp_path / "out" / "movement_policies.parquet")
    assert table["Expected_Lives"][0] == pytest.approx(0.8**0.5, rel=1e-12)


def _without_inflation(run_file: Path) -> None:
    value = pl.when(pl.col("parameter") == "Inflation").then(0.0).otherwise(pl.col("value"))
    edit(run_file.parent / "basis" / "product_parameters.csv", value.alias("value"))


def test_curves_and_inflation_count_again_from_the_closing_date(tmp_path):
    """With level curves and no inflation a policy's value depends only on its age, duration
    and lives, so nothing is left for this line. Either of them by itself fills it."""
    opening, closing = two_dates(tmp_path, 12)
    size = None
    for step in ("inflation", "level", "curve"):
        for run_file in (opening, closing):
            if step == "level":
                _without_inflation(run_file)
            if step == "curve":
                rate = pl.col("value") + 0.01 * (pl.col("year") == 1)
                edit(run_file.parent / "basis" / "interest_rates.csv", rate.alias("value"))
        result = explain_movement(opening, closing, measures=[BEL], output=tmp_path / step)
        found = effects(result, BEL)
        size = abs(result.walk["Value_After"][0])
        if step == "level":
            assert abs(found[RESTARTED]) < 1e-12 * size
        else:
            assert abs(found[RESTARTED]) > 1e-5 * size
        assert found[CHANGED] == 0.0 and found["Policies that left"] == 0.0
        assert result.reconciled


def test_a_reserving_measure_uses_the_reserving_lives(tmp_path):
    """Reserving lapses and deaths differ from the best estimate. With a level curve and no
    inflation, the expected exits explain the whole difference on each basis."""
    opening, closing = two_dates(tmp_path, 12)
    for run_file in (opening, closing):
        _without_inflation(run_file)
    value = "cashflows_discounted_net_cf_reserving"
    lives = "decrements_lives_so_begin_reserving"
    result = explain_movement(
        opening, closing, measures=[value, lives, BEL], output=tmp_path / "out"
    )
    table = pl.read_parquet(tmp_path / "out" / "movement_policies.parquet")
    assert not table["Expected_Lives"].equals(table["Expected_Lives_reserving"])
    assert table[f"{lives}__expected"].equals(table["Expected_Lives_reserving"])
    for measure in (value, lives, BEL):
        found = effects(result, measure)
        assert abs(found[RESTARTED]) < 1e-9 * abs(found[IN_FORCE])
    assert result.reconciled


def test_the_same_valuation_twice_has_no_movement(tmp_path):
    book = generate(tmp_path, "TERM", 12, 209)
    result = explain_movement(book, book, output=tmp_path / "out")
    assert result.months == 0
    assert set(result.walk["Effect"].drop_nulls()) == {0.0}
    assert result.residuals["Residual"].to_list() == [0.0] * 9
    assert not set(result.walk["Category"]) & {"parameter", "economic", "not reproduced"}


@pytest.fixture(scope="module")
def quarter(tmp_path_factory):
    """60 policies three months apart: five left, one new, one added in force, one corrected
    sum assured, lower lapses and higher interest. Both valuations have been run."""
    folder = tmp_path_factory.mktemp("quarter")
    opening, closing = two_dates(folder, 60)
    book = closing.parent / "policies.csv"
    frame = pl.read_csv(book).slice(5)
    corrected = pl.when(pl.col("Policy Number") == "DEMO15").then(2).otherwise(1)
    frame = frame.with_columns(pl.col("Sum Assured") * corrected)
    joined = frame.head(2).with_columns(
        pl.Series("Policy Number", ["NEW1", "ADD1"]),
        pl.Series("Policy Start Date", ["2026-02-01", "2024-02-01"]),
    )
    pl.concat([frame, joined]).write_csv(book)
    basis = closing.parent / "basis"
    edit(basis / "lapse_rates_term.csv", pl.col("value") * 0.9)
    edit(basis / "interest_rates.csv", pl.col("value") + 0.002)
    run(opening)
    run(closing)
    return opening, closing


@pytest.fixture(scope="module")
def explained(quarter, tmp_path_factory):
    return explain_movement(
        *quarter,
        interactions=True,
        group_by="Distribution Channel",
        output=tmp_path_factory.mktemp("explained"),
    )


def test_both_ends_are_the_published_figures_and_nothing_is_left_over(quarter, explained):
    opening, closing = quarter
    measures = explained.walk["Measure"].unique(maintain_order=True)
    assert len(measures) == 9 and explained.reconciled
    for measure in measures:
        rows = explained.walk.filter(pl.col("Measure") == measure)
        first, last = rows["Value_After"][0], rows["Value_After"][-1]
        assert first == published(opening, measure)
        assert last == published(closing, measure)
        # Add the lines up again, without the analysis.
        total = math.fsum(rows.filter(pl.col("Category") != "residual")["Effect"].drop_nulls())
        assert total == pytest.approx(last - first, rel=1e-9)
        assert abs(effects(explained, measure)["Residual"]) <= 1e-9 * abs(last - first)


def test_the_policy_file_adds_up_to_the_policy_lines(explained):
    table = pl.read_parquet(explained.files[1])
    counts = dict(table["Status"].value_counts().iter_rows())
    assert counts == {"left": 5, "new business": 1, "added in force": 1, "continuing": 55}
    rows = explained.walk.filter(
        (pl.col("Measure") == BEL) & (pl.col("Category") == "policies")
    ).rows_by_key("Step", named=True, unique=True)
    for status, step in (
        ("left", "Policies that left"),
        ("new business", "New business"),
        ("added in force", "Policies added in force"),
    ):
        part = table.filter(pl.col("Status") == status)[f"{BEL}__effect"]
        assert rows[step]["Effect"] == pytest.approx(part.sum(), rel=1e-12)
        assert rows[step]["Policies"] == len(part)
    held = table.filter(pl.col("Status") == "continuing")
    stayed = held[f"{BEL}__actual"] * (1 - held["Expected_Lives"])
    assert rows[IN_FORCE]["Effect"] == pytest.approx(stayed.sum(), rel=1e-12)
    others = rows[CHANGED]["Effect"] + rows[RESTARTED]["Effect"]
    assert others + stayed.sum() == pytest.approx(held[f"{BEL}__effect"].sum(), rel=1e-12)
    assert explained.data_changes == {"Sum Assured": 1}
    assert rows[CHANGED]["Policies"] == 1 and rows[RESTARTED]["Policies"] == 54


def test_a_book_ratio_has_one_policy_line(explained):
    rows = explained.walk.filter(
        (pl.col("Measure") == RESERVE_PP) & (pl.col("Category") == "policies")
    )
    assert rows["Step"].to_list() == ["Policies: all changes"]
    assert "ratio" in rows["Note"][0]


def test_one_changed_table_is_the_plain_difference_of_two_runs(quarter, tmp_path):
    """The walk's parameter step against two ordinary runs of the closing file."""
    opening, closing = quarter
    inputs = json.loads(closing.read_text(encoding="utf-8"))["Inputs"]["Replace"]
    before = json.loads(opening.read_text(encoding="utf-8"))["Inputs"]["Replace"]
    figures = []
    for number, names in enumerate(
        [("lapse_rates_term", "interest_rates"), ("interest_rates",), ()]
    ):
        replaced = {**inputs, **{name: before[name] for name in names}}
        run_file = settings(
            closing,
            f"step{number}.json",
            Inputs={"Replace": replaced},
            Output_path=str(tmp_path / str(number)),
        )
        run(run_file)
        figures.append(published(run_file, BEL))
    result = explain_movement(opening, closing, measures=[BEL], output=tmp_path / "out")
    found = effects(result, BEL)
    assert found["lapse_rates_term to the closing basis"] == figures[1] - figures[0]
    assert found["interest_rates to the closing basis"] == figures[2] - figures[1]
    steps = result.walk.filter(pl.col("Inputs").is_not_null())
    assert steps["Category"].to_list() == ["parameter", "economic"]


def test_another_order_moves_the_interaction_but_not_the_ends(quarter, explained, tmp_path):
    order = [
        MovementStep("Market", "economic", ("interest_rates",)),
        MovementStep("Lapse study", "parameter", ("lapse_rates_term",)),
    ]
    other = explain_movement(
        *quarter, measures=[BEL], steps=order, interactions=True, output=tmp_path
    )
    lines = {row["Step"]: row for row in other.walk.iter_rows(named=True)}
    default = {
        row["Step"]: row
        for row in explained.walk.filter(pl.col("Measure") == BEL).iter_rows(named=True)
    }
    lapse, interest = (
        default[f"{name} to the closing basis"] for name in ("lapse_rates_term", "interest_rates")
    )
    # The first step has no interaction; the second carries the same one in either order.
    assert lapse["Interaction"] == 0.0 == lines["Market"]["Interaction"]
    assert interest["Interaction"] == interest["Effect"] - interest["Alone"] != 0
    assert lines["Lapse study"]["Alone"] == lapse["Alone"]
    assert lines["Market"]["Alone"] == interest["Alone"]
    assert lines["Lapse study"]["Interaction"] == pytest.approx(interest["Interaction"], rel=1e-6)
    for step in ("Opening value", "Closing value"):
        assert lines[step]["Value_After"] == default[step]["Value_After"]


def test_a_changed_input_in_no_step_is_not_dropped(quarter, tmp_path):
    result = explain_movement(
        *quarter,
        measures=[BEL],
        steps=[MovementStep("Lapse study", "parameter", ("lapse_rates_term",))],
        output=tmp_path,
    )
    last = result.walk.filter(pl.col("Inputs").is_not_null()).row(-1, named=True)
    assert last["Step"] == "Unallocated inputs" and last["Inputs"] == "interest_rates"
    assert result.reconciled


def test_groups_add_up_and_small_ones_are_pooled(explained):
    table = pl.read_parquet(explained.files[1])
    groups = explained.groups
    assert groups["Policies"].sum() == table.height == 62
    assert groups[BEL].sum() == pytest.approx(table[f"{BEL}__effect"].sum(), rel=1e-9)
    pooled = group_effects(explained.files[1], [BEL], 1000)
    assert pooled["Group"].to_list() == ["Suppressed groups"] and pooled["Policies"][0] == 62


def test_a_pool_of_one_small_group_takes_the_next_smallest(tmp_path):
    """Groups of 1, 3 and 6 policies with a minimum of 2: showing 3 and 6 would give the
    single policy away by subtraction, so it is pooled with the group of 3."""
    path = tmp_path / "policies.parquet"
    frame = pl.DataFrame({"Group": ["a"] + ["b"] * 3 + ["c"] * 6, "V__effect": [5.0] + [1.0] * 9})
    frame.write_parquet(path)
    assert group_effects(path, ["V"], 2).rows() == [("c", 6, 6.0), ("Suppressed groups", 4, 8.0)]
    assert group_effects(path, ["V"], 1).rows() == [("a", 1, 5.0), ("b", 3, 3.0), ("c", 6, 6.0)]


def test_a_reported_figure_that_avk_does_not_reproduce_has_its_own_line(quarter, tmp_path):
    folders = [
        Path(json.loads(path.read_text(encoding="utf-8"))["Output_path"]) for path in quarter
    ]
    reported = tmp_path / "reported"
    reported.mkdir()
    name = "TERM_Base_aggregate_output.csv"
    pl.read_csv(folders[1] / name).with_columns(pl.col(BEL) + 100).write_csv(reported / name)
    plain = explain_movement(*quarter, measures=[BEL], output=tmp_path / "plain")
    result = explain_movement(
        *quarter,
        measures=[BEL],
        opening_published=folders[0],
        closing_published=reported,
        output=tmp_path / "out",
    )
    found = effects(result, BEL)
    assert found.pop("Opening not reproduced") == 0.0
    assert found.pop("Closing not reproduced") == pytest.approx(100, abs=1e-9)
    before = effects(plain, BEL)
    shared = set(found) & set(before) - {"Residual"}
    assert {step: found[step] for step in shared} == {step: before[step] for step in shared}
    assert result.reconciled


def test_batch_size_and_threads_change_nothing(quarter, tmp_path):
    opening, closing = quarter
    threads = numba.get_num_threads()
    seen = []
    try:
        for number, (size, count) in enumerate(((1024, 1), (8192, threads))):
            numba.set_num_threads(count)
            folder = tmp_path / str(number)
            explain_movement(
                settings(opening, f"o{number}.json", Batch_Size=size),
                settings(closing, f"c{number}.json", Batch_Size=size),
                measures=[BEL],
                group_by="Gender",
                output=folder,
            )
            names = ("movement.csv", "movement_policies.parquet", "movement_groups.csv")
            seen.append([(folder / name).read_bytes() for name in names])
    finally:
        numba.set_num_threads(threads)
    assert seen[0] == seen[1]


def test_requests_that_cannot_be_answered_are_refused(quarter, tmp_path):
    opening, closing = quarter
    out = tmp_path / "out"
    lapse = MovementStep("a", "parameter", ("lapse_rates_term",))
    for message, changes, options in (
        ("before the opening date", {"Valuation_Date": "2025-11-30"}, {}),
        ("too few to reach", {"Valuation_Date": "2056-12-31"}, {}),
        ("projection_term", {"Projection_Term": 30}, {}),
        ("more than one step", {}, {"steps": [lapse, lapse]}),
        ("no input", {}, {"steps": [MovementStep("a", "parameter", ("nothing",))]}),
        ("group by", {}, {"group_by": "Region"}),
        ("at least 1", {}, {"minimum_group": 0}),
        ("no aggregate output", {}, {"measures": ["nothing"]}),
        ("supports", {}, {"product": "CREDIT_LIFE"}),
    ):
        target = settings(closing, "refused.json", **changes) if changes else closing
        if "product" in options:
            target = generate(tmp_path / "credit", "CREDIT_LIFE", 2, 209)
            options = {"product": None}
        with pytest.raises(ConfigError, match=message):
            explain_movement(opening, target, output=out, **options)
    currency = pl.Series("Currency", ["EUR"] * 56 + ["USD"])
    book = closing.parent / "policies.csv"
    mixed = closing.parent / "mixed.csv"
    pl.read_csv(book).with_columns(currency).write_csv(mixed)
    inputs = json.loads(closing.read_text(encoding="utf-8"))["Inputs"]["Replace"]
    target = settings(
        closing,
        "refused.json",
        Inputs={"Replace": {**inputs, "policies_term": {"Path": str(mixed)}}},
    )
    with pytest.raises(InputError, match="currenc"):
        explain_movement(opening, target, output=out)
    frame = pl.read_csv(book)
    pl.concat([frame, frame.head(1)]).write_csv(mixed)
    with pytest.raises(InputError, match="(?i)duplicate"):
        explain_movement(opening, target, output=out)
    assert not out.exists() or not list(out.iterdir())  # no half-written result


def test_the_command_prints_the_walk(quarter, tmp_path, capsys):
    arguments = ["movement", *map(str, quarter), "--measure", BEL, "--interactions"]
    assert main([*arguments, "--group-by", "Gender", "--output", str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    opening, closing = (f"{published(path, BEL):,.2f}" for path in quarter)
    lines = [line.split() for line in printed.splitlines()]
    assert ["Opening", "value", opening] in lines and ["Closing", "value", closing] in lines
    assert "Sum Assured differs for 1 continuing policies" in printed
    assert "(alone" in printed and "5 policies" in printed
    record = json.loads((tmp_path / "movement.json").read_text(encoding="utf-8"))
    assert record["months"] == 3 and record["opening"]["valuation_date"] == "2025-12-31"
    assert str(tmp_path) not in json.dumps(record)  # no local path in the record
    assert {path.name for path in tmp_path.iterdir()} == {
        "movement.csv",
        "movement.json",
        "movement_groups.csv",
        "movement_policies.parquet",
    }


def test_another_identifier_column_does_not_replace_the_policy_number(tmp_path):
    """The policy number is the key even when the file starts with a policy ID, here the same
    for two policies and equal to the number of one."""
    opening, closing = two_dates(tmp_path, 3)
    for run_file, premium in ((opening, 1200.0), (closing, 1500.0)):
        exact_factors(run_file)
        no_exits(run_file)
        book = run_file.parent / "policies.csv"
        policies(book, ("P1", "2025-02-01", premium, 12), ("P2", "2025-02-01", 600.0, 12))
        frame = pl.read_csv(book)
        frame.insert_column(0, pl.Series("Policy ID", ["P1", "P1"])).write_csv(book)
    result = explain_movement(opening, closing, measures=[PREMIUM], output=tmp_path / "out")
    table = pl.read_parquet(tmp_path / "out" / "movement_policies.parquet")
    assert table["Policy_Number"].to_list() == ["P1", "P2"]
    assert table["Data_Changed"].to_list() == [True, False]
    assert effects(result, PREMIUM)[CHANGED] == pytest.approx(25.0, rel=1e-12)


def test_undefined_policy_values_are_reported(tmp_path):
    """Inflation of -100% makes the IFRS liability of every policy 0/0. The run's total skips
    them and shows zero, which must not pass as a liability of zero."""
    book = generate(tmp_path, "TERM", 6, 209)
    value = pl.when(pl.col("parameter") == "Inflation").then(-1.0).otherwise(pl.col("value"))
    edit(book.parent / "basis" / "product_parameters.csv", value.alias("value"))
    measure = "MCEV_ifrs_bel_BE"
    result = explain_movement(book, book, measures=[measure], output=tmp_path / "out")
    record = json.loads((tmp_path / "out" / "movement.json").read_text(encoding="utf-8"))
    for side in ("opening run", "closing run"):
        assert any(
            measure in note and "6 policies" in note and side in note for note in result.notes
        )
    assert record["notes"] == list(result.notes)


def test_scenario_files_with_the_same_name_and_other_rates_are_refused(tmp_path):
    """Both run files name `rates.parquet` beside them; the two files differ."""
    opening, closing = two_dates(tmp_path, 2)
    scenarios = {
        "Source": "parquet",
        "Path": "rates.parquet",
        "Settings": {"Measure": "risk_neutral"},
    }
    targets = []
    for run_file, rate in ((opening, 0.0), (closing, 0.01)):
        cfg = json.loads(run_file.read_text(encoding="utf-8"))
        checked = check(run_file)
        months = cfg["Projection_Term"] * 12
        frame = pl.DataFrame({"Scenario": [1] * months, "Month": list(range(months)), "Seed": 1})
        frame = frame.with_columns(pl.lit(rate).alias(name) for name in checked.scenarios.variables)
        frame.write_parquet(run_file.parent / "rates.parquet")
        inputs = {**cfg["Inputs"], "Scenarios": scenarios}
        targets.append(settings(run_file, "supplied.json", Inputs=inputs))
    with pytest.raises(ConfigError, match="scenario"):
        explain_movement(*targets, measures=[PREMIUM], output=tmp_path / "out")
    same = explain_movement(targets[0], targets[0], measures=[PREMIUM], output=tmp_path / "out")
    assert same.reconciled
