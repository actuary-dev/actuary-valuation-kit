import json
import pickle
from dataclasses import replace
from pathlib import Path

import polars as pl
import pytest

from avk import api
from avk.cli import main
from avk.demo.generate import generate
from avk.inputs.rules import RULES
from avk.runtime.errors import Finding, Occurrence, merge_findings


def _edit(book, **columns):
    frame = pl.read_csv(book, infer_schema_length=0)
    frame.with_columns(
        pl.when(pl.int_range(pl.len()) == 2)
        .then(pl.lit(value))
        .otherwise(pl.col(column) if column in frame.columns else pl.lit("TERM"))
        .alias(column)
        for column, value in columns.items()
    ).write_csv(book)


def _settings(path, **changes):
    config = json.loads(path.read_text())
    config.update(changes)
    path.write_text(json.dumps(config))


def _diagnose(path):
    result = api.diagnose(path)
    assert all(finding.code in RULES for finding in result.findings)
    return result


def test_unmatched_product_message_and_pickle(tmp_path):
    path = generate(tmp_path, "TERM", 4, 209)
    _edit(
        tmp_path / "policies.csv",
        **{"Product Code": "UNMATCHED", "Age at Policy Start": "31.9", "Premium Amount": "0"},
    )
    with pytest.raises(api.InputError) as caught:
        api.check(path)
    error = caught.value
    assert str(error) == (
        "[TERM] policy data: column 'Age at Policy Start' must be a whole number of years; "
        "1 row(s) are not, first at data row 3. Supply the age in completed years at the policy "
        "start\npolicies_term: product code not in Products_to_run"
    )
    failures = [finding for finding in error.findings if finding.severity == "error"]
    assert str(error) == "\n".join(finding.message for finding in failures)
    assert failures[-1].code == "product.not_requested"
    assert any(finding.severity == "warning" for finding in error.findings)
    assert pickle.loads(pickle.dumps(error)).findings == error.findings
    [failed] = api.preflight(path)
    assert (failed.name, failed.ok, failed.message) == ("inputs", False, str(error))
    assert failed.findings == _diagnose(path).findings


def test_masked_and_revealed_maturity_finding(tmp_path):
    path = generate(tmp_path, "TERM", 4, 209)
    book = tmp_path / "policies.csv"
    _edit(
        book,
        **{
            "Policy Start Date": "2020-01-01",
            "Policy Term (Years)": "1",
            "Premium Payment Term": "1",
        },
    )
    result = _diagnose(path)
    assert result.error == "InputError"
    [finding] = [item for item in result.findings if item.severity == "error"]
    assert isinstance(finding, api.Finding)
    assert isinstance(finding.sample[0], api.Occurrence)
    assert (finding.code, finding.product, finding.table, finding.file) == (
        "policy.matured",
        "TERM",
        "policies_term",
        str(book),
    )
    masked = result.to_dict()
    assert masked["counts"] == {"error": 1, "warning": 1, "info": 0}
    assert "DEMO" not in json.dumps(masked)
    [hidden] = [item for item in masked["findings"] if item["severity"] == "error"]
    assert hidden["observed"] is None and hidden["file"] == "policies.csv"
    revealed = result.to_dict(reveal=True)["findings"]
    [shown] = [item for item in revealed if item["severity"] == "error"]
    assert shown["policy_id"] == "DEMO2" and shown["observed"] == "1"
    assert shown["file"] == str(book) and shown["row"] == 3


def test_warning_information_and_preflight(tmp_path):
    path = generate(tmp_path, "TERM", 4, 209)
    _edit(tmp_path / "policies.csv", **{"Premium Amount": "0"})
    report = api.check(path)
    result = _diagnose(path)
    assert result.ok and result.summaries == report.product_summaries
    unread, warning = (item for item in result.findings if item.severity == "warning")
    assert unread.code == "basis.unread_parameter" and unread in report.findings
    assert "zero premium" in warning.message and warning.product == "TERM"
    assert warning in report.findings
    assert any(
        item.code == "note" and item.message.startswith("No scenarios in the run file")
        for item in result.findings
    )
    checks = api.preflight(path)
    assert [(item.name, item.ok, item.message) for item in checks] == [
        ("inputs", True, "Input preparation passed"),
        *(("product", True, summary) for summary in report.product_summaries),
        *(("note", True, note) for note in report.notes),
    ]
    assert all(len(item.findings) == 1 for item in checks if item.name == "note")


def test_failing_case(tmp_path):
    path = generate(tmp_path, "TERM", 4, 209)
    _settings(
        path,
        Cases=[
            {
                "Name": "Shock",
                "Overrides": {"Policy_Data": {"policies_term": {"Path": "missing.csv"}}},
            }
        ],
    )
    with pytest.raises(api.ConfigError, match="^Shock: ") as caught:
        api.check(path)
    result = _diagnose(path)
    assert result.error == "ConfigError"
    [finding] = [item for item in result.findings if item.severity == "error"]
    assert finding.case == "Shock"
    assert str(caught.value) == f"Shock: {finding.message}"


def test_case_warning_is_included_once(tmp_path):
    path = generate(tmp_path, "TERM", 4, 209)
    book = tmp_path / "policies.csv"
    changed = tmp_path / "zero-premium.csv"
    changed.write_bytes(book.read_bytes())
    _edit(changed, **{"Premium Amount": "0"})
    _settings(
        path,
        Cases=[
            {
                "Name": "Zero",
                "Overrides": {"Policy_Data": {"policies_term": {"Path": str(changed)}}},
            }
        ],
    )
    report = api.check(path)
    assert not any("zero premium" in text for text in report.notes)
    case_report = report.case_reports["Zero"]
    [warning] = [item for item in case_report.findings if "zero premium" in item.message]
    assert warning.case == "Zero" and warning.message in case_report.notes
    assert _diagnose(path).findings.count(warning) == 1


def test_cases_do_not_repeat_the_base_findings(tmp_path):
    path = generate(tmp_path, "TERM", 4, 209)
    _edit(tmp_path / "policies.csv", **{"Premium Amount": "0"})
    alone = _diagnose(path).findings
    shock = {"Shocks": {"mortality": {"Multiplicative": 1.1}}}
    _settings(path, Cases=[{"Name": name, **shock} for name in ("One", "Two")])
    assert set(api.check(path).case_reports) == {"One", "Two"}
    assert _diagnose(path).findings == alone


@pytest.mark.parametrize("empty", [False, True], ids=["duplicate", "empty"])
def test_streamed_policy_failures(tmp_path, empty):
    path = generate(tmp_path, "TERM", 4, 209)
    source = tmp_path / "policies.parquet"
    book = pl.read_csv(tmp_path / "policies.csv")
    if empty:
        book = book.head(0)
    else:
        book = pl.concat([book.head(2), book.head(2)])
    book.write_parquet(source)
    config = json.loads(path.read_text())
    config["Batch_Size"] = 2
    config["Inputs"]["Replace"]["policies_term"].update(Path=str(source), Source="parquet")
    path.write_text(json.dumps(config))
    [finding] = [item for item in _diagnose(path).findings if item.severity == "error"]
    assert finding.code == ("policy.empty" if empty else "policy.duplicate_id")
    assert (finding.table, finding.file, finding.product) == ("policies_term", str(source), "TERM")


def test_unsupported_capability(tmp_path):
    path = generate(tmp_path, "IMMEDIATE_ANNUITY", 4, 209)
    _settings(path, Run_Type="StressCapital")
    [finding] = _diagnose(path).findings
    assert finding.code == "capability.unsupported" and finding.product == "IMMEDIATE_ANNUITY"


def test_cli_check(tmp_path, capsys):
    path = generate(tmp_path, "TERM", 4, 209)
    _edit(tmp_path / "policies.csv", **{"Premium Amount": "0"})
    assert main(["check", str(path)]) == 0
    output = capsys.readouterr()
    assert output.out.startswith("Input check passed\n")
    assert any(
        line.startswith("  warning: ") and "zero premium" in line
        for line in output.out.splitlines()
    )
    assert "  note: No scenarios in the run file" in output.out
    assert main(["check", str(path), "--json"]) == 0
    output = capsys.readouterr()
    assert not output.err and json.loads(output.out) == _diagnose(path).to_dict()
    with pytest.raises(SystemExit) as caught:
        main(["check", str(path), "--show-values"])
    assert caught.value.code == 2


def test_cli_rejected_config_value(tmp_path, capsys):
    path = generate(tmp_path, "TERM", 4, 209)
    secret = "AVK-INVENTED-SECRET-7731"
    _settings(path, Projection_Term=secret)
    assert main(["check", str(path)]) == 1
    plain = capsys.readouterr()
    assert plain.out == "" and plain.err.startswith("avk: ConfigError: ")
    assert main(["check", str(path), "--json", "--show-values"]) == 1
    output = capsys.readouterr()
    assert not output.err and secret not in output.out + plain.err
    payload = json.loads(output.out)
    assert payload["schema_version"] == 1 and payload["ok"] is False
    assert payload["error"] == "ConfigError"
    [finding] = payload["findings"]
    assert finding["code"] == "config.invalid" and finding["masked"] is False
    masked = _diagnose(path).to_dict()["findings"][0]
    assert masked["file"] == path.name and str(path) not in masked["message"]


def test_merge_and_shift():
    def batch(start, stop):
        return Finding(
            "error",
            code="policy.duplicate_id",
            count=stop - start,
            total=stop - start,
            sample=tuple(Occurrence(row + 1, f"DEMO{row}{{count}}") for row in range(start, stop)),
            template="{count} of {total}; first at {row}: {ids}",
        )

    baseline = merge_findings([batch(0, 8)])
    for split in range(1, 8):
        parts = [batch(0, split), batch(split, 8)]
        assert merge_findings(parts) == merge_findings(reversed(parts)) == baseline
    [finding] = baseline
    assert finding.count == 8 and [item.row for item in finding.sample] == [1, 2, 3, 4, 5]
    assert "DEMO0{count}" in finding.message
    assert "first at 11" in finding.shifted(10).message
    assert "DEMO" not in finding.to_dict()["message"]
    tied = [replace(finding, product=code) for code in ("TERM", "ANNUITY")]
    assert merge_findings(tied) == merge_findings(reversed(tied))


def test_registered_codes_are_documented():
    assert api.finding_rules() is RULES
    doc = (Path(__file__).resolve().parents[2] / "docs" / "diagnostics.md").read_text()
    assert all(f"`{code}`" in doc for code in RULES)
