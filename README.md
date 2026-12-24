# Actuary Valuation Kit
Actuary Valuation Kit is a regime-neutral life-insurance valuation engine. Python products built
from formula components compile into Numba kernels. It values Term, accidental-death,
critical-illness, disability and credit-life books, with cases, stress capital and
IFRS 17 GMM measurement and roll-forward. The [unit-linked product](docs/products/unit-linked.md)
(`UNIT_LINKED`) and [participating endowment](docs/products/participating.md)
(`PARTICIPATING`) support valuation, stress capital and IFRS 17 VFA. Participating
valuations can compare multiple scenarios and report dynamic bonus and lapse actions.
The [immediate annuity](docs/products/immediate-annuity.md) (`IMMEDIATE_ANNUITY`) values
level monthly income in payment, with an optional guaranteed period, on reserving and
best-estimate bases; `avk capabilities` lists the run types each product supports.

The [non-participating savings endowment](docs/products/savings.md) (`NONPAR_SAVINGS`)
supports valuation and cases, with a per-policy account ledger that reconciles every month.
The [deferred annuity](docs/products/savings.md#deferred-annuity-deferred_annuity)
(`DEFERRED_ANNUITY`) accumulates premiums in that ledger and converts the account at vesting
into an income in payment, valued by the immediate annuity's payout components.
[Universal life](docs/products/universal-life.md) (`UNIVERSAL_LIFE`) credits a flexible-premium
account at a declared rate with a contractual minimum, and `avk guarantee-cost` values that
floor on paired stochastic paths with its standard error and driving scenarios.
The public demo basis and books are invented.

Requires Python 3.13 or 3.14, Git and uv 0.12.19 or newer. Keep the clone,
environment, caches, books and results outside synced folders.
Follow [Windows installation](docs/WINDOWS.md) or [Linux installation](docs/LINUX.md).
Get the ready-built wheel from [GitHub Releases](https://github.com/actuary-dev/actuary-valuation-kit/releases).

## A 30-second example
After installation, start in the project root:

```sh
uv run avk demo generate /tmp/demo-term --product TERM --count 10000 --seed 209
uv run avk check /tmp/demo-term/valuation.json
uv run avk run /tmp/demo-term/valuation.json
```

PowerShell uses a writable path outside OneDrive:

```powershell
uv run avk demo generate "$HOME/avk-work/demo-term" --product TERM --count 10000 --seed 209
uv run avk check "$HOME/avk-work/demo-term/valuation.json"
uv run avk run "$HOME/avk-work/demo-term/valuation.json"
```

Results are in `demo-term/output/valuation`: aggregate and seriatim CSVs, logs,
status and an input-fingerprinted run record. Read step **1** for the reported date.
The held reserve is `CASHFLOWS_BE_RESERVES_BE`; `*_pp` aggregates are book ratios.

## Scale
A seeded **100,000-policy Term** book over **372 months** took **3.6 to 4.2 seconds
warm wall time** on a reference laptop running on idle mains power: Windows 11,
Intel Core i7-13620H (10 cores / 16 logical processors), WSL Ubuntu 26.04,
**16 Numba threads**, batch size 8192. The committed baseline is 3.715 s.
This is a measured reference workload, not a promise for every machine or cold run.
No timing measurement is required for installation.

## Learn and use
- [Concepts](docs/concepts.md): components, bases, runs and measures.
- [How-tos](docs/how-tos.md): cases, capital, IFRS 17 and Python API.
- [Technical provisions](docs/technical-provisions.md): an illustrative best estimate and
  cost-of-capital risk margin on the IFRS 17 cashflows.
- [Output conventions](docs/output-conventions.md): signs, ratios and timing.
- [Build your own Term](docs/tutorials/term.md), [add a premium refund](docs/tutorials/return_of_premium.md),
  [add a table format](docs/tutorials/table_format.md).
- [Three Plotly notebooks](notebooks/README.md).
- [Run files](docs/run-files.md): versions, path resolution and `avk config migrate`.
- [Performance](docs/performance.md): the largest stochastic valuations measured, their
  time, memory and disk, and how to measure your own.
- [Run-file keys](docs/reference/run-file.md), [input locations](docs/reference/inputs.md),
  [table formats](docs/reference/table-formats.md), [output columns](docs/reference/output-columns.md),
  [product capabilities](docs/reference/capabilities.md).
- [Operator guide](docs/operator.md): compare base and shock, trace an amount, approve
  assumption sets and run the operator app; the [output dictionary](docs/reference/output-dictionary.md).
- [Policy contributions](docs/contributions.md): tie a headline figure, and its change
  under a case, to the policies that make it up.
- [Projection horizon](docs/projection-horizon.md): when a projection stops before its
  policies end, per product, and what research and governed runs do about it.
- [Capability manifest](docs/capability-manifest.md): which runs, bases and outputs each
  product supports in this build, with conditions and known limits.
- [Reference cases](docs/reference-cases.md): which selectable options an independent
  calculation proves, per product, and which are still open.
- [Database snapshots](docs/inputs/database-snapshots.md): extract policy tables from a
  database, read only, with a receipt (`avk snapshot`).
- [Journey times](docs/journey-times.md): record how long each step of a valuation takes and
  compare it with your present process (`avk journey`).
- [Comparing models](docs/developer/comparing-models.md): what an extension changed against its
  template (`avk compare-models`).
- [Checking a product](docs/developer/checking-a-product.md): undefined values, batches, policy order
  and independent figures (`avk check-product`).
- [Shock scope](docs/shock-scope.md): how much of the book each case shock reaches, on the
  direct and the ceded side.
- [Experience study](docs/experience-study.md): actual against expected lapses or deaths, and a
  proposed table that never changes the current basis (`avk experience`).
- [Movement between valuations](docs/movement.md): walk from one valuation to the next through
  time, policies, assumptions and economics, with both ends reproduced.
- [Convergence](docs/convergence.md): how precise the mean, percentiles and tail averages of a
  multi-path run are, and which scenario set they rest on.
- [Excel replica workbooks](docs/excel-replica.md): recalculate a policy testbed's projection
  in Excel formulas generated from AVK's own, for audit and validation.
- [Valuation Studio](docs/studio.md): a local web front end to set up, run, compare and audit
  runs, with editable parameters, product features, tables and model points (`avk-studio`).
- [Developer reference](docs/developer/README.md), [audit trail](docs/audit-trail.md),
  [local jobs](docs/jobs.md), [sharded jobs](docs/sharded-jobs.md),
  [demo basis](src/avk/demo/README.md).

## Local checks
From the package directory, on Linux or PowerShell:

```sh
uv run pytest
uv run pytest -q tests/regression/test_tutorials.py
uv run python scripts/generate_reference.py --check
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run lint-imports
uv build
```

The default suite runs seeded 10k product books, clear-error guards and
headless tutorials/notebooks. `uv run pytest -m slow` runs 100k regressions and
batch/thread equality checks. Changes to saved reporting tables require review.
The optional `perf` group is for the idle reference laptop on mains only.
`NUMBA_DISABLE_JIT=1 uv run pytest -m purepython` runs the independent ordinary-Python
oracle on Linux. In PowerShell, set `$env:NUMBA_DISABLE_JIT = '1'`, run
`uv run pytest -m purepython`, then `Remove-Item Env:NUMBA_DISABLE_JIT`.

The optional `ui` extra supplies Plotly for the notebooks; `sql`, `mssql` and
`gpu` extras are not required for these examples. See the
[economic scenario guide](docs/scenarios.md) for generated and supplied paths.
The experimental [GPU benchmark](docs/gpu.md) uses the `gpu` extra.
