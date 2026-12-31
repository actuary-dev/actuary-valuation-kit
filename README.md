# Actuary Valuation Kit

**Value life insurance books on your own computer, change an assumption, and see what moved and
why, down to the formula and the policy.**

![A question to Valuation Studio, the answer, the policies behind it, and the way to an Excel workbook](docs/images/demo.gif)

*An invented book, straight after the command below. No AI model is involved. Waiting times are cut.*

## Start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run one command:

```sh
uvx --from "actuary-valuation-kit[ui] @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip" avk start
```

It fetches AVK, writes an invented book of 1,000 term policies, values it and opens the result in
your browser. The first start takes a minute or two. It runs on your computer only: no account, no
cloud service.

It is tested on Windows and Linux. A Mac needs an Apple chip (M1 or later). AVK, with its new
faster engine, has never been run on one:
[tell us how it went](docs/good-first-issues.md#1-try-the-first-five-minutes-on-a-mac). On Windows you can double-click
[`Start AVK.cmd`](packaging/Start%20AVK.cmd) instead, which adds the assistant.
[Getting started](docs/getting-started.md) helps if a step fails and shows how to add the assistant.
Never programmed? [Ten minutes with clicks and plain sentences](docs/tutorials/ten-minutes.md).
Or spend an hour on the page for you: [Excel](docs/first-hour/excel.md),
[Python](docs/first-hour/python.md), or [Prophet and AXIS](docs/first-hour/prophet-axis.md).

## What it does

| Products | Run types |
|---|---|
| Term, accidental death, critical illness, disability, credit life | Valuation, cases, stress capital, IFRS 17 (general model) |
| Participating endowment | Valuation, cases, stress capital, IFRS 17 (variable fee approach) |
| Unit-linked | Valuation, stress capital, IFRS 17 (variable fee approach) |
| Savings endowment, immediate and deferred annuity, universal life | Valuation, cases |
| United States level term, United States whole life | Valuation, cases, [United States statutory reserves](docs/united-states.md), [US GAAP](docs/us-gaap.md) |
| United States universal life with a no-lapse guarantee | Valuation, cases, [United States statutory reserves, without policy loans and withdrawals](docs/united-states.md#universal-life-in-this-run), [US GAAP](docs/us-gaap.md) |
| United States fixed annuity | Valuation, cases, [reserve before VM-22 and under VM-22, without the standard projection](docs/united-states.md#reserve-under-vm-22), [US GAAP](docs/us-gaap.md) |
| United States income annuity | Valuation, cases, [reserve before VM-22 and under VM-22, without the standard projection](docs/united-states.md#reserve-under-vm-22), [US GAAP](docs/us-gaap.md) |

**Solvency II.** Every product except those of the United States also has a
[Solvency II run](docs/solvency-ii.md), under the rules in force today and those from 30 January 2027:
best estimate, risk margin, capital requirement and balance sheet.

**A product or basis of your own.** [Describe it](docs/describe-a-product.md), and AVK holds the formulas
back until a second calculation gives the same figures.

**Fast on a laptop.** AVK computes eight policies at once. A valuation of 100,000 term policies took
0.57 seconds, files included, and stress capital 2.15 seconds, on an Intel Core i7-13620H with
Windows 11 (the best of six runs). [All run times](docs/run-times.md).

An IFRS 17 run shows each step from the opening to the closing balance:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/studio-ifrs17-dark.png">
  <img src="docs/images/studio-ifrs17-light.png" alt="The contractual service margin from opening to closing, with new business, interest, experience and release">
</picture>

It also works from [Python](docs/how-tos.md#python-api), as the `avk` command, and
[inside Claude, Cursor, VS Code and other AI tools](docs/connect.md). The language model never works
out a figure itself.

## Why trust it

- **A second calculation.** A separate calculator that shares no code with the projection covers 112 of
  the 112 combinations of product, run and basis.
- **Published examples.** AVK reproduces an example of the IFRS 17 standard and a Society of
  Actuaries life table.
- **You can check it yourself.** Any policy becomes an Excel workbook of live formulas, compared with
  AVK month by month. Every run records a fingerprint of each input.
- **Known faults are public.** The [validation report](docs/validation-report.md) lists every check,
  every gap and each open fault.

**It is not a certified valuation.** Nobody has approved AVK for statutory reporting, the demo data
is invented, and this is version 0.1. [Compare it with other tools](docs/comparison.md).

## More

[All documentation](docs/index.md) · [Contribute](CONTRIBUTING.md), also without code:
[ten small tasks](docs/good-first-issues.md) · [Apache 2.0](LICENSE)
