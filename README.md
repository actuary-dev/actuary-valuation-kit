# Actuary Valuation Kit

**Value life insurance books on your own computer, change an assumption, and see what moved and
why, down to the formula and the policy.**

![A question to Valuation Studio, the answer, the policies behind it, and the way to an Excel workbook](docs/images/demo.gif)

*An invented book, straight after the command below. No AI model is involved. Waiting times are cut.*

## Start

**1.** Install [uv](https://docs.astral.sh/uv/getting-started/installation/), a small free program that fetches
Python and AVK for you. On Windows, run `winget install --id astral-sh.uv -e` in PowerShell.

**2.** Open a **new** terminal and paste:

```sh
uvx --from "actuary-valuation-kit[ui] @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip" avk start
```

**3.** Your browser opens on the answer: what 1,000 invented term policies are worth, and what 15% more deaths
does to that. Press the large figure to see its formula and its largest policies. Then open **Home** and
type *what if deaths go up by 10%?*

Keep the terminal open while you work. It runs on your computer only. Later starts reuse the existing demo
book and completed runs. AVK is tested on Windows and Linux. Nobody has tried it on a Mac yet:
[you can be the first](docs/good-first-issues.md#1-try-the-first-five-minutes-on-a-mac).

[First steps and help](docs/getting-started.md) · [Ask the assistant](docs/getting-started.md#ask-the-assistant) ·
[Connect your own AI](docs/getting-started.md#connect-your-own-ai) · [Ten wishes and their checks](docs/ten-wishes.md)

## What it does

| Products | Run types |
|---|---|
| Term, accidental death, critical illness, disability, credit life | Valuation, cases, stress capital, IFRS 17 (general model) |
| Participating endowment | Valuation, cases, stress capital, IFRS 17 (variable fee approach) |
| Unit-linked | Valuation, stress capital, IFRS 17 (variable fee approach) |
| Savings endowment, immediate and deferred annuity, universal life | Valuation, cases |
| United States level term, United States whole life | Valuation, cases, [United States statutory reserves](docs/united-states.md) |
| United States universal life with a no-lapse guarantee | Valuation, cases, [United States statutory reserves, without policy loans and withdrawals](docs/united-states.md#universal-life-in-this-run) |
| United States fixed annuity, United States income annuity | Valuation, cases, [reserve before VM-22 and under VM-22, without the standard projection](docs/united-states.md#reserve-under-vm-22) |

[US GAAP](docs/us-gaap.md) covers all five United States products. For universal life, the optional
[minimum death benefit under section 7702](docs/united-states.md#minimum-death-benefit-under-section-7702)
is available in valuation, cases and statutory reserves only.

**Solvency II.** Every product except those of the United States also has a
[Solvency II run](docs/solvency-ii.md), under the rules in force today and those from 30 January 2027:
best estimate, risk margin, capital requirement and balance sheet. Include the
[time value of guarantees](docs/solvency-ii.md#the-time-value-of-guarantees) to see how participating
bonuses change with fund returns.

**A product or basis of your own.** [Describe it](docs/describe-a-product.md). AVK checks the formulas
before a run may use them, and a label says whether a second calculation gives the same figures. A
connected AI can show the [results table](docs/connect.md#4-make-a-product) for each case and scenario.

**Run times.** AVK computes eight policies at once. A valuation of 100,000 term policies took
0.57 seconds, files included, and stress capital 2.15 seconds, on an Intel Core i7-13620H with
Windows 11 (the best of six runs). [All run times](docs/run-times.md).

An IFRS 17 run shows each step from the opening to the closing balance:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/studio-ifrs17-dark.png">
  <img src="docs/images/studio-ifrs17-light.png" alt="The contractual service margin from opening to closing, with new business, interest, experience and release">
</picture>

You can also use [Python](docs/how-tos.md#python-api) or the `avk` command.
AVK calculates the run results. A separate AI conversation can calculate figures for a product check.

## What has been checked

- **A second calculation.** A separate calculator that shares no code with the projection covers 112 of
  the 112 combinations of product, run and basis. Some options inside them are still open.
- **Published examples.** AVK reproduces an example of the IFRS 17 standard and a Society of
  Actuaries life table.
- **You can check it yourself.** Any policy becomes an Excel workbook of live formulas, compared with
  AVK month by month. Every run records a fingerprint of each input.
- **Known faults are public.** The [validation report](docs/validation-report.md) lists every check,
  every gap and each open fault.

**It is not a certified valuation.** Nobody has approved AVK for statutory reporting, the demo data
is invented, and this is an early version. [Compare it with other tools](docs/comparison.md).

## More

[All documentation](docs/index.md) · [Contribute](CONTRIBUTING.md), also without code:
[ten small tasks](docs/good-first-issues.md) · [Apache 2.0](LICENSE)
