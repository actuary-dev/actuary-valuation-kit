"""A package that starts from credit life or a rider: its benefit is doubled, and the checks of
the package compare it with an amount worked by hand and with a second calculation."""

from pathlib import Path

import polars as pl
import pytest

from avk.extend.checks import check_package
from avk.extend.create import new_package

# Every yearly rate is 10%, so a month has 1 - 0.9 ** (1 / 12) = 0.00874161. Twice a cover of
# 100,000 on that part of the lives is 1,748.32 in the first month. An illness or a disability
# is counted after the month's deaths: 1,748.32 * (1 - 0.00874161) = 1,733.04.
SECOND = '''"""Twice the cover on the lives that claim in the first month, from the tables."""

AFTER_DEATHS = ILLNESS


def calculate(policies, tables, run):
    deaths = {row["age"]: row["value"] for row in tables["mortality"] if row["field"] == "male"}
    rates = {row["age"]: row["value"] for row in tables["TABLE"] if row["field"] == "FIELD"}
    found = []
    for policy in policies:
        year, month = (int(part) for part in str(policy["START"]).split("-")[:2])
        age = policy["Age at Policy Start"] + ((2025 - year) * 12 + 13 - month) // 12
        claims = 1 - (1 - rates[age]) ** (1 / 12)
        claims *= (1 - deaths[age]) ** (1 / 12) if AFTER_DEATHS else 1
        paid = 2 * policy["COVER"] * claims
        found.append({"Policy": policy["NUMBER"], "Column": "COLUMN", "Step": 1, "Value": paid})
    return found
'''
DEATHS = "self.sum_assured(t) * (self.policy_month(t) <= self.term_months(t)) * self.deaths(t)"
EVENTS = "self.sum_assured(t) * self.rider_event(t)"
STARTS = {
    "CREDIT_LIFE": ("death_benefits", DEATHS, "DEATH_BENEFITS", "male"),
    "ACCIDENTAL_DEATH_RIDER": (
        "adb_benefit",
        f"{EVENTS} * (t > 0)",
        "ADB_BENEFIT",
        "accidental_death_male",
    ),
    "CRITICAL_ILLNESS_RIDER": ("event_benefit", EVENTS, "CI_BENEFIT", "critical_illness_male"),
    "DISABILITY_RIDER": ("event_benefit", EVENTS, "TPD_BENEFIT", "disability_rider_male"),
}


@pytest.mark.slow
@pytest.mark.parametrize("base", STARTS)
def test_a_changed_benefit_is_proven(base: str, tmp_path: Path) -> None:
    formula, usual, name, field = STARTS[base]
    loan = base == "CREDIT_LIFE"
    column, table = f"CASHFLOWS_BE_{name}_BE", "mortality" if loan else "morbidity"
    cover, start = (
        ("Loan Amount", "Policy start date") if loan else ("Sum Assured", "Policy Start Date")
    )
    folder = new_package(tmp_path, "twice", base)
    example, checks = folder / "example", folder / "checks"
    [source] = folder.glob("src/*/formulas.py")
    lang = "from avk.model.lang import override\n"
    text = source.read_text(encoding="utf-8").replace("from avk.", f"{lang}from avk.", 1)
    text += f'\n    @override\n    def {formula}(self, t):\n        """Twice the cover."""\n'
    source.write_text(f"{text}        return 2 * {usual}\n", encoding="utf-8")

    book = pl.read_csv(example / "policies.csv").with_columns(
        pl.lit("M").alias("Gender"),
        pl.lit("2025-02-01").alias(start),
        pl.lit(100_000.0).alias(cover),
    )
    if loan:  # a level cover on the mortality table without a loading
        book = book.with_columns(
            pl.lit(0).alias("Reducing SA"), pl.lit(1).alias("Mortality Table Loading Flag")
        )
        loadings = example / "basis" / "mortality_loadings_credit_life.csv"
        pl.read_csv(loadings).with_columns(value=pl.lit(1.0)).write_csv(loadings)
    book.write_csv(example / "policies.csv")
    for name_of_table, male in ((table, field), ("mortality", "male")):
        rates = example / "basis" / f"{name_of_table}.csv"
        pl.read_csv(rates).with_columns(
            value=pl.when(pl.col("field") == male).then(0.1).otherwise("value")
        ).write_csv(rates)

    number = "Policy ID" if loan else "Policy Number"
    illness = formula == "event_benefit"
    second = SECOND.replace("ILLNESS", str(illness))
    for word, value in {
        "TABLE": table,
        "FIELD": field,
        "START": start,
        "NUMBER": number,
        "COLUMN": column,
        "COVER": cover,
    }.items():
        second = second.replace(f'"{word}"', f'"{value}"')
    (checks / "independent.py").write_text(second, encoding="utf-8")
    amount = 1733.04 if illness else 1748.32
    hand = f"Column,Step,Value,Tolerance,Policy\n{column},1,{amount},0.005,{book[number][0]}\n"
    (checks / "hand.csv").write_text(hand, encoding="utf-8")

    report = check_package(folder, compare=True)
    assert report.proven, report.text()

    # Twice the benefit in every month; the lives stay as they are, and the reserve follows.
    [mine] = folder.rglob("TWICE_Base_output.csv")
    [before] = folder.rglob(f"{base}_Base_output.csv")
    doubled, plain = (pl.read_csv(file, infer_schema_length=None) for file in (mine, before))
    assert plain[column].sum() > 0
    assert (doubled[column] - 2 * plain[column]).abs().max() < 1e-6  # type: ignore[operator]
    lives = [item for item in plain.columns if item.startswith("DECREMENTS_")]
    assert lives and doubled.select(lives).equals(plain.select(lives))
    reserve = "CASHFLOWS_GROSS_RESERVE_PP_RESERVING"
    assert doubled[reserve].sum() > plain[reserve].sum()
