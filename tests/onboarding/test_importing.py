import pytest

from avk.onboarding.contracts import policy_contract
from avk.onboarding.converting import convert
from avk.onboarding.totals import Control, control_results, reconcile
from tests.onboarding.test_converting import DATE, legacy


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
