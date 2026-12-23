"""Typed policy diagnostics retain their rule, source coordinates and original message."""

import json
from dataclasses import replace

import polars as pl
import pytest

from avk.api import check
from avk.demo.generate import generate
from avk.inputs.rules import RULES
from avk.inputs.validation import Stage
from avk.products.authoring import Number, PolicyChecks
from avk.products.rider.validation import RiderPolicyValidator
from avk.products.term.validation import TermPolicyValidator, runoff
from avk.runtime.errors import InputError, Occurrence, merge_findings

TERM = "Policy Term (Years)"
PAY = "Premium Payment Term"
AGE = "Age at Policy Start"
PREMIUM = "Premium Amount"
CHANNEL = "Distribution Channel"
RIDER = "ACCIDENTAL_DEATH_RIDER"
PREFIX = "[TERM] policy data: "
FIRST = "1 row(s), first at data row 2"
WHOLE = "1 row(s) are not, first at data row 2"


def _frame(**changes):
    values = {
        "Policy Number": ["0001", "1", " 2 "],
        "Policy Start Date": ["2025-01-01"] * 3,
        TERM: ["10"] * 3,
        PAY: ["5"] * 3,
        "Sum Assured": ["100000"] * 3,
        PREMIUM: ["120"] * 3,
        "Premium Frequency": ["12"] * 3,
        CHANNEL: ["0"] * 3,
        AGE: ["35"] * 3,
        "Gender": ["M"] * 3,
        "Smoking Status": ["NS"] * 3,
        "Policy Status": ["1"] * 3,
    }
    return pl.DataFrame(values | changes)


@pytest.mark.parametrize(
    ("column", "value", "code", "domain", "message"),
    [
        (
            "Policy Number",
            " ",
            "policy.missing_id",
            "a nonblank policy number",
            "missing identifier in 'Policy Number'",
        ),
        (
            "Policy Number",
            "0001",
            "policy.duplicate_id",
            "a policy number used once in the book",
            "duplicate value(s) in identifier column 'Policy Number'",
        ),
        (
            "Sum Assured",
            "1,5",
            "value.ambiguous_grouping",
            "unambiguous thousands groups",
            f"column 'Sum Assured' has ambiguous digit grouping; {FIRST}. Write numbers without "
            "separators or with comma thousands groups such as 1,200.50",
        ),
        (
            PREMIUM,
            "inf",
            "value.not_numeric",
            "a finite number",
            "column 'Premium Amount' has non-numeric value(s) or non-finite value(s)",
        ),
        (
            TERM,
            "0",
            "value.out_of_range",
            "whole years above 0",
            "column 'Policy Term (Years)' has non-positive value(s)",
        ),
        (
            PAY,
            "2.75",
            "value.not_whole",
            "whole years above 0",
            f"column 'Premium Payment Term' must be a whole number of years; {WHOLE}",
        ),
        (
            AGE,
            "31.9",
            "value.not_whole",
            "whole years at or above 0",
            f"column 'Age at Policy Start' must be a whole number of years; {WHOLE}. "
            "Supply the age in completed years at the policy start",
        ),
        (
            "Premium Frequency",
            "5",
            "value.not_accepted",
            "1, 2, 3, 4, 6 or 12 instalments a year",
            f"column 'Premium Frequency' must be one of [1, 2, 3, 4, 6, 12] instalments a year; "
            f"{FIRST}. A single premium is one annual instalment: Premium Frequency 1 and "
            "Premium Payment Term 1",
        ),
        (
            CHANNEL,
            "0.5",
            "value.not_whole",
            "whole numbers",
            f"column 'Distribution Channel' must be a whole number; {FIRST}",
        ),
        (
            PREMIUM,
            "-1",
            "value.out_of_range",
            "numbers at or above 0",
            "column 'Premium Amount' has negative value(s)",
        ),
        (
            PAY,
            "11",
            "fields.payment_term",
            "whole years at or below the policy term",
            f"'Premium Payment Term' exceeds 'Policy Term (Years)'; {FIRST}. A premium cannot "
            "fall due after the cover ends; correct either term",
        ),
        (
            "Policy Status",
            "2",
            "value.not_accepted",
            "1 or blank",
            f"unrecognised Policy Status value(s); {FIRST}. The template projects every policy "
            "as in force and premium-paying, so Policy Status must be 1 or blank. Remove lapsed, "
            "paid-up, claim and other policies from the extract, or ask the model owner to define "
            "their treatment",
        ),
        (
            "Policy Start Date",
            "bad",
            "value.unparseable_date",
            "a readable date",
            "date column 'Policy Start Date' has unparseable value(s)",
        ),
        (
            "Gender",
            "X",
            "value.not_accepted",
            "one of ['M', 'F', 'Male', 'Female']",
            "unrecognised Gender value(s); expected ['M', 'F', 'Male', 'Female']",
        ),
        (
            "Smoking Status",
            "X",
            "value.not_accepted",
            "one of ['NS', 'S', 'Non-Smoker', 'Smoker']",
            "unrecognised Smoking Status value(s); expected ['NS', 'S', 'Non-Smoker', 'Smoker']",
        ),
        (
            PREMIUM,
            "0.00",
            "value.zero",
            "a nonnegative premium",
            "column 'Premium Amount' has row(s) with zero premium",
        ),
    ],
)
def test_term_rules(column, value, code, domain, message):
    original = _frame()[column].to_list()
    original[1] = value
    [finding] = TermPolicyValidator("TERM").validate(_frame(**{column: original}))
    assert (finding.code, finding.column, finding.accepted) == (code, column, domain)
    assert finding.action and code in RULES
    assert finding.stage == Stage.ROW
    assert (finding.count, finding.total) == (1, 3)
    assert finding.sample == (Occurrence(2, value if column == "Policy Number" else "1", value),)
    assert finding.message == PREFIX + message


@pytest.mark.parametrize("size", [1, 2, 3])
def test_batch_rules(size):
    frame = pl.concat(
        [
            _frame(
                **{
                    TERM: ["-0.5", "2.5", "10"],
                    PAY: ["6", "7", "11"],
                    AGE: ["-2", "31.5", "1,5"],
                    PREMIUM: ["bad", "0", "120"],
                    "Premium Frequency": ["5", "12", "12"],
                    "Policy Start Date": ["2025-01-01", "bad", "2025-01-01"],
                    "Policy Number": ["0001", "1", " "],
                }
            ),
            _frame(
                **{
                    TERM: ["0", "3.5", "9"],
                    PAY: ["6", "7", "11"],
                    AGE: ["-3", "32.5", "1,5"],
                    PREMIUM: ["inf", "0", "120"],
                    CHANNEL: ["0.5", "0", "0"],
                    "Gender": ["M", None, "M"],
                    "Policy Status": ["1", "1", "0"],
                }
            ),
        ]
    )
    validator = TermPolicyValidator("TERM")

    def row_rules(batch):
        return [item for item in validator.validate(batch) if item.code != "policy.duplicate_id"]

    whole = merge_findings(row_rules(frame))
    assert {item.code for item in whole} == {
        "value.out_of_range",
        "value.not_whole",
        "value.ambiguous_grouping",
        "value.not_numeric",
        "value.not_accepted",
        "value.unparseable_date",
        "value.zero",
        "fields.payment_term",
        "policy.missing_id",
    }
    merged = merge_findings(
        item.shifted(offset)
        for offset in range(0, frame.height, size)
        for item in row_rules(frame.slice(offset, size))
    )
    # The caller supplies the book total, including batches where the rule passed.
    assert [replace(item, total=frame.height) for item in merged] == whole


def test_blank_and_distinct_identifiers():
    validator = TermPolicyValidator("TERM")
    assert validator.validate(_frame()) == []
    frame = _frame(**{"Policy Number": [None, "  ", ""]})
    [finding] = validator.validate(frame)
    assert finding.code == "policy.missing_id"
    assert finding.count == 3
    assert [item.observed for item in finding.sample] == ["", "  ", ""]


def test_only_repeats_are_counted_and_sample_is_capped():
    frame = pl.concat([_frame()] * 4)
    [finding] = TermPolicyValidator("TERM").validate(frame)
    assert finding.code == "policy.duplicate_id"
    assert (finding.count, finding.total) == (9, 12)
    assert finding.sample == (
        Occurrence(4, "0001", "0001"),
        Occurrence(5, "1", "1"),
        Occurrence(6, " 2 ", " 2 "),
        Occurrence(7, "0001", "0001"),
        Occurrence(8, "1", "1"),
    )


def test_duplicate_finding_keeps_term_message_across_batches(tmp_path):
    path = generate(tmp_path, "TERM", 4, 209)
    config = json.loads(path.read_text())
    book = tmp_path / "book.parquet"
    pl.read_csv(tmp_path / "policies.csv", infer_schema_length=0).with_columns(
        pl.Series("Policy Number", ["0001", "1", " 1 ", "0001"])
    ).write_parquet(book, row_group_size=2)
    config["Inputs"]["Replace"]["policies_term"] = {"Source": "parquet", "Path": str(book)}
    config["Batch_Size"] = 2
    path.write_text(json.dumps(config))
    with pytest.raises(InputError) as caught:
        check(path)
    [finding] = [item for item in caught.value.findings if item.code == "policy.duplicate_id"]
    assert finding.message == PREFIX + "duplicate value(s) in identifier column 'Policy Number'"
    assert (finding.count, finding.total) == (1, 4)
    assert finding.sample == (Occurrence(4, "0001", "0001"),)


@pytest.mark.parametrize("empty", [False, True])
def test_structure(empty):
    frame = _frame().drop(PAY)
    if empty:
        frame = frame.head(0)
    [finding] = TermPolicyValidator("TERM").validate(frame)
    assert finding.stage == Stage.STRUCTURE and not finding.sample
    assert finding.total == frame.height
    if empty:
        assert finding.code == "policy.empty"
        assert finding.message == "[TERM] policy data has no policies"
    else:
        assert finding.code == "policy.missing_column" and finding.column == PAY
        assert finding.message == PREFIX + f"missing required column(s): {[PAY]}"


def test_shared_numbers():
    frame = pl.DataFrame(
        {
            "Policy Number": ["1", "2", "3", "4"],
            "Amount": [
                "1,5",
                "-0.5",
                "3.5",
                "1,200.50",
            ],
        }
    )
    checks = PolicyChecks("book", stage=Stage.DATED)
    parsed = checks.numbers(frame, {"Amount": Number(integer=True, minimum=0, maximum=1000)})
    assert parsed["Amount"][3] == 1200.50
    assert parsed["Amount"][0] is None
    assert [(item.code, item.sample) for item in checks.issues] == [
        ("value.ambiguous_grouping", (Occurrence(1, "1", "1,5"),)),
        ("value.out_of_range", (Occurrence(2, "2", "-0.5"),)),
        ("value.out_of_range", (Occurrence(4, "4", "1,200.50"),)),
        ("value.not_whole", (Occurrence(3, "3", "3.5"),)),
    ]
    assert all(item.stage == Stage.DATED and item.code in RULES for item in checks.issues)


@pytest.mark.parametrize("strict", [False, True])
def test_shared_maximum_boundary(strict):
    checks = PolicyChecks("book")
    frame = pl.DataFrame({"Amount": ["1,200.50", "1200.51"]})
    checks.numbers(frame, {"Amount": Number(maximum=1200.50, maximum_strict=strict)})
    [finding] = checks.issues
    assert finding.code == "value.out_of_range"
    expected = (2, 2, 1) if strict else (1, 2, 2)
    assert (finding.count, finding.total, finding.row) == expected


@pytest.mark.parametrize("product", ["TERM", RIDER])
def test_check_accepts_a_grouped_basis_key(tmp_path, product):
    path = generate(tmp_path, product, 4, 209)
    book = tmp_path / "policies.csv"
    pl.read_csv(book, infer_schema_length=0).with_columns(pl.lit("0,000").alias(CHANNEL)).write_csv(
        book
    )
    assert check(path).points.frame["Distribution_Channel"].to_list() == [0] * 4


@pytest.mark.parametrize("product", ["TERM", RIDER])
@pytest.mark.parametrize(
    ("column", "value", "code"),
    [
        (PREMIUM, "-1", "value.out_of_range"),
        (CHANNEL, "1,000", "basis.unknown_key"),
        ("Policy Status", None, "policy.missing_column"),
        (AGE, "0", "basis.age_outside_table"),
    ],
)
def test_check_findings(tmp_path, product, column, value, code):
    path = generate(tmp_path, product, 4, 209)
    book = tmp_path / "policies.csv"
    frame = pl.read_csv(book, infer_schema_length=0)
    if product == RIDER and column == PREMIUM:
        column = "Rider Premium"
    if column == AGE:
        # Month zero reaches a younger age for a future-start policy.
        frame = frame.with_columns(
            pl.when(pl.int_range(pl.len()) == 2)
            .then(pl.lit("2027-01-01"))
            .otherwise(pl.col("Policy Start Date"))
            .alias("Policy Start Date")
        )
    policy = frame["Policy Number"][2]
    if value is None:
        frame.drop(column).write_csv(book)
    else:
        frame.with_columns(
            pl.when(pl.int_range(pl.len()) == 2)
            .then(pl.lit(value))
            .otherwise(pl.col(column))
            .alias(column)
        ).write_csv(book)
    with pytest.raises(InputError) as caught:
        check(path)
    [finding] = [item for item in caught.value.findings if item.code == code]
    assert finding.column == column and code in RULES
    assert finding.stage == (Stage.ROW if code == "value.out_of_range" else Stage.BASIS)
    if value is not None:
        assert finding.sample == (Occurrence(3, policy, value),)
    if column == "Rider Premium":
        assert "'Rider Premium' has negative value(s)" in str(caught.value)


def test_rider_option_and_label():
    frame = (
        _frame()
        .rename({PREMIUM: "Rider Premium"})
        .with_columns(
            pl.Series("Base Premium", ["bad", "-1", "5"]),
            pl.Series("Rider Option", ["bad", "2", "1"]),
            pl.Series("Product Code", [RIDER, RIDER, "TERM"]),
        )
    )
    findings = RiderPolicyValidator(RIDER).validate(frame)
    assert [(item.column, item.code, item.row) for item in findings] == [
        ("Base Premium", "value.not_numeric", 1),
        ("Base Premium", "value.out_of_range", 2),
        ("Rider Option", "value.not_numeric", 1),
        ("Rider Option", "policy.product_mismatch", 2),
        ("Product Code", "policy.product_mismatch", 3),
    ]
    prefix = f"[{RIDER}] policy data: "
    assert [item.message for item in findings] == [
        prefix + "Base Premium must be finite and nonnegative",
        prefix + "Base Premium must be finite and nonnegative",
        prefix + f"Rider_Option does not match product {RIDER}",
        prefix + f"Rider_Option does not match product {RIDER}",
        prefix + "Rider_Option does not match product",
    ]


def test_rider_missing_columns():
    [finding] = RiderPolicyValidator(RIDER).validate(_frame())
    assert finding.code == "policy.missing_column" and finding.stage == Stage.STRUCTURE
    assert finding.total == 3 and finding.sample == ()
    assert finding.message == (
        f"[{RIDER}] policy data: missing required columns "
        "['Base Premium', 'Rider Option', 'Rider Premium']"
    )


def test_below_loading_band_finding(tmp_path):
    path = generate(tmp_path, "TERM", 4, 209)
    config = json.loads(path.read_text())
    table = config["Inputs"]["Replace"]["mortality_loadings_term"]["Path"]
    pl.read_csv(table).with_columns(pl.lit(1.0).alias("lower")).write_csv(table)
    book = tmp_path / "policies.csv"
    frame = pl.read_csv(book, infer_schema_length=0)
    frame.with_columns(
        pl.when(pl.int_range(pl.len()) == 2)
        .then(pl.lit("0"))
        .otherwise(pl.col("Sum Assured"))
        .alias("Sum Assured")
    ).write_csv(book)
    with pytest.raises(InputError) as caught:
        check(path)
    [finding] = [item for item in caught.value.findings if item.code == "basis.below_band"]
    assert (
        finding.message
        == "Sum Assured is below the first sum-assured band of mortality_loadings_term"
    )
    assert (finding.column, finding.stage, finding.count, finding.total) == (
        "Sum Assured",
        Stage.BASIS,
        1,
        4,
    )
    assert finding.sample == (Occurrence(3, frame["Policy Number"][2], "0"),)


@pytest.mark.parametrize(
    ("margin", "code", "observed"),
    [
        (0.2, "decrement.above_one", 1.14),
        (-1.5, "decrement.below_zero", -0.475),
    ],
)
def test_lapse_decrement_finding(tmp_path, margin, code, observed):
    path = generate(tmp_path, "TERM", 4, 209)
    config = json.loads(path.read_text())
    tables = config["Inputs"]["Replace"]
    lapse = tables["lapse_rates_term"]["Path"]
    pl.read_csv(lapse).with_columns(pl.lit(0.95).alias("value")).write_csv(lapse)
    params = tables["product_parameters"]["Path"]
    pl.read_csv(params).with_columns(
        pl.when((pl.col("parameter") == "prudent_margin_lapse") & (pl.col("product") == "TERM"))
        .then(pl.lit(margin))
        .otherwise(pl.col("value"))
        .alias("value")
    ).write_csv(params)
    with pytest.raises(InputError) as caught:
        check(path)
    [finding] = [item for item in caught.value.findings if item.code == code]
    assert finding.table == "lapse_rates_term"
    assert finding.accepted == "between 0 and 1" and finding.action
    [occurrence] = finding.sample
    assert occurrence.row is occurrence.policy_id is None
    assert float(occurrence.observed) == pytest.approx(observed)


def test_runoff_finding():
    points = pl.DataFrame(
        {
            "Policy_Number": ["0001", "1"],
            "Policy_Term": [10, 1],
            "Duration_in_Months": [1, 1],
        }
    )
    [finding] = runoff("TERM", points, 12)
    assert (finding.code, finding.stage, finding.column) == (
        "horizon.truncated",
        Stage.HORIZON,
        TERM,
    )
    assert (finding.count, finding.total) == (1, 2)
    # The run adds the month the policy ends, once it knows the valuation date.
    assert finding.sample == (Occurrence(1, "0001", None),)
    assert "1 of 2 policies (first at data row 1)" in finding.message
