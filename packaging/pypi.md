# Actuary Valuation Kit

Value life insurance books on your own computer, change an assumption, and see what moved and why, down to
the formula and the policy. Free and open, under Apache 2.0.

## Start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), open a new terminal and run:

```sh
uvx --from "actuary-valuation-kit[ui]" avk start
```

AVK writes an invented book of term policies, values it and opens the result in your browser. It runs on
your computer only. [First steps and help](https://github.com/actuary-dev/actuary-valuation-kit/blob/main/docs/getting-started.md).

Without the browser screens, `pip install actuary-valuation-kit` gives the `avk` command and the Python API
under `avk.api`.

## What it does

- Products: term, riders, credit life, endowments, unit-linked, universal life, annuities, and five
  United States products.
- Runs: valuation, named cases, stress capital, IFRS 17, Solvency II, United States statutory reserves and
  US GAAP. [Which product has which run](https://github.com/actuary-dev/actuary-valuation-kit/blob/main/README.md#what-it-does).
- Checks: a second calculation that shares no code with the projection, and Excel workbooks that recalculate.
  [What was checked, and what was not](https://github.com/actuary-dev/actuary-valuation-kit/blob/main/docs/validation-report.md).

**It is not a certified valuation.** Nobody has approved AVK for statutory reporting, and the demo data is invented.

It needs Python 3.13 or 3.14, on Windows or Linux. Nobody has tried it on a Mac yet. Intel Macs and Alpine
Linux cannot install it.

[All documentation](https://github.com/actuary-dev/actuary-valuation-kit/blob/main/docs/index.md) ·
[Changes](https://github.com/actuary-dev/actuary-valuation-kit/blob/main/CHANGELOG.md) ·
[Report a wrong figure](https://github.com/actuary-dev/actuary-valuation-kit/issues)
