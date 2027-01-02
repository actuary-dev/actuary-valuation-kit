# Valuation Studio

Valuation Studio is a local web front end for AVK. From one browser tab you can:

- ask a question about your book, and see the run that answers it;
- choose a run file and change its run type, valuation date, products, scenarios,
  cases, stresses and IFRS 17 settings;
- edit product parameters, product features (unit-linked and participating variant
  tables), assumption tables, factors and scales, and the model points themselves;
- run Valuation, Sensitivities, StressCapital and IFRS 17 measurement or roll-forward;
- read headline results, case impacts, IFRS 17 groups and roll-forwards, charts and
  every output table, and compare two runs;
- write an [Excel replica workbook](excel-replica.md) for up to 50 selected model points
  that recalculates the projection in live formulas and reconciles with the run's results.

The studio drives the same public API as the `avk` command. It never changes a workspace:
each run is composed into its own folder as an ordinary run file, with edited tables
written next to it, so any studio run can be repeated with `avk run`.

## Start the studio

Install the `ui` extra and start the server:

```sh
uv sync --extra ui
uv run avk-studio
```

From a wheel, install `actuary-valuation-kit[ui]` and run `avk-studio`. The studio opens in your
browser. It listens on 127.0.0.1 only: it reads and writes local files and is meant for one
person on their own machine.

Other accounts on a shared machine can reach 127.0.0.1 too. The link the studio opens and prints
therefore carries a key, and the studio answers only a browser that has used that link. A
bookmark of the plain address works until that browser is closed. The key is kept in
`HOME/access.key`; delete the file and restart to issue a new one.

| Option | Meaning |
|---|---|
| `--home FOLDER` | Where workspaces, runs, demo books and audit workbooks are kept (default `~/avk-studio`). Keep it outside synced folders. |
| `--port N` | The port (default 8765). |
| `--no-browser` | Do not open a browser. Open the printed link yourself. |
| `--idle-minutes N` | Delete unsaved changes after this long without use (default 480). |

## First result

1. On **Home**, press **Try the demo**. The studio makes an invented book and values it.
2. Read the answer at the top of **Results**: the headline figure, what changed since the run
   before, and why.
3. Go back to **Home** and choose another question, or type what you want.

### What Home understands

**Home** answers these requests without a language model. Your own wording works, as long as the
subject is in it.

| You type | What happens |
|---|---|
| what if deaths go up by 10% | One case runs beside the base. Deaths, lapses, expenses, inflation and interest work, up or down. |
| which policies drive the change | The policies with the largest change in the open run |
| compare this month with last month | The two latest valuation dates side by side |
| do the same as last month | The assistant sets it up and asks for the new list. Without the assistant, **Import policies** opens |
| change the mortality rates | **Assumptions** opens at the tables |
| what does this run not cover | The limits of the open run, and the run types it leaves out |
| show the reserve of policy DEMO78 and why | The results of that policy, and the way to its calculation in Excel |
| IFRS 17 opening to closing | The roll-forward run, with each balance step by step |
| capital under stress | The stress run, with the capital of each stress |
| give me an Excel I can check by hand | A workbook of live formulas |
| send it to a colleague | A review pack to download |

A percentage moves deaths, lapses and expenses by a share of the rate. It moves interest and
inflation by percentage points: 1% lower turns 4% into 3%. Without an amount, a what-if uses 10%,
or one percentage point. A follow-up question is about the run you opened last.

**Value my own policies** takes a list from Excel or CSV through **Import policies**. **Link it** opens a folder that already holds AVK run files.

A question starts its run at once when nothing was edited, every check passes and the run is
expected to take less than three minutes. In every other case the review opens first: it says
what will be valued, and the run starts when you approve it.

## Ask the assistant

**Ask** in the top bar, or `Ctrl+K` (`⌘K` on a Mac), opens the assistant on any screen. It knows which screen,
book and runs you are looking at. It is served by AVK Agents, not by `avk-studio` alone:

```sh
avk-agents serve
```

Without it, everything else in the studio works, and **Home** answers the requests listed above.

- An answer shows its figures as cards with a chart or a table. **Open** on a card goes to the run
  and the table the figure came from.
- A change is a proposal first. It lists each value before and after, with the time it needs.
  **Run it** starts it, **Change** lets you type other values, **Not now** leaves everything as it is.
- `Esc` closes the panel. A conversation can be reopened from the clock in its header.

**AI settings** chooses the model that answers. Models on your own computer come first, then
services with a free model, then paid ones. **Save and test** stores the key and tries it. The key
is kept by the assistant on this computer and is never shown again. It is only used for the address
it was saved for, so a new address needs its key again. For a gateway of your own choose **Another
address**, and paste its key if it needs one. The page states what leaves
the computer with the model you chose.

## Ask with evidence

These screens show when `avk-agents serve` runs the studio. Most are under **All screens**, in the
group **Agents**.

- **Ask with evidence** answers a question about your valuations in a written answer. Select a figure
  to see the run, the inputs and the method behind it. **How it was made** lists the steps, and
  **Checks** says what was verified before the answer was shown. **Past answers** keeps every answer
  and every figure, to search and to export.
- **Results**, **Explore** puts two valuations of a product on charts: every basis side by side, each
  recorded shock up and down, and the movement step by step. **Compare answers** shows two answers
  with their figures. Each figure opens its evidence, and **Ask about this** takes it to a new
  question together with the two valuations.
- **Operations**, **Agent decisions** holds what the agents ask before they go on: which reading of a
  question you mean, whether to start a run, whether an answer may be released.
- **Review answers** lets a second person read an answer, score it and sign it off. Nobody reviews an
  answer to their own question.
- **Tuning** lists what the agents are set to and the file that holds each setting. An administrator
  can try another value: the agents answer the test questions as they are set now and with the new
  value, and the screen says which measures got worse. Nothing is changed until you edit the file.

The agents read a second copy of each finished valuation, with its inputs, so that the figures
behind an answer cannot change. Nothing is copied until you open **Ask with evidence** or
**Explore**, or ask a question there, for the first time. After that each new run is copied when it
finishes. The copies need disk space of their own, and results above 500 MB are not copied. They are
in `HOME/assistant/runstore` when `avk start` opened the studio. With `avk-agents serve` they are in
`.avk-agents/runstore` in the folder you started it from, or in `runstore` in the folder that
`AVK_AGENTS_HOME` names. When you delete a run in **Results**, its copy is deleted too.

The button with your name sets who you act as: a viewer, a requester, a reviewer or an
administrator. The name goes into the record of each question, decision and review. It is not a
sign-in: AVK does not check who you are. The studio forgets it after half an hour without use, or when
you choose **End session**.

## Build a new product

**New products** takes a description in your own words, for example "a term product whose sum
assured falls evenly to zero over the term". It first asks
what it must know: leave a question empty to take the usual answer. It then shows each stage, the checks, the files it
wrote and a report of what was and was not checked. **Use this product** adds it to the products
you can run. Its label says what was checked, by whom and when. **Ask for a change** builds it again. **Discard** takes the product
out of use and moves its files to the folder of the build. The files go
into your own folder: AVK itself is not changed. This screen needs the assistant and a model that
can write formulas.

## Run files

Studio reads [both run-file versions](run-files.md), as JSON or YAML, in the linked folder and one
level below it. A changed run keeps the version of the file it started from. A run file that
cannot be used stays in the list with the reason, for example a setting given twice.

Policies are selected by the identifier column of each table: `Policy ID` for credit life,
`Policy Number` elsewhere. Identifiers are compared as written, so `0001` and `1` are two
policies. **Select every match** covers the whole book, not the rows on screen. A shorter
selection is labelled as a sample with the full count beside it.

A selection cuts the book of the run file. A run in which a case, a stress or the opening of an
IFRS 17 roll-forward values a policy file of its own is refused, because that part would keep
all its policies.

## Unsaved changes

Changes you have not run yet are kept in `HOME/drafts`, not in the browser. Only your account can
read that folder. They belong to the open browser session:

- a page reload or a restart of the studio keeps them;
- closing the browser, **End session**, or eight hours without use removes them;
- another browser or account does not see them.

A run keeps its own copy of its changes, so a finished run can always be reopened with **Edit and
rerun**. If the studio stops answering, the page says so, shows when it last heard from it and
keeps your changes on screen. They are saved when the studio answers again.

## Screens

The list on the left starts with the screens most people need: **Home**, **Assumptions**, **Import
policies**, **Results** and **Compare**. Press **All screens** to see the others, and the run file and **Check and run** at the
top of every page. The studio remembers the choice in this browser.

| Screen | What it does |
|---|---|
| **Home** | Ask a question in your own words, press one of ten common tasks, or open a recent run. A task that waits for a run says so. |
| **Books** | Link a folder of policy data, tables and run files, or generate an invented demo book for any demo product (unit-linked books can include the funding, settlement and pension variants). Lists the folder's run files with their run type, products and valuation date. |
| **Import policies** | Turns a CSV, Excel or Parquet list into a valuation: choose the file, check one table that shows how each column is read, then pick the assumptions, compare totals and rejected rows, and value the policies. A product you added is in the list too. A unit-linked book has one more step for its fund holdings, and a participating book an optional one for the capital of each policy; the file can be another sheet of the same workbook. All tables are checked and written together, and a policy with a rejected holding stays out of the book. Studio keeps an unfinished import, and reuses confirmed columns for the next file. That file goes on from the book before it: the import offers the next month end and last month's assumptions, and the result shows the change since then. See [policy import](inputs/importing-policies.md). |
| **Run setup** | The run file to start from and every change made to it: engine settings, valuation date, run type, products and riders, scenarios, sensitivity cases, stress sets, correlations, IFRS 17 options and dynamic lapse. Solvency II, United States statutory reserves and United States annuity reserves each have a card with their settings, where each figure comes from and what happens when a field stays empty. **Check and run** checks the composed run without projecting, shows what it will value and starts it once you approve. |
| **Product** | Each product's parameters and keyed feature tables, grouped by subject, with each field's rule; values outside a rule turn red. Also the output dictionary: every output column, the formula and basis it comes from, and its definition. |
| **Assumptions** | Every table the run reads, grouped as mortality and morbidity, persistency, expenses and commission, interest and economic, factors and scales, reinsurance and analysis. Edit cells, paste or upload a CSV, or scale a selection with **Adjust values**. Keyed tables can be edited as a grid. |
| **Policies** | Browse, filter and summarise the policy data. Select policies to value a subset, or to take into an audit workbook. |
| **Results** | The answer of each run first: one headline figure, what changed since the run before and why. Then the measures on that date, what each case or stress does and the policies behind it, sliders to [try a change](#try-a-change), one policy by number, what the run does not cover, IFRS 17 balances from opening to closing, charts by month, every output table and the run record with the SHA-256 of every input. **Full screen** shows one answer with its chart for a meeting, and **Copy picture** and **Copy table** take it to a slide or Excel. **Edit and rerun** reloads a run's changes into the setup. |
| **Compare** | Two runs side by side, starting with the two latest of one kind: the change in the headline figure, how much of it comes from policies that left, came in or are in both, and what was changed, then headline and column differences, and the policies that moved most. |
| **Audit workbook** | Writes and lists the formula-driven Excel workbooks of a completed run. |
| **Review pack** | Writes a self-contained pack of a finished run, or of a run read against an earlier one, to hand to a reviewer: what needs attention, control totals, results, differences and open decisions. It records no approval. See [review packs](review-packs.md). |
| **Operations** | The [operator guide](operator.md) on screen: validate a book, run it as a governed, research or plain job in the job store, watch, resume or cancel it, compare base and shock, trace an amount to its formula and policies, download the redacted run record and keep the approval register. |
| **New products** | Describe a product and follow it while it is written and checked. |
| **AI settings** | Choose, test and remove the model behind the assistant. |

A line above the page leads through the first steps: what is on the page, and one thing to press
next. Close it and it stays closed in this browser.

The number of changes to the base run file shows in the top bar, with **Discard** to drop
them. Every run stores the list in `changes.json`.

## Reading results

The best estimate liability counts income as positive. Above zero, the policies are expected to
bring in more than they pay out, so a rise is good for the insurer.

**Results** shows the figures on the valuation date and names it. Charts show each month by
its date: projection step 1 is the first month after the valuation date. A single path gives its own value.
For multiple economic paths, Studio matches the scenario IDs in the aggregate file
to the IDs and probabilities stored for that product in `run_record.json` under
`scenario_sets`. The overview names the measure and shows a probability-weighted
mean. A missing amount on a positive-weight path leaves that metric blank.
If paths are missing, duplicated or have no recorded probabilities, Studio withholds
the mean. Rerun older multi-path valuations to capture the probabilities.

**Charts** shows an individual path. Change **Path** to inspect a different one.
In **Compare**, the chart aligns the selected scenario month by month from the valuation date across
both runs. A missing observation leaves a gap. The policy table has its own path
selector. Confirm that the two runs use the same economics, currency, reporting
basis and policy population before interpreting changes.

The policy table of a run holds opening values, one step before the headline figures of most
products. For **Policies that drive the change** and **Largest policy movements**, Studio calculates
the values by policy at the step of the headline and keeps them only when they add up to the
published figure exactly. Where that is not possible, it shows the opening values and says that they
do not add up to the result: with several economic paths, a case with its own policies, inputs that
have changed since the run, or more than 100,000 policies.

The IFRS 17 overview shows ten groups at a time. The first row totals every group
in the displayed file, including groups on later pages. A count of missing or
non-finite values replaces any affected total. Releases keep their exported sign.
See [output conventions](output-conventions.md) for the signed reconciliation.

### Can B be read against A?

**Compare** reads both run records. Check the currency before subtracting amounts.

| Aspect | Compared by | When it differs |
|---|---|---|
| Run scope | Specification digest | Information, also when missing |
| Run type, projection horizon | Recorded run settings | Review |
| Valuation date | Recorded run settings | Information for a comparison across periods |
| AVK version | Engine version | Review the change log |
| Compiled formulas, per product | Kernel identity | Review the model change |
| Input contents | SHA-256 of each input, matched by file name | Review the named files |
| Economic paths, per product | Path IDs, probabilities and measure | Review all differences |
| Currency | Shared currency of each run | Block subtraction. Review an unknown currency. |
| Policies, per product | Count and table digest | Review at one date. Information across dates. |
| Cases and settings | Changed keys except batch size and those covered above | Review |

Expect entrants and exits across dates. Review missing policy evidence in
older records. To record currency, rerun an older file and set `Currency` if the
data lacks it. Only names, counts, digests and identifiers appear.
Review each `review` row before attributing a movement.
A `block` row means the amounts cannot be subtracted.

Use `avk.api.pair_checks(record_a, record_b)` for the same checks in Python.
`avk.api.pair_digest(record_a, record_b)` identifies that ordered pair. It returns
`None` if either scope digest is missing.

### Comparing policies

Choose two completed runs with a common seriatim file. Check the policy and headline
steps before reconciling them. The Term seriatim file takes its present values and
per-survivor reserves at step 0 and annualised premiums at step 1. Its headline uses
step 1. The screen gets the timing from the installed product catalogue.

Studio compares the full
selected path by exact policy number. `00001` and `1` remain distinct. Duplicate or
blank identifiers stop the comparison. The browser receives up to 25 rows ranked
by absolute movement, plus counts and eligible totals for the full comparison.

Book totals follow the [output dictionary](operator.md#the-output-dictionary). A seriatim
column receives totals only when its dictionary row is `Summable`, for example Term's
`MCEV_PVFP_BE`, `MCEV_PV_PREMIUM_BE`, `MCEV_BEL_BE`, `MCEV_FCC_BE` and
`Annualised_premium`. For such a measure the change from A to B includes the change on
continuing policies, the amounts of entrants and the negative of amounts on exits. For
example, continuing policies add 100, entrants add 50 and exits remove 30. The net
increase is 120. A missing measurement on an existing policy suppresses that side's total
and the breakdown. Per-survivor values, ratios, codes, time indices and columns missing
from the dictionary show individual matched differences only. The response names the
measure's kind, units, sign, aggregation rule and the evidence for its classification.
Raw data remains available on **Tables**.

### Where an amount comes from

Press a figure on **Results** or **Compare**, or an amount in **Tables**. One window shows the
formula in words, the columns it reads or adds up from, the policies that weigh most, the
tables it looks up with their recorded SHA-256, and the run it came from. A command rebuilds
the listed policies in Excel when the run wrote them. Press a column to trace it in turn.

A change opens its two figures and the policies that moved it. The combined capital of the
stresses and the IFRS 17 tables have no trace: the window says so, and shows the policies or
the contract groups that weigh most where the run wrote them.

"Other policies" are known and only not listed. "Unresolved" is a difference that nothing
explains, and a sound run shows 0. Where the run did not write the values by policy for that
date, AVK calculates them from the inputs of the run and shows them only when they add up to the
figure. That covers valuation and sensitivity runs of up to 100,000 policies. `AVK_OPERATOR_VISIBILITY=aggregate`, set when
the studio starts, keeps policies out of this window. A figure over several economic paths asks for
one path first.

## Run folders

Each run has a folder under `HOME/runs/`:

| File | Content |
|---|---|
| `run.json` | The composed run file: the base run file with absolute paths, changed settings, and edited tables under `Inputs.Replace`. |
| `inputs/` | The edited tables, written in the format and source of the tables they replace. |
| `setup.json` | The studio's changes, to reopen the run's setup. |
| `changes.json` | Each difference from the base run file: settings, parameters, tables (cells changed) and selected policies. |
| `output/` | AVK's outputs: aggregate and seriatim tables, case impacts, IFRS 17 tables, logs, status and `run_record.json`. |
| `audit/STAMP/` | Each audit workbook, its request and its result. |

A composed run with no changes gives byte-identical outputs to `avk run` on its base run file.

## Try a change

The answer of a valuation has four sliders: deaths, lapses, interest and expenses. Move one or
several and the effect on the headline figure shows beside them, marked **Estimate**. Deaths,
lapses and expenses move as a share of their rates, interest by percentage points.

Each move values the run's own setup again, without and with the change, as one case. To answer
quickly it does this for at most 1,000 policies, drawn by chance and the same ones each time. The
screen says how many were used. A book with a few large policies can move differently from its
sample, so use the estimate to look around and not as a result. A book of 1,000 policies or fewer
is valued whole.

**Run the whole book** starts an ordinary run with the same change. It uses the setup of the
result on screen, and leaves the changes you are working on alone. The sliders are not shown for
products that take no cases, for results over many scenarios, or for other run types. The policies
of the sample are kept in the folder of the run and are deleted with it.

## Results in Excel

Press **Excel** on **Results** to download the figures of a run as one workbook. The first sheet
holds the run, its headline figures and a list of the other sheets. Each table of the run has its
own sheet, with the name in words above the column name AVK uses. A table of more than a million
cells is listed there and stays a file to download under **Tables**. The amounts are values; an
audit workbook holds formulas.

## Audit workbooks

Choose up to 50 model points on **Policies** or in the **Audit workbook** screen, the
product, and for a Sensitivities run the case. The workbook is written by
[`avk replicate`](excel-replica.md) from the run's own `run.json`:

- every projection cell is a formula translated from the product's compiled formulas;
- a Checks sheet compares every column and month with AVK's values for the chosen policies;
- the workbook reconciles AVK's values with the run's seriatim output for every testbed policy;
- **Verify** recalculates the written workbook for each testbed policy, with AVK's evaluator
  (`offline`) or in Microsoft Excel (`excel`, Windows with Excel installed), and reports PASS
  or the largest difference.

Replica workbooks cover the valuation projection. For StressCapital and IFRS 17 runs, the
studio writes the workbook from the run's inputs on the valuation basis, without the run-type
aggregation; the History card says so, and there is no seriatim reconciliation.

## Limits

- Tables of more than 20,000 rows are read-only in the studio; edit them in their files.
- Case names may contain letters, digits, spaces, `_`, `.` and `-`.
- An audit workbook covers one product, one scenario path and one case.
- Runs and audit workbooks run one at a time in worker processes; **Stop** ends one.

## Front-end development

The front end source is in `studio/` (React, TypeScript, Vite and Tailwind). The build is
written into `src/avk/ui/studio/static`, which the Python package serves and ships.

```sh
cd studio
npm ci
npm run dev     # http://localhost:5173, with /api sent to a running avk-studio (AVK_STUDIO sets its address)
npm run mock    # the same, with an invented assistant that answers without a model
npm test
npm run build   # rebuilds src/avk/ui/studio/static
```

Commit the rebuilt `src/avk/ui/studio/static` with any front-end change.
