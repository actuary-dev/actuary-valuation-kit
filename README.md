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

To add the assistant, which works through longer requests with you, put
`--with "avk-agents @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip#subdirectory=agentic"`
before `avk start`.

On Windows you can double-click [`Start AVK.cmd`](packaging/Start%20AVK.cmd) instead. If a step
fails, see [getting started](docs/getting-started.md).

## Three things to try

1. **Ask a question.** On **Home**, type *what if deaths go up by 15%* and press **Go**. AVK values
   the book again and shows what changed. **See which policies drive it** goes down to the policy.
2. **Change something yourself.** Press **Edit and rerun**, change the valuation date or a rate,
   then **Check and run**. **Compare** shows both runs side by side.
3. **Check it in Excel.** Open **Audit workbook** and choose a few policies. You get a workbook that
   recalculates their projection in live formulas and compares every month with AVK.

A result opens with the answer, then shows the policies behind it:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/studio-what-if-dark.png">
  <img src="docs/images/studio-what-if-light.png" alt="The answer: the best estimate liability of the book and its fall of 3.7% with 10% more deaths">
</picture>

## What it does

| Products | Run types |
|---|---|
| Term, accidental death, critical illness, disability, credit life | Valuation, cases, stress capital, IFRS 17 (general model) |
| Participating endowment | Valuation, cases, stress capital, IFRS 17 (variable fee approach) |
| Unit-linked | Valuation, stress capital, IFRS 17 (variable fee approach) |
| Savings endowment, immediate and deferred annuity, universal life | Valuation, cases |

The [capability manifest](docs/capability-manifest.md) lists the conditions.

An IFRS 17 run shows each step from the opening to the closing balance:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/studio-ifrs17-dark.png">
  <img src="docs/images/studio-ifrs17-light.png" alt="The contractual service margin from opening to closing, with new business, interest, experience and release">
</picture>

- **Every figure can be explained.** Trace an amount to its formula, its assumptions and the
  policies that make it up.
- **Runs can be repeated.** Each run records its settings and a fingerprint of every input.
- **Products are Python.** Build one from formula components and replace a single formula without
  copying the rest. See [build your own Term](docs/tutorials/term.md).
- **It works three ways:** in the browser, as the `avk` command, and from
  [Python](docs/how-tos.md#python-api).

## Use it from your AI tools

AVK connects to Claude Desktop, Claude Code, Cursor, VS Code, OpenCode and Gemini CLI. You ask in
plain words, and AVK calculates: the language model never works out a figure itself.

```sh
avk connect claude-desktop
```

It shows the change to your settings before it writes, and can undo it.
[Install and connect](docs/connect.md) takes two steps. A skill for coding agents is included.

## What it is not

- **Not a certified valuation.** Nobody has approved AVK for statutory reporting. The demo rates are
  invented, and the regulatory settings are examples to check against your own rules.
- **Not fully proven.** A second, independent calculation confirms many options, and some are still
  open. [Reference cases](docs/reference-cases.md) lists both.
- **Not finished.** This is version 0.1. Annuities, savings and universal life have no capital or
  IFRS 17 runs yet.

## Learn more

[Getting started](docs/getting-started.md) ·
[All documentation](docs/index.md) ·
[Valuation Studio](docs/studio.md) ·
[How to run analyses](docs/how-tos.md) ·
[Concepts](docs/concepts.md)

## Contribute

You do not have to write code: checking one policy by hand is a real contribution.
[Good first issues](docs/good-first-issues.md) lists five small tasks, and
[CONTRIBUTING](CONTRIBUTING.md) explains the rest. Please never share real policy data.

To work on AVK itself, install from a copy of the project on [Windows](docs/WINDOWS.md) or
[Linux](docs/LINUX.md).

## Licence

[Apache 2.0](LICENSE)
