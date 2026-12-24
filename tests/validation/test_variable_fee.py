"""The variable fee roll-forward of unit-linked and participating business, group by group.

The measurement of each policy has its own independent calculators in the product tests. Here the
movements between two dates are worked out again from those policy results.
"""

import json
from pathlib import Path

import polars as pl

from avk.api import check, run
from avk.demo.generate import generate

from . import gmm
from .book import agree

GROUP = ("portfolio", "cohort", "profitability")


def rolling_book(folder: Path, code: str) -> Path:
    path = generate(folder, code, 120, 41).with_name("rollforward.json")
    config = json.loads(path.read_text())
    entry = config["Inputs"]["Replace"]["policies_ul"]["Path"]
    policies = pl.read_csv(entry)
    opening = pl.read_csv(config["IFRS17"]["Roll_Forward"]["Opening"]["Policy_Data"]["policies_ul"])
    # Every ninth policy of the opening book has left by the closing date.
    gone = opening["Policy Number"].gather_every(9).implode()
    policies.filter(~pl.col("Policy Number").is_in(gone)).write_csv(entry)
    funds = config["Inputs"]["Replace"]["policy_funds_ul"]["Path"]
    pl.read_csv(funds).filter(~pl.col("Policy Number").is_in(gone)).write_csv(funds)
    # A group in loss, whose loss the period can reverse.
    balances = pl.read_csv(folder / "balances.csv").with_row_index()
    loss = pl.col("index") % 3 == 0
    balances.with_columns(
        csm=pl.when(loss).then(0.0).otherwise("csm"),
        loss_component=pl.when(loss).then(pl.lit(2500.0)).otherwise("loss_component"),
    ).drop("index").write_csv(folder / "balances.csv")
    return path


def test_unit_linked_groups_move_as_the_policies_say(tmp_path):
    path = rolling_book(tmp_path, "UNIT_LINKED")
    report = check(path)
    rates = report.case_reports["Opening"].scenarios.variables["reference_forward"][0]
    months = report.measurement.reporting_months
    files = run(path).files

    def policies(case: str) -> list[dict]:
        file = next(
            f
            for f in files
            if f.name == "UNIT_LINKED_IFRS17_policy_output.csv" and f.parent.name == case
        )
        return pl.read_csv(file).filter("RECOGNISED").rows(named=True)

    groups: dict[tuple, gmm.Group] = {}
    for row in pl.read_csv(tmp_path / "balances.csv").rows(named=True):
        balances = gmm.Balances(*(row[n] for n in gmm.NAMES))
        key = tuple(str(row[n]) for n in GROUP)
        groups[key] = gmm.Group(balances, list(rates[1 : months + 1]))
    was, before, after = policies("Opening"), policies("Prior assumptions"), policies(path.stem)
    held, stayed = {r["Policy_Number"] for r in was}, {r["Policy_Number"] for r in after}
    assert held - stayed and stayed - held, "the book needs leavers and new business"

    def group(row: dict) -> gmm.Group:
        key = tuple(str(row[n]) for n in GROUP)
        return groups.setdefault(key, gmm.Group(gmm.Balances(), had_policies=False))

    def fee(row: dict, prefix: str = "") -> float:
        """The fulfilment value without the duty to pay the funds: it moves with the funds."""
        bel, ra, items = (f"{prefix}{n}" for n in ("BEL_LOCKED", "RA_LOCKED", "UNDERLYING_ITEMS"))
        return row[bel] + row[ra] - row[items]

    for row in was:
        g = group(row)
        g.expected = g.expected[0] + fee(row, "EXPECTED_"), 0.0
        kind = "SURVIVOR" if row["Policy_Number"] in stayed else "LEAVER"
        g.provided_cover += row[f"{kind}_COVERAGE_UNITS"]
        g.released += row["RELEASED_OUTFLOWS"]
    for row in before:
        g = group(row)
        g.before = g.before[0] + fee(row), 0.0
        if row["Policy_Number"] in held:
            g.actual = g.actual[0] + fee(row), 0.0
        if row["RECOGNISED_NEW_BUSINESS"]:
            g.new += gmm.Balances(row["CSM_AT_RECOGNITION"], row["LOSS_COMPONENT"])
            g.new_interest += gmm.Balances(row["CSM_INTEREST"], row["NB_LOSS_INTEREST"])
            g.provided_cover += row["NB_COVERAGE_UNITS"]
            g.released += row["NB_RELEASED_OUTFLOWS"]
    for row in after:
        g = group(row)
        g.after = g.after[0] + fee(row), 0.0
        g.future_cover += row["PV_COVERAGE_UNITS"]
        spent = row["BEL_LOCKED"] + row["PV_PREMIUMS"] - row["PV_ACQUISITION"]
        g.future_outflows += spent + row["RA_LOCKED"]
    rows = []
    for key, g in groups.items():
        row = dict(zip(GROUP, key, strict=True))
        for step, amounts in gmm.roll(g).items():
            row |= {f"{n}_{step}".upper(): getattr(amounts, n) for n in gmm.NAMES}
        rows.append(row)
    file = next(f for f in files if f.name == "IFRS17_rollforward.csv")
    actual = pl.read_csv(file).with_columns(pl.col(GROUP).cast(pl.String))
    assert actual.height == len(rows)
    agree(tmp_path, actual, pl.DataFrame(rows), GROUP)
