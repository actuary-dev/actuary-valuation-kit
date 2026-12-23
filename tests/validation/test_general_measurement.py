"""IFRS 17 general measurement against the independent calculator, for its five products."""

from pathlib import Path

import polars as pl
import pytest

from avk.api import run

from . import gmm
from .book import CLOSING, CODES, MONTHS, OPENING, RA, RI_RA, Book, agree, month_number

FLOWS = {
    "premiums": "premiums",
    "claims": "claims",
    "acquisition": "acquisition",
    "maintenance": "maintenance",
    "claim_expense": "claim_expense",
    "coverage": "coverage_units",
    "ri_premiums": "ri_premiums",
    "ri_recoveries": "ri_recoveries",
}
SHARED = {
    "claims": "pv_claims",
    "premiums": "pv_premiums",
    "acquisition": "pv_acquisition",
    "maintenance": "pv_maintenance",
    "recoveries": "pv_recoveries",
    "coverage": "pv_coverage_units",
}
MARGINS = {
    "csm": "CSM_AT_RECOGNITION",
    "loss_component": "LOSS_COMPONENT",
    "ri_csm": "RI_CSM_AT_RECOGNITION",
    "loss_recovery_component": "LOSS_RECOVERY_COMPONENT",
}
AT = (0, 1, 7, 60, 200)
KEYS = ("Policy_Number", "Projection_Step")


@pytest.fixture(scope="module", params=CODES)
def measured(request, tmp_path_factory):
    book = Book(tmp_path_factory.mktemp(request.param), request.param)
    config = book.config("measurement")
    config["IFRS17"]["Current_Curve"] = "reference_forward"
    diagnostics = book.folder / "diagnostics"
    run(book.write("measurement", config), diagnostics=diagnostics)
    return book, book.folder / "output/measurement", diagnostics / "Base/ifrs17.csv"


def test_monthly_cash_flows_and_present_values(measured, tmp_path):
    book, _, monthly = measured
    flows, values, forward = [], [], book.forward()
    for number, policy in book.project(OPENING).items():
        v = policy.values
        ids = {"Policy_Number": [number] * MONTHS, "Projection_Step": list(range(MONTHS))}
        flows.append(pl.DataFrame({**ids, **{out: v[name] for name, out in FLOWS.items()}}))
        locked = book.locked_rates(str(policy.start.year), month_number(OPENING), MONTHS)
        for at in AT:
            row = {"Policy_Number": number, "Projection_Step": at}
            for curve, rates in (("current", forward), ("locked", locked)):
                m = gmm.measure(v, rates, RA, RI_RA, at)
                row |= {f"{n}_{curve}": getattr(m, n) for n in ("bel", "ra", "ri_bel", "ri_ra")}
            values.append({**row, **{out: getattr(m, name) for name, out in SHARED.items()}})
    actual = pl.read_csv(monthly, infer_schema_length=None)
    agree(tmp_path, actual, pl.concat(flows), KEYS, "_flows")
    chosen = actual.filter(pl.col("Projection_Step").is_in(AT))
    agree(tmp_path, chosen, pl.DataFrame(values), KEYS, "_values")


def test_first_recognition_and_groups(measured, tmp_path):
    book, output, _ = measured
    issued = book.newly_issued(OPENING, 6, "policies.csv", book.basis)
    assert {i.profitability for i in issued.values()}, "the book needs new business"
    rows = []
    for number, i in issued.items():
        row = {"Policy_Number": number, "RECOGNITION_BEL": i.bel, "RECOGNITION_RA": i.ra}
        row |= {out: getattr(i.balances, name) for name, out in MARGINS.items()}
        rows.append(row | {"CSM_INTEREST": i.interest.csm, "RI_CSM_INTEREST": i.interest.ri_csm})
    actual = pl.read_csv(output / f"{book.code}_IFRS17_policy_output.csv")
    new = actual.filter("RECOGNISED_NEW_BUSINESS")
    assert new.height == len(rows)
    agree(tmp_path, new, pl.DataFrame(rows), ("Policy_Number",), "_policies")

    groups: dict[tuple[str, str], dict[str, float]] = {}
    labels = dict(actual.select("Policy_Number", "profitability").iter_rows())
    forward = book.forward()
    for number, policy in book.project(OPENING).items():
        if policy.start > OPENING:
            continue  # not recognised yet
        cohort = str(policy.start.year)
        label = issued[number].profitability if number in issued else labels[number]
        m = gmm.measure(policy.values, forward, RA, RI_RA)
        balances = issued[number].balances if number in issued else gmm.Balances()
        group = groups.setdefault((cohort, label), {"POLICIES": 0.0})
        parts = {"BEL_CURRENT": m.bel, "RA_CURRENT": m.ra, "RI_BEL_CURRENT": m.ri_bel}
        parts |= {out: getattr(balances, name) for name, out in MARGINS.items()}
        for name, amount in {"POLICIES": 1.0, **parts}.items():
            group[name] = group.get(name, 0.0) + amount
    expected = pl.DataFrame(
        [{"cohort": c, "profitability": p, **values} for (c, p), values in groups.items()]
    )
    table = pl.read_csv(
        output / f"{book.code}_IFRS17_group_output.csv", schema_overrides={"cohort": pl.String}
    )
    assert table.height == expected.height
    agree(tmp_path, table, expected, ("cohort", "profitability"), "_groups")


def scaled(source: Path, target: Path, factor: float) -> Path:
    pl.read_csv(source).with_columns(pl.col("value") * factor).write_csv(target)
    return target


# The tables whose opening version differs from the closing one.
CHANGED = {
    "TERM": ("mortality", "lapse_rates_term"),
    "CREDIT_LIFE": ("mortality", "lapse_rates_credit_life"),
}


@pytest.mark.parametrize("code", CODES)
def test_roll_forward_with_new_business_leavers_and_new_assumptions(tmp_path, code):
    book = Book(tmp_path, code)
    old = tmp_path / "old_basis"
    old.mkdir()
    for path in book.basis.iterdir():
        (old / path.name).write_bytes(path.read_bytes())
    config, tables = book.config("rollforward"), {}
    for name in CHANGED.get(code, ("morbidity", "lapse_rates_term")):
        location = config["Inputs"]["Replace"][name]
        path = scaled(book.basis / f"{name}.csv", old / f"{name}.csv", 0.8)
        tables[name] = {**location, "Path": str(path)}
    config["IFRS17"]["Roll_Forward"]["Opening"]["Tables"] = tables
    config["IFRS17"]["Current_Curve"] = "reference_forward"
    # The first policy in force at the opening date has left by the closing date.
    number = "Policy ID" if code == "CREDIT_LIFE" else "Policy Number"
    opening_book = pl.read_csv(tmp_path / "opening_policies.csv")
    gone = opening_book[number][0]
    closing_book = tmp_path / "closing_policies.csv"
    kept = pl.read_csv(closing_book)
    assert gone in kept[number], "the leaver would have been there"
    kept.filter(pl.col(number) != gone).write_csv(closing_book)
    # Opening balances of the held contracts too, with part of each loss recovered.
    balances = pl.read_csv(tmp_path / "balances.csv").with_columns(
        ri_csm=pl.Series(
            [-900.0 + 700.0 * i for i in range(pl.read_csv(tmp_path / "balances.csv").height)]
        )
    )
    balances.write_csv(tmp_path / "balances.csv")
    run(book.write("rolling", config))
    actual = pl.read_csv(
        tmp_path / "output/rolling/IFRS17_rollforward.csv", schema_overrides={"cohort": pl.String}
    )

    groups: dict[tuple[str, str], gmm.Group] = {}
    sums: dict[tuple[str, str], list[float]] = {}
    for r in balances.iter_rows(named=True):
        opening = gmm.Balances(*(r[n] for n in gmm.NAMES))
        cohort = str(r["cohort"])
        rates = book.locked_rates(cohort, month_number(OPENING) + 1, 6)
        groups[cohort, r["profitability"]] = gmm.Group(opening, rates)
    issued = book.newly_issued(CLOSING, 6, "closing_policies.csv", old)
    assert issued, "the book needs new business"
    label = {
        str(r[number]): r["IFRS_Profitability"]
        for r in pl.concat([opening_book, pl.read_csv(closing_book)]).to_dicts()
    } | {n: i.profitability for n, i in issued.items()}

    def group(name: str, policy) -> tuple[gmm.Group, list[float], str]:
        key = (str(policy.start.year), label[name])
        if key not in groups:
            groups[key] = gmm.Group(gmm.Balances(), had_policies=False)
        return groups[key], sums.setdefault(key, [0.0] * 4), key[0]

    def plus(pair, m):
        return pair[0] + m.fcf, pair[1] + m.ri_fcf

    before = book.project(CLOSING, "closing_policies.csv", old)
    after = book.project(CLOSING, "closing_policies.csv")
    in_force = book.project(OPENING, "opening_policies.csv", old)
    for name, policy in in_force.items():
        g, _, cohort = group(name, policy)
        rates = book.locked_rates(cohort, month_number(OPENING), MONTHS)
        now = gmm.measure(policy.values, rates, RA, RI_RA)
        then = gmm.measure(policy.values, rates, RA, RI_RA, 6)
        g.expected = plus(g.expected, then)
        g.provided_cover += gmm.cover_provided(policy.values, rates, 6, left=name not in after)
        g.released += gmm.outflows_released(policy.values, rates, 6, (now.ra, then.ra))
    for name, policy in before.items():
        if policy.start > CLOSING:
            continue
        g, total, cohort = group(name, policy)
        rates = book.locked_rates(cohort, month_number(CLOSING), MONTHS)
        m = gmm.measure(policy.values, rates, RA, RI_RA)
        g.before = plus(g.before, m)
        if name in in_force:
            g.actual = plus(g.actual, m)
        total[0] += m.recoveries
        total[1] += m.claims
        n = gmm.measure(after[name].values, rates, RA, RI_RA)
        g.after = plus(g.after, n)
        total[2] += n.recoveries
        total[3] += n.claims
        g.future_cover += n.coverage
        g.future_outflows += n.bel + n.premiums - n.acquisition + n.ra
    for name, i in issued.items():
        g, _, _ = group(name, before[name])
        g.new, g.new_interest = g.new + i.balances, g.new_interest + i.interest
        g.provided_cover += i.cover
        g.released += i.released
    rows = []
    for (cohort, profitability), g in groups.items():
        recovered = sums.get((cohort, profitability), [0.0] * 4)
        g.recovered_before = gmm.share_recovered(*recovered[:2])
        g.recovered_after = gmm.share_recovered(*recovered[2:])
        row = {"cohort": cohort, "profitability": profitability}
        for step, amounts in gmm.roll(g).items():
            row |= {f"{n}_{step}".upper(): getattr(amounts, n) for n in gmm.NAMES}
        rows.append(row)
    assert actual.height == len(rows)
    agree(tmp_path, actual, pl.DataFrame(rows), ("cohort", "profitability"))
