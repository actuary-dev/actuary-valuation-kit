"""A credit life lapse probability above 1 is refused. It has no monthly equivalent, and the
undefined rate would count as no lapse at all: the run would finish with a plausible reserve."""

import json
import re
from pathlib import Path

import polars as pl
import pytest

from avk.api import AvkError, check, run
from avk.demo.generate import generate

TABLE = "lapse_rates_credit_life"


@pytest.fixture(scope="module")
def original(tmp_path_factory) -> Path:
    return generate(tmp_path_factory.mktemp("book"), "CREDIT_LIFE", 30, 209)


@pytest.fixture
def book(original, tmp_path):
    """A run file with its own parameter and lapse tables."""
    config = json.loads(original.read_text())
    for name in ("product_parameters", TABLE):
        source = Path(config["Inputs"]["Replace"][name]["Path"])
        config["Inputs"]["Replace"][name]["Path"] = str(tmp_path / source.name)
        (tmp_path / source.name).write_bytes(source.read_bytes())

    def write(margin: float = -0.1, rates=None, **settings: object) -> Path:
        changed = json.loads(json.dumps(config)) | settings
        path = Path(changed["Inputs"]["Replace"]["product_parameters"]["Path"])
        row = (pl.col("product") == "CREDIT_LIFE") & (pl.col("parameter") == "prudent_margin_lapse")
        table = pl.read_csv(path)
        assert table.filter(row).height == 1
        table.with_columns(pl.when(row).then(margin).otherwise("value").alias("value")).write_csv(
            path
        )
        if rates is not None:
            path = Path(changed["Inputs"]["Replace"][TABLE]["Path"])
            rates(pl.read_csv(path)).write_csv(path)
        file = tmp_path / "run.json"
        file.write_text(json.dumps(changed))
        return file

    return write


def shocked(addition: float) -> list[dict]:
    shock = {"Additive": addition, "Start_Month": 13, "End_Month": 24}
    return [{"Name": "high", "Shocks": {"lapse": shock}}]


def test_a_shocked_rate_above_one_is_refused(book):
    with pytest.raises(AvkError, match=r"high: .*reserving lapse probability exceeds 1") as info:
        run(book(margin=0.2, Cases=shocked(0.9)))
    # The table rate and the addition, below the cap of 1, times the margin.
    found = re.search(rf"largest ([\d.]+) for channel .*{TABLE} ([\d.]+), lapse", str(info.value))
    assert found is not None and float(found[2]) + 0.9 < 1
    assert float(found[1]) == pytest.approx((float(found[2]) + 0.9) * 1.2, rel=1e-5)
    assert "prudent_margin_lapse 0.2" in str(info.value)


def test_lapses_switched_off_do_not_hide_an_undefined_rate(book):
    """The switch multiplies the monthly rate, so an undefined one stays undefined."""

    def switched_off(file: Path) -> Path:
        path = Path(json.loads(file.read_text())["Inputs"]["Replace"]["product_parameters"]["Path"])
        name = pl.col("parameter") == "lapses_after_payment_term"
        row = (pl.col("product") == "CREDIT_LIFE") & name
        table = pl.read_csv(path)
        assert table.filter(row).height == 1
        table.with_columns(pl.when(row).then(0.0).otherwise("value").alias("value")).write_csv(path)
        return file

    with pytest.raises(AvkError, match="lapse probability exceeds 1"):
        run(switched_off(book(margin=0.2, Cases=shocked(0.9))))
    assert check(switched_off(book())).points is not None


def test_a_shocked_rate_within_one_still_runs(book, tmp_path):
    out = tmp_path / "out"
    run(book(margin=0.2, Cases=shocked(0.6)), output=out)
    (file,) = out.rglob("*high_aggregate*.csv")
    lapses = pl.read_csv(file, infer_schema_length=None)["decrements_lapses_reserving"]
    assert lapses[13] > 10 * lapses[12] > 0
    # Without a margin, or with a negative one, the rate is capped at 1 and nothing is refused.
    assert check(book(margin=0.0, Cases=shocked(2.0))).points is not None


@pytest.mark.parametrize("year,refused", [(1, True), (3, True), (90, False)])
def test_only_rates_the_book_reaches_count(book, year, refused):
    def raised(table: pl.DataFrame) -> pl.DataFrame:
        years, value = table.columns[0], table.columns[-1]
        if year > table[years].max():
            extra = table.filter(pl.col(years) == table[years].max())
            grown = [
                extra.with_columns(pl.lit(y, table.schema[years]).alias(years))
                for y in range(int(table[years].max()) + 1, year + 1)
            ]
            table = pl.concat([table, *grown])
        high = pl.when(pl.col(years) == year).then(0.95).otherwise(pl.col(value))
        return table.with_columns(high.alias(value))

    file = book(margin=0.2, rates=raised)
    if refused:
        with pytest.raises(AvkError, match=f"policy year {year}: {TABLE} 0.95"):
            run(file)
    else:
        assert check(file).points is not None


def test_every_undefined_lapse_is_caught(book, monkeypatch, tmp_path):
    """Without the check, the same run has lapses of zero in the shocked months."""
    from avk.products.credit_life.factory import CreditLifeFactory

    monkeypatch.setattr(CreditLifeFactory, "decrement_issues", lambda *args: [])
    out = tmp_path / "out"
    run(book(margin=0.2, Cases=shocked(0.9)), output=out)
    (file,) = out.rglob("*high_aggregate*.csv")
    lapses = pl.read_csv(file, infer_schema_length=None)["decrements_lapses_reserving"]
    assert lapses[13] == 0.0 and lapses[12] > 0
