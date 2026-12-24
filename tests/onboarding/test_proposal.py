from dataclasses import replace
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from avk.demo.generate import book
from avk.onboarding.mapping import answer, confirm, load_mapping, save_mapping
from avk.onboarding.profiling import profile
from avk.onboarding.proposal import open_questions, propose, with_source_columns
from avk.onboarding.source import SourceOptions, SourceTable
from avk.runtime.errors import InputError


def table(frame):
    names = tuple(frame.columns)
    rows = pl.Series(range(1, frame.height + 1), dtype=pl.UInt32)
    return SourceTable(
        Path("book.csv"),
        "csv",
        100,
        "",
        SourceOptions(),
        names,
        names,
        frame,
        rows,
        frame.height,
        0,
    )


def question(questions, field, kind):
    return next(q for q in questions if q.field == field and q.kind == kind)


def test_legacy_headers_explain_matches_and_suggest_codes():
    names = "POL_NO DOC SUM_INS PREM PREM_MODE PPT TERM_MTHS AGE_LBD SEX SMK CHNL STAT CCY"
    frame = pl.DataFrame(
        dict(
            zip(
                names.split(),
                [
                    ["0000891", "1234567"],
                    ["13/04/2020", "09/10/2020"],
                    ["200", "100"],
                    ["10", "20"],
                    ["M", "Q"],
                    ["10", "20"],
                    ["120", "360"],
                    ["25", "32"],
                    ["M", "F"],
                    ["N", "Y"],
                    ["0", "1"],
                    ["IF", "L"],
                    ["INR", "INR"],
                ],
                strict=True,
            )
        )
    )
    m, qs = propose(table(frame), "TERM")
    assert not m.unused
    for k, v in m.fields.items():
        if k != "Product Code":
            assert v.match == "alias" and v.reason and not v.confirmed
            question(qs, k, "confirm")
    assert question(qs, "Policy Term (Years)", "unit").suggested == "months"
    assert "360" in question(qs, "Policy Term (Years)", "unit").reason
    assert "PREM" in question(qs, "Premium Amount", "unit").prompt
    assert question(qs, "Premium Amount", "scale").suggested == "1"
    assert question(qs, "Policy Start Date", "confirm").suggested == "%d/%m/%Y"
    assert "1 of 2" in question(qs, "Policy Start Date", "confirm").reason
    codes = question(qs, "Premium Frequency", "codes")
    assert {o.value: o.suggested for o in codes.options} == {"M": 12, "Q": 4}
    assert not m.fields["Premium Frequency"].codes
    assert m.fields["Gender"].codes["M"] == "M"
    assert "0000891" not in repr(qs)


@pytest.mark.parametrize(
    "names",
    [["PREM", "Premium Amount"], ["PREMIUM (column 4)"], ["PREM (column 1)", "PREM (column 2)"]],
)
def test_competing_or_duplicate_headers_are_never_decided(names):
    m, qs = propose(table(pl.DataFrame(dict.fromkeys(names, ["200"]))), "TERM")
    assert m.fields["Premium Amount"].source is None
    q = question(qs, "Premium Amount", "column")
    assert {o.value for o in q.options} == set(names)
    assert q.suggested is None


def test_unused_candidates_and_contradictions():
    source = table(
        pl.DataFrame(
            {
                "unknown": ["a", "b"],
                "Sum Assured": ["10", "bad"],
                "policy_start.date": ["2020-02-01", "2021-03-01"],
            }
        )
    )
    m, qs = propose(source, "TERM")
    assert m.fields["Policy Start Date"].match == "normalised"
    q = question(qs, "Policy Number", "column")
    assert q.suggested is None and "distinct" in q.options[0].evidence
    q = question(qs, "Sum Assured", "column")
    assert "1" in q.reason and "row 2" in q.reason and "bad" not in repr(q)


@pytest.mark.parametrize(
    ("dates", "suggested"),
    [
        (["01/02/2020", "02/03/2019"], None),
        (["14/02/2020", "2019-03-01"], ("%d/%m/%Y", "%Y-%m-%d")),
        (["01/02/2020", "2019-03-01"], None),
        (["31/12/99"], None),
    ],
)
def test_date_decisions(dates, suggested):
    source = table(pl.DataFrame({"Policy Start Date": dates}))
    m, qs = propose(source, "TERM")
    q = question(qs, "Policy Start Date", "date_format")
    assert q.suggested == suggested
    if dates[0] == "31/12/99":
        assert "pivot" in q.reason
        m = answer(m, q.field, date_formats=("%d/%m/%y",), confirmed=True)
        question(open_questions(source, m), q.field, "date_format")
        m = answer(m, q.field, century_pivot=1950, confirmed=True)
        assert not [x for x in open_questions(source, m) if x.field == q.field]
    elif dates[0] == "01/02/2020":
        assert "1" in q.reason or "2" in q.reason


@pytest.mark.parametrize(
    ("value", "formats"),
    [
        ("12,50", {"decimal_comma"}),
        ("1,234", {"comma_thousands", "decimal_comma"}),
        ("1,23,456.50", {"indian"}),
        ("1,234.50", {"comma_thousands"}),
        ("1.234,56", {"decimal_comma"}),
        ("1234.5", {"plain"}),
        ("inf", set()),
    ],
)
def test_number_formats(value, formats):
    source = table(pl.DataFrame({"Sum Assured": [value]}))
    assert set(profile(source)["Sum Assured"].number_formats) == formats
    if len(formats) > 1:
        q = question(propose(source, "TERM")[1], "Sum Assured", "number_format")
        assert {o.value for o in q.options} == formats and q.suggested is None


def test_profile_counts_extrema_and_types():
    source = table(
        pl.DataFrame(
            {
                "text": ["001", "001", "$50", "2%", " ", None],
                "num": [0, 1, 2, 3, 4, 5],
                "date": [date(2020, 1, 1)] * 6,
                "serial": ["1", "109574"] * 3,
            }
        )
    )
    p = profile(replace(source, format="parquet"))
    t = p["text"]
    assert (
        t.non_blank,
        t.blank,
        t.distinct,
        t.leading_zeroes,
        t.percent_signs,
        t.currency_symbols,
    ) == (4, 2, 3, 2, 1, 1)
    assert t.values["001"] == 2
    assert p["num"].all_distinct and (p["num"].number_min, p["num"].number_max) == (0, 5)
    assert p["date"].date_min == p["date"].date_max == date(2020, 1, 1)
    assert p["serial"].date_formats == ("excel_serial",)
    assert not profile(table(pl.DataFrame({"a": range(51)})))["a"].values


def test_identifier_risks_are_counted_and_masked():
    frame = pl.DataFrame({"Policy Number": ["00123456", "123456", "123456"]})
    src = table(frame)
    q = question(propose(src, "TERM")[1], "Policy Number", "identifier")
    assert "zero" in q.reason and "duplicate" in q.reason and "123456" not in repr(q)
    for numeric_source in (
        replace(src, format="xlsx", number_formats={"Policy Number": ("General",)}),
        replace(table(pl.DataFrame({"Policy Number": [123456]})), format="parquet"),
    ):
        q = question(propose(numeric_source, "TERM")[1], "Policy Number", "identifier")
        assert "numeric" in q.reason and "123456" not in repr(q)


def test_instalment_requires_a_basis_factor_for_each_frequency():
    source = table(
        pl.DataFrame({"Premium Amount": ["100", "200"], "Premium Frequency": ["12", "4"]})
    )
    m, _ = propose(source, "TERM")
    m = answer(m, "Premium Amount", unit="instalment", modal_factors={"12": 0.0875})
    assert "4" in str(question(open_questions(source, m), "Premium Amount", "modal_factors"))
    m = answer(m, "Premium Amount", modal_factors={"12": 0.0875, "4": 0.2575})
    assert not [q for q in open_questions(source, m) if q.kind == "modal_factors"]


def test_confirm_and_reuse_next_month(tmp_path):
    source = table(book("TERM", 20, 209).cast(pl.String))
    m, qs = propose(source, "TERM", "Main")
    assert m.fields["Policy Number"].confirmed
    assert not m.fields["Premium Amount"].confirmed
    with pytest.raises(InputError):
        confirm(m, "Jane", qs)
    for field, unit in [
        ("Policy Term (Years)", "years"),
        ("Premium Payment Term", "years"),
        ("Age at Policy Start", "completed"),
        ("Premium Amount", "annual"),
    ]:
        m = answer(m, field, unit=unit, confirmed=True)
    for field in ("Sum Assured", "Premium Amount"):
        m = answer(m, field, scale="1", confirmed=True)
    m = answer(m, "Policy Start Date", confirmed=True)
    m = answer(m, "Policy Status", confirmed=True)
    m = answer(m, "Currency", constant="INR", confirmed=True)
    assert open_questions(source, m) == ()
    with pytest.raises(InputError):
        confirm(m, " ", ())
    saved = load_mapping(save_mapping(confirm(m, "Jane", ()), tmp_path))
    assert saved.confirmed_by == "Jane" and saved.confirmed_at
    assert open_questions(source, saved) == ()
    changed = table(source.frame.with_columns(pl.lit("L").alias("Policy Status")))
    qs = open_questions(changed, saved)
    assert len(qs) == 1 and qs[0].kind == "codes" and [o.value for o in qs[0].options] == ["L"]
    excluded = answer(saved, "Policy Status", exclude={"L": "Lapsed"}, confirmed=True)
    assert not open_questions(changed, excluded)
    missing = table(source.frame.drop("Gender"))
    assert [q.kind for q in open_questions(missing, saved)] == ["column"]
    extra = table(source.frame.with_columns(pl.lit("A").alias("Region")))
    qs = open_questions(extra, saved)
    assert len(qs) == 1 and qs[0].kind == "confirm" and "Region" in repr(qs[0])
    reviewed = with_source_columns(extra, saved)
    assert "Region" in reviewed.unused and not open_questions(extra, reviewed)


def test_one_premium_name_cannot_decide_between_two_rider_premiums():
    src = table(pl.DataFrame({"PREM": ["125"]}))
    m, qs = propose(src, "DISABILITY_RIDER")
    for name in ("Rider Premium", "Base Premium"):
        assert m.fields[name].source is None
        q = question(qs, name, "column")
        assert q.options[0].value == "PREM" and "competing" in q.reason


def test_conflicting_mixed_date_set_cannot_be_confirmed():
    src = table(pl.DataFrame({"DOC": ["13/01/2021", "01/13/2021", "01/03/2021"]}))
    m, qs = propose(src, "TERM")
    assert "1 date" in question(qs, "Policy Start Date", "date_format").reason
    m = answer(m, "Policy Start Date", confirmed=True, date_formats=("%d/%m/%Y", "%m/%d/%Y"))
    assert "1 date" in question(open_questions(src, m), "Policy Start Date", "date_format").reason


def test_bad_date_counts_and_blank_cells():
    src = table(pl.DataFrame({"Policy Start Date": ["2020-01-15", None, "bad-date"]}))
    q = question(propose(src, "TERM")[1], "Policy Start Date", "date_format")
    assert "1" in q.reason and "row 3" in q.reason and "bad-date" not in repr(q)


def test_credit_identifier_uses_its_own_contract_field():
    src = table(pl.DataFrame({"Policy ID": ["00120", "120"]}))
    question(propose(src, "CREDIT_LIFE")[1], "Policy ID", "identifier")


def test_new_code_suggestions_are_field_specific():
    src = table(pl.DataFrame({"Gender": ["M"], "Premium Frequency": ["M"]}))
    m, _ = propose(src, "TERM")
    m = answer(m, "Gender", codes={})
    qs = open_questions(src, m)
    assert question(qs, "Gender", "codes").options[0].suggested == "Male"
    assert question(qs, "Premium Frequency", "codes").options[0].suggested == 12


def test_accepted_grouping_remains_valid_on_smaller_amounts():
    src = table(pl.DataFrame({"Sum Assured": ["1,234"]}))
    m, _ = propose(src, "TERM")
    m = answer(m, "Sum Assured", number_format="comma_thousands", scale="1", confirmed=True)
    smaller = table(pl.DataFrame({"Sum Assured": ["230.00"]}))
    assert not [q for q in open_questions(smaller, m) if q.field == "Sum Assured"]


def test_currency_must_be_single_and_status_needs_an_answer():
    src = table(pl.DataFrame({"Currency": ["INR", "USD"]}))
    m, _ = propose(src, "TERM")
    m = answer(m, "Currency", confirmed=True)
    question(open_questions(src, m), "Currency", "currency")
    m = answer(m, "Currency", codes={"INR": "INR"}, exclude={"USD": "Separate book"})
    with pytest.raises(InputError, match="Policy Status"):
        answer(m, "Policy Status", absent=True)
    m = answer(m, "Policy Status", constant=1, confirmed=True)
    assert not [q for q in open_questions(src, m) if q.kind in ("currency", "status")]


def test_date_shapes_are_checked_before_parsing():
    examples = {
        "%d-%m-%Y": "31-12-2020",
        "%m-%d-%Y": "12-31-2020",
        "%d.%m.%Y": "31.12.2020",
        "%d-%b-%Y": "31-Dec-2020",
        "%d %b %Y": "31 Dec 2020",
        "%d/%b/%Y": "31/Dec/2020",
        "%Y%m%d": "20201231",
        "%d%m%Y": "31122020",
        "%Y/%m/%d": "2020/12/31",
        "%d/%m/%y": "31/12/20",
        "%m/%d/%y": "12/31/20",
        "%d-%b-%y": "31-Dec-20",
        "%b %d, %Y": "Dec 31, 2020",
        "%Y-%m-%d %H:%M:%S": "2020-12-31 10:12:13",
        "%Y-%m-%dT%H:%M:%S": "2020-12-31T10:12:13",
    }
    profiles = profile(table(pl.DataFrame({k: [v] for k, v in examples.items()})))
    for fmt, p in profiles.items():
        assert p.date_formats == (fmt,)
        if "%y" not in fmt:
            assert p.date_min == date(2020, 12, 31)


@pytest.mark.parametrize(
    ("terms", "suggested"), [(["10", "20"], "years"), (["120", "240"], "months"), (["60"], None)]
)
def test_term_units_are_suggested_only_when_the_values_show_them(terms, suggested):
    src = table(pl.DataFrame({"Policy Term (Years)": terms}))
    q = question(propose(src, "TERM")[1], "Policy Term (Years)", "unit")
    assert q.suggested == suggested


NAMES = {
    "Policy Number": ["Contract Ref", "Policy No", "POL_NO", "Certificate Number"],
    "Policy Start Date": ["Commencement", "Issue Date", "Risk Commencement Date", "Effective Date"],
    "Policy Term (Years)": ["Cover Term", "Benefit Term", "Policy Term"],
    "Premium Payment Term": ["Pay Term", "PPT", "Premium Paying Term"],
    "Sum Assured": ["Face Amount", "Sum Insured", "Coverage Amount", "Basic Sum Assured"],
    "Premium Amount": ["Modal Prem", "Instalment Premium", "Premium"],
    "Premium Frequency": ["Pay Mode", "Payment Frequency", "Mode of Payment"],
    "Distribution Channel": ["Sales Channel", "Channel"],
    "Age at Policy Start": ["Entry Age", "Issue Age", "Age at Entry"],
    "Gender": ["Sex", "Gender Code"],
    "Smoking Status": ["Smoker", "Tobacco Use"],
}
VALUES = {
    "Policy Number": ["KL-1", "KL-2"],
    "Policy Start Date": ["14/02/2020", "15/03/2021"],
    "Gender": ["M", "F"],
    "Smoking Status": ["Y", "N"],
    "Premium Frequency": ["Semi-Annual", "Monthly"],
}


@pytest.mark.parametrize(
    ("field", "header"), [(field, header) for field, headers in NAMES.items() for header in headers]
)
def test_names_people_use_are_known_and_still_asked(field, header):
    m, qs = propose(table(pl.DataFrame({header: VALUES.get(field, ["10", "20"])})), "TERM")
    assert m.fields[field].source == header
    assert m.fields[field].match in ("normalised", "alias") and not m.fields[field].confirmed
    assert any(q.field == field for q in qs)
    assert [k for k, v in m.fields.items() if v.source] == [field]


def test_a_near_name_is_a_guess_that_waits_for_an_answer():
    frame = pl.DataFrame(
        {"Basic_Sum_Insured_INR": ["10", "20"], "Comencement Dte": ["14/02/2020"] * 2}
    )
    m, qs = propose(table(frame), "TERM")
    for field, column in zip(("Sum Assured", "Policy Start Date"), frame.columns, strict=True):
        assert (m.fields[field].source, m.fields[field].match) == (column, "likely")
        assert not m.fields[field].confirmed and "looks like" in m.fields[field].reason
        assert question(qs, field, "confirm")


@pytest.mark.parametrize(
    "columns",
    [
        {"Sum Insured A": ["1", "2"], "Sum Insured B": ["1", "2"]},  # two equally near
        {"Sum Insured Text": ["low", "high"]},  # the values do not fit
        {"Region": ["1", "2"]},
    ],
)
def test_an_unclear_guess_is_not_made(columns):
    m, qs = propose(table(pl.DataFrame(columns)), "TERM")
    assert m.fields["Sum Assured"].source is None
    assert question(qs, "Sum Assured", "column")


@pytest.mark.parametrize(
    ("dates", "fmt"),
    [
        (["14 February 2020", "1 March 2021"], "%d %B %Y"),
        (["February 14, 2020", "March 1, 2021"], "%B %d, %Y"),
    ],
)
def test_long_month_names_are_read(dates, fmt):
    m, _ = propose(table(pl.DataFrame({"Issue Date": dates})), "TERM")
    assert m.fields["Policy Start Date"].date_formats == (fmt,)
