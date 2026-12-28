"""Small synthetic curves only."""

from datetime import date

import numpy as np
import pytest
import xlsxwriter

from avk.runs import solvency_ii_files as files
from avk.runtime.errors import InputError


def classic(path, inline=False, bad=None, missing=False, gap=False, shocks=False):
    with xlsxwriter.Workbook(path, {"constant_memory": inline}) as book:
        if shocks:
            s = book.add_worksheet("Shocks")
            s.write_row("D9", ["Shock downwards", "Shock upwards"])
            for year in range(1, 5):
                s.write_row(year + 9, 1, [str(year), None, 0.86 - year / 10, 0.8 - year / 10])
        book.add_worksheet("Notes").write("B2", "Euro")
        for va, title in enumerate(("RFR_spot_no_VA", "RFR_spot_with_VA")):
            if missing and va:
                break
            s = book.add_worksheet(title)
            s.write_row("B2", ["Country", "Other", None, "Euro", "Austria", "Duplicate"])
            s.write_row(
                "C3",
                [c + "_03_04_2025_SWP" if c else None for c in ("XYZ", None, "EUR", "AT", "EUR")],
            )
            for i, (label, value) in enumerate(
                [
                    ("Coupon_freq", 1),
                    ("UFR", 4.5),
                    ("LLP", 17),
                    ("Convergence", 30),
                    ("alpha", 0.1),
                    ("CRA", 5),
                    ("VA", 33 if va else None),
                ],
                7,
            ):
                s.write_row(i, 1, [label, 99, None, value, value, 88])
            for year in range(1, 5):
                if gap and year == 2:
                    continue
                rate = year / 10000 + va / 100
                if va and year == 2 and bad is not None:
                    rate = bad
                s.write_row(year + 15, 1, [str(year), 9, None, rate, -0.05, 8])


@pytest.mark.parametrize("inline", [False, True])
def test_classic(tmp_path, inline):
    path = tmp_path / "old.xlsx"
    classic(path, inline)
    curve = files.read_curve(path)
    assert curve.name == "Euro"
    assert curve.as_of == date(2025, 4, 3)
    assert (curve.smoothing_point, curve.ultimate_forward, curve.adjustment) == (17, 0.045, 0.0033)
    assert curve.rates.dtype == np.float64
    np.testing.assert_allclose(curve.rates, np.arange(1, 5) / 10000)
    np.testing.assert_allclose(curve.adjusted, curve.rates + 0.01)
    assert files.read_curve(path, "eUr").rates[0] == 0.0001
    assert files.read_curve(path, "eUrO").name == "Euro"
    assert files.read_curve(path, "at").rates[0] == -0.05
    with pytest.raises(InputError, match="phasing_in"):
        files.read_curve(path, phasing_in=True)
    with pytest.raises(InputError, match="old.xlsx.*RFR_spot_no_VA.*Other, Euro, Austria"):
        files.read_curve(path, "GBP")


@pytest.mark.parametrize("stamp", ["2028-02-29", date(2028, 2, 29), None])
def test_modern(tmp_path, stamp):
    path = tmp_path / "new.xlsx"
    with xlsxwriter.Workbook(path) as book:
        overview = book.add_worksheet("Overview")
        overview.write("B2", 45678)
        overview.write("D4", stamp, book.add_format({"num_format": "yyyy-mm-dd"}))
        for phase, prefix in enumerate(("No Phasing-In_", "Phasing-In_")):
            for va, suffix in enumerate(("Basic RFR", "RFR with VA")):
                s = book.add_worksheet(prefix + suffix)
                s.write("B2", "Notes")
                s.write_row("F7", ["Parameter", "CZK", None, "EUR"])
                s.write_row("F8", ["LLFR", 0.07, None, 0.03 + va / 100])
                s.write_row("F9", ["VA*" if va else "CRA", 0.004, None, 0.005])
                s.write_row("H16", ["Maturity", "EUR", None, "CZK"])
                for year in range(1, 4):
                    s.write_row(
                        15 + year, 7, [year, phase / 10 + va / 100 + year / 1000, None, -0.02]
                    )
                s.write("H22", "End of table")
    for phase in (False, True):
        curve = files.read_curve(path, phasing_in=phase)
        assert curve.name == "EUR"
        assert curve.as_of == (date(2028, 2, 29) if stamp else None)
        assert curve.smoothing_point is curve.ultimate_forward is None
        assert (curve.liquid_forward, curve.liquid_forward_adjusted) == (0.03, 0.04)
        assert curve.adjustment == 0.005
        np.testing.assert_allclose(curve.rates, np.arange(1, 4) / 1000 + phase / 10)
        np.testing.assert_allclose(curve.adjusted, curve.rates + 0.01)
    assert files.read_curve(path, "czk").rates[0] == -0.02


@pytest.mark.parametrize("bad", ["", "NaN", "inf", -1, -2])
def test_invalid_rate(tmp_path, bad):
    path = tmp_path / "invalid.xlsx"
    classic(path, bad=bad)
    with pytest.raises(InputError, match="invalid.xlsx.*RFR_spot_with_VA.*finite rate.*maturity 2"):
        files.read_curve(path)


def test_bad_workbook(tmp_path, monkeypatch):
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"PK broken")
    with pytest.raises(InputError, match="broken.xlsx.*workbook.*fresh copy"):
        files.read_curve(path)
    classic(path, gap=True)
    with pytest.raises(InputError, match="RFR_spot_no_VA.*maturity 2"):
        files.read_curve(path)
    classic(path, missing=True)
    with pytest.raises(InputError, match="RFR_spot_with_VA.*Missing sheet"):
        files.read_curve(path)
    monkeypatch.setattr(files, "_LIMIT", 12)
    with pytest.raises(InputError, match="100 MB"):
        files.read_curve(path)


def test_csv(tmp_path, monkeypatch):
    path = tmp_path / "sample.csv"
    seen = []
    monkeypatch.setattr(files, "fingerprint", seen.append)
    path.write_text("maturity,rate\n1,-0.2\n2,0\n")
    curve = files.read_curve(path)
    assert seen == [path]
    assert curve.name == "rate" and curve.adjusted is None
    np.testing.assert_array_equal(curve.rates, [-0.2, 0])
    path.write_text("maturity,rate,rate_with_adjustment\n1,0.02,0.03\n")
    np.testing.assert_array_equal(files.read_curve(path).adjusted, [0.03])
    with pytest.raises(InputError, match="column"):
        files.read_curve(path, "EUR")
    with pytest.raises(InputError, match="phasing_in"):
        files.read_curve(path, phasing_in=True)


@pytest.mark.parametrize(
    "data",
    [
        "year,rate\n1,0",
        "maturity,rate\n",
        "maturity,rate\n2,0",
        "maturity,rate\n1,0\n3,0",
        "maturity,rate\n1,0\n1,0",
        "maturity,rate\n1,",
        "maturity,rate\n1,-1",
        "maturity,rate,rate_with_adjustment\n1,0,nan",
    ],
)
def test_invalid_csv(tmp_path, data):
    path = tmp_path / "bad.csv"
    path.write_text(data)
    with pytest.raises(InputError, match="bad.csv.*CSV"):
        files.read_curve(path)


def test_the_interest_scenarios_before_2027_come_from_the_shares(tmp_path):
    path = tmp_path / "old.xlsx"
    classic(path, shocks=True)
    curve = files.read_curve(path)
    assert curve.stressed_for == "before_2027"
    # 0.01% to 0.04% rise by the least step of 1 point; the falls are 76%, 66%, 56% and 46%.
    np.testing.assert_allclose(curve.up, curve.rates + 0.01, atol=1e-15)
    np.testing.assert_allclose(curve.down, [0.00002, 0.00007, 0.00013, 0.00022], atol=1e-15)
    below = files.read_curve(path, "Austria")
    np.testing.assert_allclose(below.up, np.full(4, -0.05) + [0.035, 0.03, 0.025, 0.02])
    np.testing.assert_array_equal(below.down, below.rates)  # a rate below 0 does not fall
    classic(path)
    assert files.read_curve(path).up is None


def test_the_interest_scenarios_from_2027_are_read(tmp_path):
    path = tmp_path / "new.xlsx"
    with xlsxwriter.Workbook(path) as book:
        for level, suffix in enumerate(("Basic RFR", "RFR with VA", "IRR Up", "IRR Down")):
            s = book.add_worksheet("No Phasing-In_" + suffix)
            s.write_row("F7", ["Parameter", "EUR"])
            s.write_row("F8", ["LLFR", 0.03])
            s.write_row("F9", ["VA*", 0.005])
            s.write_row("F16", ["Maturity", "EUR"])
            for year in (1, 2):
                s.write_row(15 + year, 5, [year, level / 100])
    curve = files.read_curve(path)
    assert curve.stressed_for == "from_2027"
    assert (curve.up.tolist(), curve.down.tolist()) == ([0.02, 0.02], [0.03, 0.03])


def test_the_interest_scenarios_of_a_csv(tmp_path):
    path = tmp_path / "curve.csv"
    path.write_text("maturity,rate,rate_down,rate_up\n1,0.02,0.01,0.03\n")
    curve = files.read_curve(path)
    assert (curve.up.tolist(), curve.down.tolist()) == ([0.03], [0.01])
    assert curve.stressed_for is None and curve.adjusted is None
    path.write_text("maturity,rate,rate_up\n1,0.02,0.03\n")
    with pytest.raises(InputError, match="rate_up with rate_down"):
        files.read_curve(path)
