# Your first hour, if you write Python

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). AVK needs Python 3.13 or later,
and uv fetches it if you have none. All data here is invented, and every step was tried as written.

## 1. Install it in a project (5 minutes)

```sh
mkdir valuation
cd valuation
uv init --bare
uv add "actuary-valuation-kit @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip"
```

## 2. Change a table and compare (10 minutes)

Save this as `first.py`:

```python
import json
from pathlib import Path

import polars as pl
from avk.api import run
from avk.demo.generate import generate

book = Path("demo")
base_run = generate(book, "TERM", 1000, 209)

# A second mortality table with 15% higher rates, and a run file that reads it.
table = book / "basis" / "mortality.csv"
heavier = table.with_name("mortality-heavier.csv")
pl.read_csv(table).with_columns(pl.col("value") * 1.15).write_csv(heavier)
setup = json.loads(Path(base_run).read_text(encoding="utf-8"))
setup["Inputs"]["Replace"]["mortality"]["Path"] = str(heavier.resolve())
heavier_run = book / "heavier.json"
heavier_run.write_text(json.dumps(setup, indent=2), encoding="utf-8")


def reserve(run_file, name):
    files = run(run_file, output=book / "output" / name).files
    totals = pl.read_csv(next(f for f in files if "aggregate" in f.name))
    at_valuation = totals.filter(pl.col("Projection_Step") == 1)
    return at_valuation["CASHFLOWS_GROSS_RESERVE_PP_RESERVING"].item()


before, after = reserve(base_run, "base"), reserve(heavier_run, "heavier")
print(f"Gross reserve per policy: {before:,.2f}, then {after:,.2f} ({after / before - 1:+.1%})")
```

```sh
uv run python first.py
```

```text
Gross reserve per policy: 337.63, then 412.17 (+22.1%)
```

The first run compiles the formulas, which can take a minute or two. The second took 8 seconds here.

Three things to know:

- **Inputs are tables.** A run file names each one, so a change of assumption is a new table or a
  [case](../reference/analysis-settings.md), not an edit in the model.
- **Step 1 is the valuation date.** Step 0 is the instant before it. See
  [output conventions](../output-conventions.md).
- **Results are data frames away.** The aggregate file has one row per month, the seriatim file one row
  per policy.

## 3. See the formula behind a figure (10 minutes)

```sh
uv run avk job submit demo/valuation.json
```

It prints a job number. Use it here:

```sh
uv run avk trace JOB --product TERM --measure CASHFLOWS_GROSS_RESERVE_PP_RESERVING
```

You get the formula, the columns it uses and the tables it reads:

```text
formula PolicyReserves.gross_reserve_pp@reserving:
  max(discounted_net_cf@reserving / reserve_lives@reserving, 0)
```

The same formulas can be written [as an Excel workbook](../excel-replica.md) that recalculates.

## 4. Replace one formula (30 minutes)

```sh
uv run avk extend new my-term --from TERM --label "My term plan"
```

This writes a package in `extensions/my-term`. Its `formulas.py` holds a class that inherits all of
Term, and you override only what differs. A formula is a Python method that says what one month holds.
AVK compiles it, so there is no loop over policies to write.
[Three worked packages](../tutorials/extending.md) show the whole path, with the checks a new product
must pass before runs may use it.

## Next

- [The Python API](../how-tos.md#python-api) and the [run-file keys](../reference/run-file.md).
- [Build your own Term](../tutorials/term.md) from components.
- [How AVK compares with lifelib, modelx and others](../comparison.md).
