---
name: avk
description: Use Actuary Valuation Kit (AVK) to value life-insurance policies - run a valuation, test a shock such as higher mortality or lapses, compare two results, explain what moved a reserve, trace a figure to its formula, or build a new product. Use when the user mentions AVK, a run file such as valuation.json, reserves, best estimates, IFRS 17, embedded value or stress capital from AVK.
---

# Actuary Valuation Kit

AVK projects each policy month by month from a **run file** (JSON) and writes CSV results.
Products are Python formula components, compiled before a run.

## Rules

1. Every figure you give comes from an AVK result. Name the run, column, basis, case and step. Never
   estimate, round silently or fill a gap from memory.
2. Read totals at projection step **1**: it is the valuation date. Step 0 is internal.
3. Check before you run: `avk check` validates inputs in seconds and names what to fix.
4. Never edit the user's run file or tables. Copy, change the copy, and show the difference first.
5. Ask before a run of more than a minute (`avk estimate <run file>` gives the time once similar runs
   are recorded), and before anything is approved or replaced.
6. Keep real policy data on the user's computer and out of messages, commits and issues.
7. Say what a result does not cover: AVK's demo basis is invented, and `avk capabilities` lists what
   each product supports.

## Choose the way in

- **AVK tools are connected** (`list_runs`, `submit_run`, ...): use them. Order: `list_templates` or
  `open_run_file`, `submit_run`, `wait_job`, `get_measure`. `more_tools` lists the rest.
- **Only a terminal**: use the `avk` command. `avk --help` lists every command by purpose.
- **The user prefers a screen**: `avk start` opens Valuation Studio on a ready demonstration.

## Everyday work

```sh
avk demo generate work/demo --product TERM --count 1000 --seed 209   # an invented book to try
avk check work/demo/valuation.json                                   # validate, projects nothing
avk run work/demo/valuation.json                                     # prints the result files
avk run work/demo/cases.json                                         # the same book with a shock
```

| The user asks | Read |
|---|---|
| to run, change an assumption or add a shock | [references/run.md](references/run.md) |
| what changed, why, which policies, which formula | [references/explain.md](references/explain.md) |
| for a new product, benefit or rule | [references/extend.md](references/extend.md) |

## When something fails

AVK's error names the file, column and row and says what to change. Quote it, fix that one cause and
run `avk check` again. Do not work around a check: it protects the figures.
