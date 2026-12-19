import tempfile

import pytest
import xlsxwriter

from avk.cli import main
from avk.demo.generate import generate
from tests.onboarding.test_converting import legacy


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_import_commands_from_proposal_to_run_file(tmp_path, extension, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    source, _ = legacy(["000123", "0123", "123"], PREM_MODE=["A"] * 3)
    path = tmp_path / f"source.{extension}"
    if extension == "csv":
        source.frame.write_csv(path)
    else:
        with xlsxwriter.Workbook(path) as workbook:
            sheet = workbook.add_worksheet("Policies")
            sheet.write_row(0, 0, source.columns)
            for i, row in enumerate(source.frame.iter_rows(), 1):
                sheet.write_row(i, 0, row)
    draft = tmp_path / "mapping.json"
    assert (
        main(["import", "propose", str(path), "--product", "TERM", "--out", str(draft), "--json"])
        == 0
    )
    edits = {
        "Policy Number": [],
        "Policy Start Date": ["--dates", "%d/%m/%Y"],
        "Policy Term (Years)": ["--unit", "months"],
        "Premium Payment Term": ["--unit", "years"],
        "Age at Policy Start": ["--unit", "completed"],
        "Sum Assured": ["--scale", "lakh"],
        "Premium Amount": ["--unit", "annual", "--scale", "1"],
        "Premium Frequency": ["--code", "A=1"],
        "Distribution Channel": [],
        "Gender": [],
        "Smoking Status": ["--code", "N=NS"],
        "Policy Status": ["--code", "IF=1"],
        "Currency": [],
    }
    for field, options in edits.items():
        assert main(["import", "set", str(draft), field, *options]) == 0
    saved = tmp_path / "saved"
    assert (
        main(
            [
                "import",
                "confirm",
                str(path),
                "--mapping",
                str(draft),
                "--by",
                "Actuary",
                "--save",
                str(saved),
            ]
        )
        == 0
    )
    mapping = next(saved.rglob("v1.json"))
    out = tmp_path / "imported"
    common = [str(path), "--mapping", str(mapping), "--date", "2025-12-31", "--control", "rows=3"]
    assert main(["import", "preview", *common, "--json"]) == 0
    assert main(["import", "write", *common, "--out", str(out)]) == 0
    assert main(["import", "verify", str(out), "--source", str(path), "--json"]) == 0
    run = generate(tmp_path / "demo", "TERM", 2, 1)
    assert (
        main(
            [
                "import",
                "use",
                str(out),
                "--run-file",
                str(run),
                "--out",
                str(tmp_path / "new.json"),
                "--allow-demo-basis",
            ]
        )
        == 0
    )


def test_guide_walkthrough_and_valuation_results(tmp_path, monkeypatch):
    import shlex
    from pathlib import Path

    guide = Path("docs/inputs/importing-policies.md").read_text(encoding="utf-8")
    block = guide.split("```sh\n")[1].split("```")[0]
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for line in block.splitlines():
        assert main(shlex.split(line)[1:]) == 0, line
    assert main(["run", "book/valuation.json"]) == 0
    direct = tmp_path / "book" / "output" / "valuation"
    imported = tmp_path / "imported-run.json.output"
    tables = {p.relative_to(direct) for p in direct.rglob("*.csv")}
    assert tables
    assert tables == {p.relative_to(imported) for p in imported.rglob("*.csv")}
    for table in tables:
        assert (direct / table).read_bytes() == (imported / table).read_bytes(), table


def test_preview_prints_control_totals_in_full(tmp_path, capsys):
    from avk.onboarding.mapping import answer

    source, mapping = legacy(
        ["000123", "0123"], PREM=["123456789.25", "1.1"], PREM_MODE=["A", "M"], SUM_INS=["10"] * 2
    )
    path = tmp_path / "book.csv"
    source.frame.write_csv(path)
    draft = tmp_path / "draft.json"
    draft.write_text(answer(mapping, "Gender", confirmed=True).model_dump_json(), encoding="utf-8")
    command = ["import", "preview", str(path), "--mapping", str(draft), "--date", "2021-01-01"]
    assert main([*command, "--control", "Premium Amount=123456790"]) == 0
    printed = capsys.readouterr().out
    assert "Premium Amount (1 instalment): 123,456,790.35 = 0 excluded" in printed
    assert "expected 123,456,790, found 123,456,790.35" in printed
    assert "factor 11.428571428571429" in printed
    assert "e+0" not in printed
    assert "000123" not in printed
