"""Diagnostics retain their places across storage formats and batch boundaries."""

import polars as pl
import pytest

from avk.api import InputError, check
from avk.products.participating import validation
from avk.products.unit_linked.bindings import HOLDINGS_TABLE

UL = "UNIT_LINKED"
PAR = "PARTICIPATING"
both = pytest.mark.parametrize("product", [UL, PAR])
ID = "Policy Number"
CHANNEL = "Distribution Channel"
AGE = "Age at Policy Start"
batches = pytest.mark.parametrize("batch", (1, 2, 3))
formats = pytest.mark.parametrize(
    ("source", "batch"), [("csv", 8192), ("parquet", 1), ("parquet", 3)]
)


@both
@batches
def test_mixed_rows(policy_book, tmp_path, batch, product):
    book = policy_book(tmp_path, product, 6).set(
        {"Issue Cohort": {1: "1.5", 5: "1.5"}, "Gender": {3: "?"}}
    )
    a, b = book.one_verdict((batch,))
    assert (a["code"], a["column"], a["count"], a["total"]) == (
        "value.not_whole",
        "Issue Cohort",
        2,
        6,
    )
    assert a["accepted"] and a["action"]
    assert (a["row"], a["policy_id"], a["observed"]) == (2, book.frame[ID][1], "1.5")
    assert b["column"] == "Gender"
    text = f"{a['table']}: Issue Cohort must be a nonnegative integer"
    if product == PAR:
        text += f" (2 policy(ies): {book.frame[ID][1]}, {book.frame[ID][5]})"
        [finding, *_] = validation.policy_findings(book.frame)
        assert book.frame[ID][3] not in finding.to_dict()["message"]
    assert a["message"] == text


@both
@batches
def test_table_keys(policy_book, tmp_path, batch, product):
    book = policy_book(tmp_path, product, 6).set(
        {CHANNEL: {0: "99", 4: "99"}, "Product Variant": {3: "?"}}
    )
    a, b = book.one_verdict((batch,))
    assert [(f["column"], f["count"]) for f in (a, b)] == [(CHANNEL, 2), ("Product Variant", 1)]
    assert a["code"] == b["code"] == "basis.unknown_key"
    assert a["accepted"] and a["observed"] == "99"
    assert a["policy_id"] == book.frame[ID][0]


@both
@batches
def test_duplicates(policy_book, tmp_path, batch, product):
    book = policy_book(tmp_path, product, 6)
    [f] = book.set({ID: {5: book.frame[ID][0]}}).one_verdict((batch,))
    assert (f["code"], f["row"], f["count"]) == ("policy.duplicate_id", 6, 1)


@both
@pytest.mark.parametrize(
    ("column", "value", "code"),
    [
        (ID, " ", "policy.missing_id"),
        ("Annualised Premium", "1,5", "value.ambiguous_grouping"),
        (AGE, "2", "fields.age"),
        ("Valuation Date", "2099-01-01", "fields.dates"),
        (CHANNEL, "99", "basis.unknown_key"),
    ],
)
def test_stage(policy_book, tmp_path, product, column, value, code):
    book = policy_book(tmp_path, product, 4).set({column: {2: value}})
    with pytest.raises(InputError) as caught:
        check(book.write("parquet", 2))
    f = next(i for i in caught.value.findings if i.code == code)
    assert (f.column, f.count, f.total, f.row, f.policy_id, f.observed) == (
        column,
        1,
        4,
        3,
        book.frame[ID][2],
        value,
    )
    assert f.accepted and f.action


@pytest.mark.parametrize("fault", ["orphan", "duplicate", "missing", "allocation", "grouping"])
@batches
def test_holdings(policy_book, tmp_path, batch, fault):
    book = policy_book(tmp_path, UL, 6)
    path = book.config["Inputs"]["Replace"][HOLDINGS_TABLE]["Path"]
    rows = pl.read_csv(path, infer_schema_length=0)
    if fault == "orphan":
        rows = pl.concat([rows, rows.head(1).with_columns(pl.lit("stray").alias(ID))])
        book.set({CHANNEL: {2: "99"}})
        code = "companion.orphan"
    elif fault == "duplicate":
        rows = pl.concat([rows, rows.head(1)])
        code = "companion.duplicate"
    elif fault == "missing":
        rows = rows.filter(pl.col(ID) != book.frame[ID][4])
        code = "companion.missing_row"
    elif fault == "allocation":
        rows = rows.with_columns(pl.lit("0").alias("Premium Allocation"))
        code = "companion.mismatch"
    else:
        rows = rows.with_columns(
            pl.when(pl.int_range(pl.len()) == rows.height - 1)
            .then(pl.lit("1,5"))
            .otherwise(pl.col("Units"))
            .alias("Units")
        )
        code = "value.ambiguous_grouping"
    rows.write_csv(path)
    found = book.one_verdict((batch,))
    f = next(i for i in found if i["code"] == code)
    assert f["accepted"] and f["action"] and f["count"]
    if fault == "orphan":
        assert len(found) == 1
    if fault in ("grouping", "orphan"):
        assert (f["table"], f["row"], f["policy_id"]) == (HOLDINGS_TABLE, rows.height, rows[ID][-1])
        assert f["observed"] == ("1,5" if fault == "grouping" else "stray")


@both
@batches
def test_structure(policy_book, tmp_path, batch, product):
    book = policy_book(tmp_path, product, 6)
    book.frame = book.frame.drop("Issue Cohort")
    [f] = book.one_verdict((batch,))
    assert (f["code"], f["column"], f["count"], f["total"]) == (
        "policy.missing_column",
        "Issue Cohort",
        6,
        6,
    )
    assert f["accepted"] and f["row"] == 1 and f["policy_id"] == book.frame[ID][0]
    assert f["observed"] is None and len(f["sample"]) == 5


@pytest.mark.parametrize(("product", "name"), [(UL, "mortality"), (UL, "mortality_charges_ul")])
def test_age_floor(policy_book, tmp_path, product, name):
    book = policy_book(tmp_path, product, 4)
    path = book.config["Inputs"]["Replace"][name]["Path"]
    rates = pl.read_csv(path)
    rates.filter(pl.col("age") >= 60).write_csv(path)
    with pytest.raises(InputError) as caught:
        check(book.write("csv"))
    [f] = [i for i in caught.value.findings if i.severity == "error"]
    assert (f.code, f.column, f.row, f.policy_id, f.observed) == (
        "basis.age_outside_table",
        AGE,
        1,
        book.frame[ID][0],
        book.frame[AGE][0],
    )
    assert name in f.message and f.accepted and f.count and f.total == 4


@both
def test_blank_group_labels_warn(policy_book, tmp_path, product):
    book = policy_book(tmp_path, product, 4).set({"Portfolio": {0: " "}, "Legal Entity": {1: " "}})
    result = book.verdict("csv")
    assert [
        (i["severity"], i["column"]) for i in result["findings"] if i["code"] == "value.missing"
    ] == [("warning", "Portfolio"), ("warning", "Legal Entity")]


@batches
def test_missing_holding_column(policy_book, tmp_path, batch):
    book = policy_book(tmp_path, UL, 6)
    path = book.config["Inputs"]["Replace"][HOLDINGS_TABLE]["Path"]
    rows = pl.read_csv(path).drop("Units")
    rows.write_csv(path)
    [f] = book.one_verdict((batch,))
    assert f["table"] == HOLDINGS_TABLE and f["count"] == rows.height and f["row"] == 1


@pytest.mark.parametrize(
    ("product", "table"),
    [(UL, "commissions_ul"), (UL, "partial_withdrawals_ul"), (PAR, "commissions_par")],
)
def test_secondary_channel_keys(policy_book, tmp_path, product, table):
    book = policy_book(tmp_path, product, 4).set({CHANNEL: {0: "1"}})
    path = book.config["Inputs"]["Replace"][table]["Path"]
    rates = pl.read_csv(path)
    rates.filter(pl.col("channel") == 0).write_csv(path)
    with pytest.raises(InputError) as caught:
        check(book.write("csv"))
    [f] = [i for i in caught.value.findings if i.severity == "error"]
    assert f.code == "basis.unknown_key" and f.row == 1 and table in f.message


@pytest.mark.parametrize(
    ("product", "table", "field"), [(UL, "ul_funds", "unit_price"), (PAR, "par_fund_mix", "weight")]
)
def test_table_rule(policy_book, tmp_path, product, table, field):
    book = policy_book(tmp_path, product, 4)
    path = book.config["Inputs"]["Replace"][table]["Path"]
    rates = pl.read_csv(path)
    rates.with_columns(
        pl.when(pl.col("field") == field).then(-1).otherwise(pl.col("value")).alias("value")
    ).write_csv(path)
    with pytest.raises(InputError) as caught:
        check(book.write("csv"))
    f = caught.value.findings[0]
    assert (f.table, f.code, f.column, f.count, f.sample) == (
        table,
        "basis.invalid_table",
        field,
        None,
        (),
    )


@batches
def test_unknown_funds_in_different_batches(policy_book, tmp_path, batch):
    book = policy_book(tmp_path, UL, 6)
    path = book.config["Inputs"]["Replace"][HOLDINGS_TABLE]["Path"]
    rows = pl.read_csv(path)
    rows.with_columns(
        pl.when(pl.int_range(pl.len()) == 0)
        .then(pl.lit("ZZZ"))
        .when(pl.int_range(pl.len()) == rows.height - 1)
        .then(pl.lit("AAA"))
        .otherwise(pl.col("Fund Code"))
        .alias("Fund Code")
    ).write_csv(path)
    [f] = book.one_verdict((batch,))
    assert f["message"] == "policy_funds_ul: Fund Code must exist in ul_funds (exact match)"
    assert f["count"] == 2
    assert [(p["row"], p["observed"]) for p in f["sample"]] == [(1, "ZZZ"), (rows.height, "AAA")]


def test_bad_allocation_is_not_used_in_totals(policy_book, tmp_path):
    book = policy_book(tmp_path, UL, 4)
    path = book.config["Inputs"]["Replace"][HOLDINGS_TABLE]["Path"]
    rows = pl.read_csv(path, infer_schema_length=0)
    rows.with_columns(
        pl.when(pl.int_range(pl.len()) == 0)
        .then(pl.lit("1,5"))
        .otherwise(pl.col("Premium Allocation"))
        .alias("Premium Allocation")
    ).write_csv(path)
    [f] = book.verdict("csv")["findings"]
    assert (f["code"], f["row"], f["observed"]) == ("value.ambiguous_grouping", 1, "1,5")


@both
def test_months_fit_integer_fields(policy_book, tmp_path, product):
    book = policy_book(tmp_path, product, 4).set({"Flat Extra Term (Years)": {0: "1e18"}})
    [f] = book.verdict("csv")["findings"]
    assert f["code"] == "value.out_of_range" and f["column"] == "Flat Extra Term (Years)"


def test_variant_key_fits_integer_field():
    from avk.products.unit_linked.features import VARIANT_FIELDS, rule_findings

    rule = next(r for r in VARIANT_FIELDS if r.name == "variant_id")
    [f] = rule_findings(pl.DataFrame({"variant_id": [1e20]}), (rule,), "ul_variants")
    assert f.code == "basis.invalid_table" and f.column == "variant_id" and not f.sample


@formats
@pytest.mark.parametrize("table", ["mortality", "mortality_charges_ul"])
@pytest.mark.parametrize(
    ("start", "first_age", "refused"),
    [("2011-12-31", 41, False), ("2025-12-31", 27, False), ("2025-12-31", 28, True)],
)
def test_unit_linked_attained_age_floor(
    policy_book, tmp_path, table, start, first_age, refused, source, batch
):
    book = policy_book(tmp_path, UL, 1).set(
        {
            AGE: {0: "27"},
            "Date of Birth": {0: f"{int(start[:4]) - 27}{start[4:]}"},
            "Policy Start Date": {0: start},
            "Status Date": {0: start},
            "Policy Term (Years)": {0: "25"},
        }
    )
    trim_age_table(book, table, first_age)
    findings = book.verdict(source, batch)["findings"]
    errors = [f["code"] for f in findings if f["severity"] == "error"]
    assert errors == (["basis.age_outside_table"] if refused else [])


def trim_age_table(book, table, first_age):
    path = book.config["Inputs"]["Replace"][table]["Path"]
    pl.read_csv(path).filter(pl.col("age") >= first_age).write_csv(path)


@formats
def test_participating_mortality_clamps(policy_book, tmp_path, source, batch):
    book = policy_book(tmp_path, PAR, 4)
    trim_age_table(book, "mortality", 60)
    assert not [f for f in book.verdict(source, batch)["findings"] if f["severity"] == "error"]


def test_unknown_fund_is_redacted(policy_book, tmp_path):
    book = policy_book(tmp_path, UL, 4)
    path = book.config["Inputs"]["Replace"][HOLDINGS_TABLE]["Path"]
    code = "SYNTHETIC_UNKNOWN_FUND"
    pl.read_csv(path).with_columns(
        pl.when(pl.int_range(pl.len()) == 0)
        .then(pl.lit(code))
        .otherwise(pl.col("Fund Code"))
        .alias("Fund Code")
    ).write_csv(path)
    with pytest.raises(InputError) as caught:
        check(book.write("csv"))
    [finding] = caught.value.findings
    assert finding.code == "basis.unknown_key"
    assert finding.observed == code
    assert code not in str(finding.to_dict(reveal=False))


@formats
@pytest.mark.parametrize(
    ("units", "allocation", "code", "column", "row"),
    [
        (None, "2", "value.missing", "Units", 1),
        ("0", "NaN", "value.not_numeric", "Premium Allocation", 2),
    ],
)
def test_holdings_early_returns(
    policy_book, tmp_path, units, allocation, code, column, row, source, batch
):
    book = policy_book(tmp_path, UL, 6)
    path = book.config["Inputs"]["Replace"][HOLDINGS_TABLE]["Path"]
    pl.read_csv(path, infer_schema_length=0).with_columns(
        pl.when(pl.int_range(pl.len()) == 0)
        .then(pl.lit(units))
        .otherwise(pl.col("Units"))
        .alias("Units"),
        pl.when(pl.int_range(pl.len()) == 1)
        .then(pl.lit(allocation))
        .otherwise(pl.col("Premium Allocation"))
        .alias("Premium Allocation"),
    ).write_csv(path)
    [finding] = book.verdict(source, batch)["findings"]
    assert (finding["code"], finding["column"], finding["row"]) == (code, column, row)


@both
@formats
def test_snapshot_date_precedes_maturity(policy_book, tmp_path, product, source, batch):
    book = policy_book(tmp_path, product, 4)
    age = int(book.frame[AGE][0])
    book.set(
        {
            "Policy Start Date": {0: "1990-01-01"},
            "Date of Birth": {0: f"{1990 - age}-01-01"},
            "Valuation Date": {3: "2025-12-30"},
        }
    )
    [finding] = book.verdict(source, batch)["findings"]
    assert (finding["code"], finding["column"], finding["row"]) == (
        "fields.dates",
        "Valuation Date",
        4,
    )


@formats
@pytest.mark.parametrize("fault", ["allocation", "fund"])
def test_recognition_keeps_holding_source_row(policy_book, tmp_path, fault, source, batch):
    from avk.runs.check import _check_single

    book = policy_book(tmp_path, UL, 4)
    book.config["Run_Type"] = "IFRS17"
    age = int(book.frame[AGE][3])
    book.set(
        {
            "Policy Start Date": {3: "2026-01-01"},
            "Status Date": {3: "2026-01-01"},
            "Date of Birth": {3: f"{2026 - age}-01-01"},
            "Policy Status": {3: "0"},
            "Measurement Model": {3: "VFA"},
            "Paid Up Sum Assured": {3: "0"},
        }
    )
    path = book.config["Inputs"]["Replace"][HOLDINGS_TABLE]["Path"]
    column = "Premium Allocation" if fault == "allocation" else "Fund Code"
    value = "2" if fault == "allocation" else "SYNTHETIC_UNKNOWN"
    holdings = pl.read_csv(path, infer_schema_length=0)
    holdings = (
        holdings.unique(ID, keep="first", maintain_order=True)
        .sort(ID)
        .with_columns(pl.lit("1").alias("Premium Allocation"))
    )
    holdings.with_columns(
        pl.when(pl.col(ID) == book.frame[ID][3])
        .then(pl.lit(value))
        .otherwise(pl.col(column))
        .alias(column)
    ).write_csv(path)
    with pytest.raises(InputError) as caught:
        _check_single(book.write(source, batch), recognition=True)
    findings = caught.value.findings
    codes = (
        {"value.out_of_range", "companion.mismatch"}
        if fault == "allocation"
        else {"basis.unknown_key"}
    )
    assert {f.code for f in findings} == codes and len(findings) == len(codes)
    [finding] = [f for f in findings if f.column == column]
    assert (finding.row, finding.policy_id, finding.observed) == (4, book.frame[ID][3], value)


@formats
@pytest.mark.parametrize("first_age", [26, 27])
def test_future_start_age_floor(policy_book, tmp_path, first_age, source, batch):
    from avk.runs.check import _check_single

    book = policy_book(tmp_path, UL, 1).set(
        {
            AGE: {0: "27"},
            "Policy Start Date": {0: "2026-01-01"},
            "Status Date": {0: "2026-01-01"},
            "Date of Birth": {0: "1999-01-01"},
            "Policy Status": {0: "0"},
            "Measurement Model": {0: "VFA"},
            "Paid Up Sum Assured": {0: "0"},
        }
    )
    book.config["Run_Type"] = "IFRS17"
    trim_age_table(book, "mortality", first_age)
    config = book.write(source, batch)
    if first_age == 26:
        _check_single(config, recognition=True)
    else:
        with pytest.raises(InputError) as caught:
            _check_single(config, recognition=True)
        [finding] = caught.value.findings
        assert finding.code == "basis.age_outside_table"


def test_strategy_messages_without_active_strategies():
    from avk.products.unit_linked.strategies import strategy_policy_messages

    assert strategy_policy_messages(pl.DataFrame({"Strategy_Mode": [0]})) == []
