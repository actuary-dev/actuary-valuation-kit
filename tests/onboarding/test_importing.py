import json
from zipfile import ZipFile

import polars as pl
import pytest
import xlsxwriter

from avk.onboarding.contracts import PolicyContract, policy_contract
from avk.onboarding.converting import convert
from avk.onboarding.importing import verify_import, write_import
from avk.onboarding.mapping import answer, confirm
from avk.onboarding.proposal import propose
from avk.onboarding.reading import read_source
from avk.onboarding.totals import Control, control_results, reconcile
from avk.runtime.errors import InputError
from tests.onboarding.test_converting import DATE, legacy


def _write_extract(path, frame, edit):
    with xlsxwriter.Workbook(path) as workbook:
        sheet = workbook.add_worksheet("Policies")
        sheet.write_row(0, 0, frame.columns)
        for row, values in enumerate(frame.iter_rows(), 1):
            sheet.write_row(row, 0, values)
        edit(workbook, sheet)


@pytest.mark.parametrize("verify_old_import", [False, True])
def test_excel_decimal_comma_only_applies_to_text(tmp_path, verify_old_import):
    sample, mapping = legacy(["0001", "0002"], SUM_INS=["1.234", "1,234"])
    mapping = answer(mapping, "Sum Assured", number_format="decimal_comma", scale="1")
    mapping = confirm(mapping, "Reviewer", ())
    col = sample.frame.columns.index("SUM_INS")
    source = tmp_path / "extract.xlsx"
    _write_extract(source, sample.frame, lambda _, sheet: sheet.write_number(1, col, 1.234))
    out = tmp_path / "import"
    if verify_old_import:
        # An older import treated both cells as text, including in its recorded totals.
        text_only = tmp_path / "text.xlsx"
        _write_extract(text_only, sample.frame, lambda *_: None)
        write_import(text_only, mapping, out, DATE)
        extract = read_source(source)
        record_path = out / "import.json"
        record = json.loads(record_path.read_bytes())
        record["source"].update(sha256=extract.sha256, size=extract.size)
        record_path.write_text(json.dumps(record), encoding="utf-8")
        assert verify_import(out).ok
        verification = verify_import(out, source)
        assert not verification.ok
        assert any(
            "policies_term" in message and "Sum Assured" in message and "data row 1" in message
            for message in verification.problems
        )
    else:
        result = write_import(source, mapping, out, DATE)
        assert pl.read_parquet(result.policy_file)["Sum Assured"].to_list() == [1.234, 1.234]
        assert verify_import(out, source).ok


def test_excel_percent_cells_keep_the_mapped_unit(tmp_path):
    source = tmp_path / "extract.xlsx"
    with xlsxwriter.Workbook(source) as workbook:
        sheet = workbook.add_worksheet()
        sheet.write("A1", "Rate")
        sheet.write_number("A2", 0.085, workbook.add_format({"num_format": "0.00%"}))
        sheet.write_number("A3", 12.5)
        sheet.write_string("A4", "8,5%")
    extract = read_source(source)
    product = policy_contract("CREDIT_LIFE")
    fields = tuple(f for f in product.fields if f.name == "Interest Rate")
    contract = PolicyContract(product.product, product.policy_table, fields, (), ())
    mapping, _ = propose(extract, contract.product)
    mapping = answer(
        mapping, "Interest Rate", source="Rate", unit="percent", number_format="decimal_comma"
    )
    percent = convert(extract, mapping, contract, DATE)
    assert percent.frame["Interest Rate"].to_list() == pytest.approx([0.00085, 0.125, 0.085])
    fraction = convert(extract, answer(mapping, "Interest Rate", unit="fraction"), contract, DATE)
    assert fraction.frame["Interest Rate"][0] == 0.085


@pytest.mark.parametrize(
    ("cache", "mapped"),
    [
        ("recalculate", True),
        ("missing", True),
        ("recalculate", False),
        ("missing", False),
        ("saved", True),
    ],
)
def test_excel_only_refuses_unreliable_formulas_in_mapped_columns(tmp_path, cache, mapped):
    sample, mapping = legacy(["0001", "0002"], SUM_INS=["100", "100"])
    column = "SUM_INS" if mapped else "Unused"
    frame = sample.frame.with_columns(pl.lit("100").alias(column))
    mapping = mapping.model_copy(update={"source_columns": tuple(frame.columns)})
    mapping = confirm(mapping, "Reviewer", ())
    col = frame.columns.index(column)
    source = tmp_path / "extract.xlsx"

    def formulas(workbook, sheet):
        if cache != "recalculate":
            workbook.set_calc_mode("manual")
        for row in (1, 2):
            if cache == "saved":
                sheet.write_formula(row, col, "=50+50", value=100)
            else:
                sheet.write_formula(row, col, "=50+50")

    _write_extract(source, frame, formulas)
    if cache == "missing":
        original = source.rename(tmp_path / "original.xlsx")
        with ZipFile(original) as old, ZipFile(source, "w") as new:
            for name in old.namelist():
                content = old.read(name)
                if name == "xl/worksheets/sheet1.xml":
                    content = content.replace(b"</f><v>0</v>", b"</f><v/>")
                new.writestr(name, content)

    out = tmp_path / "import"
    if mapped and cache != "saved":
        with pytest.raises(InputError) as refused:
            write_import(source, mapping, out, DATE)
        message = str(refused.value)
        assert all(word in message for word in ("Policies", "SUM_INS", "2 formula", "C2"))
        assert all(word in message.lower() for word in ("open", "excel", "save", "import again"))
        assert not out.exists()
    else:
        result = write_import(source, mapping, out, DATE)
        assert pl.read_parquet(result.policy_file)["Sum Assured"].to_list() == [10_000_000.0] * 2
        assert verify_import(out, source).ok


@pytest.mark.parametrize(("date1904", "day"), [(False, 43831), (True, 42369)])
def test_excel_date_uses_the_serial_day_near_midnight(tmp_path, date1904, day):
    sample, mapping = legacy(["0001"])
    mapping = answer(mapping, "Policy Start Date", date_formats=("%Y-%m-%d %H:%M:%S",))
    mapping = confirm(mapping, "Reviewer", ())
    source = tmp_path / "extract.xlsx"

    def late_date(workbook, sheet):
        workbook.date_1904 = date1904
        fmt = workbook.add_format({"num_format": "yyyy-mm-dd hh:mm:ss.000"})
        sheet.write_number("B2", day + 86399.8 / 86400, fmt)

    _write_extract(source, sample.frame, late_date)
    result = write_import(source, mapping, tmp_path / "import", DATE)
    start = pl.read_parquet(result.policy_file)["Policy Start Date"].item()
    assert start.isoformat() == "2020-01-01"


def test_totals_reconcile_source_and_written_groups():
    source, mapping = legacy(
        ["000123", "0123", None, "L"],
        PREM=["100", "200", "300", "400"],
        PREM_MODE=["M", "A", "M", "M"],
        STAT=["IF", "IF", "IF", "L"],
    )
    contract = policy_contract("TERM")
    converted = convert(source, mapping, contract, DATE)
    totals = reconcile(source, mapping, contract, converted, converted.frame)
    premium = next(t for t in totals if t.field == "Premium Amount")
    assert (premium.source, premium.excluded, premium.rejected, premium.accepted) == (
        1000,
        400,
        300,
        300,
    )
    assert premium.written == pytest.approx(1342.857142857143)
    assert [(g.rows, g.source) for g in premium.groups] == [(1, 200), (1, 100)]
    assert premium.ties
    assert totals[0].written == 2
    matched, failed = control_results(totals, [Control("rows", 4), Control("Premium Amount", 999)])
    assert matched.ties and not failed.ties and failed.difference == 1


def test_write_verify_and_refuse_failed_control(tmp_path):
    from avk.onboarding.importing import verify_import, write_import
    from avk.onboarding.mapping import confirm
    from avk.onboarding.proposal import open_questions
    from avk.onboarding.reading import read_source
    from avk.runtime.errors import InputError

    sample, mapping = legacy(["000123", "0123", "123", None], PREM=["100", "200", "300", "600"])
    path = tmp_path / "legacy.csv"
    sample.frame.write_csv(path)
    original = path.read_bytes()
    source = read_source(path)
    mapping = confirm(mapping, "Reviewer", open_questions(source, mapping))
    out = tmp_path / "import"
    with pytest.raises(InputError, match="control"):
        write_import(path, mapping, out, DATE, [Control("rows", 6)], "Footer")
    assert list(tmp_path.iterdir()) == [path]
    result = write_import(path, mapping, out, DATE, accept_rejected="Footer")
    assert result.policy_file.is_file()
    assert verify_import(out, path).ok
    assert path.read_bytes() == original
    second = write_import(path, mapping, tmp_path / "second", DATE, accept_rejected="Footer")
    assert second.policy_file.read_bytes() == result.policy_file.read_bytes()
    assert "000123" not in (out / "import.json").read_text()
    result.policy_file.write_bytes(b"changed")
    assert not verify_import(out).ok


def test_source_change_during_write_leaves_no_bundle(tmp_path, monkeypatch):
    import polars as pl

    from avk.onboarding.importing import write_import
    from avk.onboarding.mapping import confirm
    from avk.onboarding.reading import read_source
    from avk.runtime.errors import InputError

    sample, mapping = legacy(["000123", "0123", "123"])
    path = tmp_path / "legacy.csv"
    sample.frame.write_csv(path)
    source = read_source(path)
    mapping = confirm(mapping, "Reviewer", ())
    parquet = pl.DataFrame.write_parquet

    def change_source(frame, *args, **kwargs):
        parquet(frame, *args, **kwargs)
        path.write_bytes(path.read_bytes() + b"\n")

    monkeypatch.setattr(pl.DataFrame, "write_parquet", change_source)
    with pytest.raises(InputError, match="changed during"):
        write_import(source.path, mapping, tmp_path / "out", DATE)
    assert list(tmp_path.iterdir()) == [path]


def test_twenty_thousand_rows_and_a_footer_reconcile(tmp_path):
    from avk.onboarding.importing import preview_import
    from avk.onboarding.reading import read_source

    ids = [f"{n:07}" for n in range(20_000)] + [None]
    sample, mapping = legacy(ids)
    path = tmp_path / "large.csv"
    lines = sample.frame.write_csv().splitlines()
    lines.insert(2, "")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = preview_import(read_source(path), mapping, DATE, [Control("rows", 20_001)])
    assert (result.rows.source, result.rows.blank, result.rows.written, result.rows.rejected) == (
        20_002,
        1,
        20_000,
        1,
    )
    assert result.rejections[0].first_row == 20_002
    assert result.controls[0].ties and all(total.ties for total in result.totals)
    assert len(result.examples) <= 8
    assert all(example.avk["Policy Number"].startswith("•••") for example in result.examples)


def test_messages_name_rows_and_never_policies(tmp_path):
    from avk.onboarding.importing import write_import
    from avk.onboarding.mapping import confirm
    from avk.onboarding.reading import read_source
    from avk.runtime.errors import InputError

    sample, mapping = legacy(["SECRET-001", "SECRET-002", "SECRET-002"])
    path = tmp_path / "legacy.csv"
    sample.frame.write_csv(path)
    read_source(path)
    mapping = confirm(mapping, "Reviewer", ())
    with pytest.raises(InputError) as refused:
        write_import(path, mapping, tmp_path / "new" / "folder", DATE)
    assert str(refused.value).startswith("2 row(s) rejected, first at data row 2.")
    assert "SECRET" not in str(refused.value)
    written = write_import(path, mapping, tmp_path / "new" / "folder", DATE, accept_rejected="Copy")
    record = (written.folder / "import.json").read_text(encoding="utf-8")
    assert "SECRET" not in record and str(tmp_path) not in record.replace("\\\\", "\\")
    assert (written.folder / "rejected.csv").read_text(encoding="utf-8").count("SECRET-002") == 2
