# Changelog

## Unreleased

## 0.2.0

- **[Solvency II health module](docs/solvency-ii.md#riders-that-are-health-business) for riders.** Name the
  accidental death, critical illness or disability riders that are health business under `Capital.Health`,
  with your country's accident ratio. Without it riders count with the life risks, as before.
- **[What the Solvency II run covers](docs/solvency-ii-scope.md)** on one page: products, rules left out, and
  simplifications with the way each moves the result.
- **[US GAAP](docs/us-gaap.md) for all five United States products.** Run `USGAAP` to see balances
  by issue year and group. Supply the opening folder and actuals to explain the change.
- **[Minimum death benefit under section 7702](docs/united-states.md#minimum-death-benefit-under-section-7702).**
  Set `US_7702` for United States universal life in valuation, cases or statutory reserves.
  It is off by default. US GAAP cannot use it.
- **[Compare an old Excel model as it is](docs/old-excel-models.md).** `avk compare-excel` values the policies
  of your workbook and shows which change of rule gives its figures. `--suggest-map` finds where the
  workbook holds its policies, rates and results, and asks about everything it is not sure of. A connected AI
  can propose the map with `map_workbook`. It sees titles and no amounts, and you confirm its guesses.
- **One app.** The questions, decisions, reviews, charts and settings of the agents are in the Studio, under
  **All screens**. The Agent Console is gone: a saved link to `/console` opens the same thing in the Studio.
  `avk-agents serve --agents-only` is the new name of `--console-only`, which still works. The recorded
  showcase is gone: `avk-agents serve --world` shows an invented world live.
- **The agents answer from your own valuations.** **Ask with evidence** and **Explore** read each finished
  valuation of the Studio. They keep [a second copy](docs/studio.md#ask-with-evidence) from the first time you use them, and
  deleting a run deletes its copy. "What is the best estimate liability?" now gives the figure that Results
  shows. Until now it gave the reserve held. An empty screen says why, and has the one button that helps.
- **[Move a slider on a result](docs/studio.md#try-a-change)** and see at once what other deaths, lapses, expenses or
  interest do to it, estimated on at most 1,000 of its policies. **Home** lists ten tasks to start from.
- **Many scenarios run faster.** With 100 scenarios, 1,000 participating policies take 4.2 seconds instead of
  7.1, and 1,000 unit-linked policies 5.9 instead of 8.1. The results are the same to the last bit. The first
  run after the update compiles again, and so does the first run that asks for other result columns.
- **Results tables for connected AI tools.** Read the [first steps](docs/getting-started.md) and
  [ten worked requests](docs/ten-wishes.md). Ask for a [table](docs/connect.md#4-make-a-product)
  of nonzero totals for each case and scenario.

- **Solvency II and the United States reserves run from the Studio.** Choose the run type on Run setup,
  fill in its card, check and run. No run file has to be written by hand, and a product of your own
  gets the fields of the product it is made from. [The Studio](docs/studio.md).
- **United States universal life with a no-lapse guarantee, with its statutory reserves.**
  `US_UNIVERSAL_LIFE` gives the net premium, deterministic, stochastic and minimum reserve under VM-20,
  without policy loans and withdrawals. An independent calculation gives the same figures.
  [The method](docs/united-states.md#universal-life-with-a-no-lapse-guarantee).
- **Any AI plugs into AVK.** A model behind any web address that speaks one of the usual languages, or
  a command-line tool such as Codex, Gemini, Claude Code or opencode, can do each of three jobs: the
  chat, writing a product, and checking what another one wrote. Choose them on the AI settings page or
  with `avk plug`. One AI is enough, and a second one that checks the first is your choice.
  [How to choose an AI](agentic/docs/assistant.md).
- `avk extend new --basis` asks for `inflation` when a gross premium reserve counts expenses and says
  nothing about their rise. Until now it took no rise, which makes the reserve too low. Products that
  you made earlier keep their figures: look at `[expenses]` in their `basis.toml`.
- Every product that an AI wrote has a label: which AI wrote it, what AVK checked, and whether a
  second calculation agrees.
- Your own AI tool can build, check, compare and run a product through AVK's tools. You put the
  product in use yourself. `avk connect codex` adds AVK to Codex.
  [How to connect your tool](docs/connect.md).
- The AI that writes a product can look facts up in your own servers and web APIs, if you allow it for
  builds (`avk connect mine on NAME --builds`). It may only read there.
- **Changes in how things work.** An AI outside this computer gets no rows of single policies unless
  you switch them on. Claude Code as an AI of AVK needs an Anthropic API key. `avk extend enable` asks
  for AVK's own checks, and shows an open second calculation on the label. `AVK_BUILDER` and
  `AVK_BUILDER_MODEL` are not read any more: AVK says which `avk plug add` command replaces them.
- **United States fixed and income annuities, with their statutory reserves.** `US_FIXED_ANNUITY`
  and `US_INCOME_ANNUITY` support valuation and cases, with the reserve before VM-22 and the
  own-assumption value. The new run type `USAnnuityReserves` gives the reserve before VM-22 and
  under VM-22, without the standard projection: the stochastic and the deterministic reserve, both
  tests and the minimum reserve, on scenario files that you supply. An independent calculation gives
  the same figures. The chat can give each amount. [Annuities](docs/united-states.md#annuities).
- **United States level term and whole life, with their statutory reserves.** `US_TERM` and
  `US_WHOLE_LIFE` give the net premium reserve of VM-20 for every policy. The new run type
  `USReserves` adds the deterministic and the stochastic reserve, both exclusion tests and the
  minimum reserve, on scenario files that you supply. An independent calculation gives the same
  figures. Policies issued before 2020 are refused.
  [What is covered, and what is not](docs/united-states.md).
- The chat explains a United States book: the net premium reserve of a valuation, and each amount of
  `us_reserves.csv` with its meaning. A figure that it traces now says what it means, for every product.
- Add the run type `SolvencyII` for every built-in product except those of the United States, under
  the rules in force today and those that apply from 30 January 2027. It reads EIOPA's monthly workbook
  and gives the best estimate, the
  risk margin, the Solvency Capital Requirement and the Minimum Capital Requirement. The assets come
  from a CSV. The run says beside each figure what it leaves out, and AVK is not an approved regulatory
  tool. The [method](docs/solvency-ii.md) names the article behind each step. No existing result changes.
  A `Balance_Sheet` block adds the balance sheet, the own funds that count and the two coverage ratios.
  With `Opening_Run`, the run also shows how own funds moved since the run of an earlier date.
  A `Guarantees` block values universal life, unit-linked and participating policies on many paths of
  interest rates and fund returns, so that the time value of their guarantees enters the provisions, the
  capital and the movement in own funds. On each path the participating bonus rule answers to the fund.
- **Figures change: three faults that the second calculation found are mended.** The
  [validation report](docs/validation-report.md) has the smallest case of each. The amounts are for
  the invented demo of 10,000 policies.
  - IFRS 17 at the current rate now earns interest from the first month, for term, credit life and
    the riders. Term's best estimate moves by 0.30% at 31 December and by 1.97% at 30 June.
  - The premium share of the IFRS 17 renewal expense is charged on every premium, at the rate of its
    policy year. Only premiums paid more often than yearly are affected, so the demo does not move.
    A policy in force also keeps its renewal expenses in policy years beyond the length of the
    projection. They were missing there.
  - Term cedes the share of the cover above the retention that its basis names (`Reinsurance
    Retention Limit proportion`), as credit life and the riders do. In the demo a quarter less is
    ceded. The reserve held after reinsurance rises, by 2.4% in month 1, 2.5% in month 12 and 1.8% in
    month 60. So does the required solvency capital, by 6.0%, 6.0% and 5.6% in those months. A
    share below 0 or above 1 is refused. A reserving basis that you add to term, after reinsurance
    or with its own required capital, follows the same share.
- **Figures change: a policy in force now brings its own reserve.** Term, credit life and the riders
  charged the whole opening reserve to the first month, as if a policy that is years old set it up
  then. The first month showed a loss that nobody made. Now the reserve is there at the valuation
  date and earns interest. A policy that starts after the valuation date still pays for its first
  reserve. For the invented demo of 10,000 policies, in millions:

  | Product | Value of future profits at the valuation date | Net profit of month 1 |
  | --- | --- | --- |
  | Term | 32.74 to 35.07 | -2.96 to -0.62 |
  | Credit life | -2.00 to 10.00 | -12.33 to -0.29 |
  | Accidental death rider | 11.09 to 12.69 | -1.54 to 0.07 |
  | Critical illness rider | 13.38 to 21.17 | -8.60 to -0.78 |
  | Disability rider | 16.93 to 21.04 | -4.28 to -0.16 |

  Net profit is before the cost of capital. An IFRS 17 run shows the same values. They move at
  projection step 0, so a result page or a case comparison that reads month 1 shows the same value of
  future profits as before. Reserves per policy, required solvency capital, stress capital, every
  IFRS 17 measure and all later months stay the same. Products made from these five move in the same
  way. A product of your own that replaces `net_reserve_pp`, as a basis that is held does, must also
  replace `opening_reserve_pp`: AVK refuses to load it until it does. The [validation report](docs/validation-report.md) has more.
- `avk check` names each Term setting that is set and that no formula reads.
- **Figures change:** stress capital and the IFRS 17 risk adjustment held catastrophe capital for a
  policy months before its cover started. They now count it from the month end before the start, as
  the best estimate does. Only a catastrophe that is taken at once, as a share of the lives, is
  affected. The demo has none: it raises mortality for a year instead, so its results do not move.
- **Figures change:** a rider that starts on the 29th, 30th or 31st, valued at the end of a shorter
  month, was one month late: a premium due on 31 March 2026 arrived in April in a valuation at
  28 February. The last day of a month now stands for the days that the month does not have. Every
  demo policy starts on the 1st, so the demo does not move.
- An IFRS 17 renewal expense table that ends before a policy year that the run reaches is refused.
  The missing years cost nothing before.
- A reinsurance retention below 0 is refused for term, credit life and the riders. It ceded more
  than the cover.
- A case that changes a setting of one product no longer changes it for another product of the run
  that reads the same settings, such as term and a product made from it.
- IFRS 17 group totals and the scenario totals of the guarantee cost add their rows in a fixed order.
  Before, the last digit could depend on the number of threads of the computer. The invented
  unit-linked book now has the same opening balances each time that it is made.

- Start: the browser opens at once, and less is downloaded and installed. The packages for the
  notebooks and for measuring are no longer installed with AVK.
- Start: on Linux and macOS a closed terminal or a `kill` also stops AVK, and the next start uses
  the same address. The start log no longer holds the key to the Studio.
- Home answers a sentence such as "what if deaths go up by 10%" with a run, without an AI model.
- Results: press any figure for its formula in words, its inputs and its largest policies. Show one
  answer full screen, copy it as a picture or a table, or save the results as an Excel workbook.
- Compare names the policies behind a change, and its parts add up to the headline.
- Import: next month's list keeps last month's choices and is compared with that book.
- The Studio works on a phone and with the keyboard. It no longer goes blank when its server stops.
- The assistant checks a run for anything odd, repeats it for a new month, writes a report and shows
  what each change does alone and together. It takes several requests in one message and asks when
  it did not use one of your words.
- A reserving basis can be described in the chat or in a file. It can be after reinsurance, show the
  capital that it would require, or become the reserve that is held. Before that last step, AVK lists
  every result that moves. `avk extend new --basis` also writes the reserve by hand and the second
  calculation. See [which products can take a basis](docs/extending.md#which-products-can-take-a-basis).
- `avk extend`: nine finished example products, the newest a family income plan that pays every month
  after a death. By hand you can start from every built-in product, now also credit life and the riders.
- A product made from term also runs stress capital, IFRS 17 and its roll-forward, and the movement
  between two valuations is explained for it.
- A page for people who do not program: [ten minutes](docs/tutorials/ten-minutes.md) from a
  double-click to an Excel file. `Start AVK.cmd` now brings the assistant too.
- An illness shock works for every product that reads illness rates, not only for riders.
- Runs are faster: AVK now computes eight policies at once, and reads, checks and measures faster. On one
  laptop (Intel Core i7-13620H, Windows 11), a valuation of 100,000 term policies went from 4.34 to
  0.57 seconds, stress capital for them from 19.42 to 2.15, and an IFRS 17 measurement of 1,000
  unit-linked policies from 8.43 to 0.80. The first unit-linked run on a computer went from 117 to 6
  seconds. Each figure is the best of six runs, that first run excepted. "From" is the development
  version of 24 December 2026, and the compared runs wrote the same bytes. The new engine has never been run on a Mac. See
  [run times](docs/run-times.md).
- A policy without a `Currency` stops the run, and the message names it. Every invented book is now
  in INR.
- `avk connect` finds the settings of each tool on Windows, macOS and Linux as its maker documents.
  A script builds an extension file for Claude Desktop.

- `avk start` goes from nothing to an open Studio with a demo in one command. `avk-mcp` offers the
  engine to other AI tools as one small server, and `avk connect` adds it to Claude, Cursor,
  VS Code, OpenCode and Gemini CLI, with a preview and an undo. See [connect](docs/connect.md).

- The Studio has an assistant. Ask in plain words for a run, a changed assumption, a sensitivity,
  a comparison or what moved between two runs. It shows what it will run and waits for approval,
  and every figure comes from a run. It uses the model you choose, and answers the common requests
  without any. See [the assistant](agentic/docs/assistant.md).

- `avk extend` adds a product, a feature or a reserving basis as a small package in your own
  workspace, checked by a second calculation before runs may use it. The builder writes such a
  package from a description. See [extending](docs/extending.md).

- An independent validation of the engine recomputes cash flows, IFRS 17 measurement and stress
  capital outside the compiled code, and lists the faults it found. See the
  [validation report](docs/validation-report.md).

- `avk` starts on Python 3.13.

- A rider or credit life policy that starts after the valuation date pays no claim or surrender
  value before its start, and holds no unearned premium or surrender value; the present value
  of its future amounts is still held. Before, riders paid claims and held an unearned premium,
  and credit life paid and held a surrender value before its premium was paid. This changes the
  saved results of the three riders and credit life; policies already in force do not change.
  In the 10,000-policy demo, the best-estimate liability at the valuation date moves by +1.1%
  for credit life and by up to +0.12% for the riders. One month later, credit life reserves
  fall by 23.2% and its stress capital by 24.8%, and rider reserves by 0.8% to 1.5%.

- Riders hold an unearned premium only for the months that the last instalment still pays for,
  and none after the last paid period. Before, the reserve floor went on every year after the
  payment term, and for instalments more often than yearly it used the annual premium in some
  months and nothing in the others. Critical illness and disability hold none for somebody who
  has claimed, because they pay no more rider premium. This changes the saved rider results: in
  the 10,000-policy demo, reserves after five years fall by 0.07% to 0.8%, and at the end of
  the projection, where few policies still pay, by 61% to 87%.

- Analysis reports protect their input files. Policy contributions refuse cases with
  replacement policy data and published CSVs with repeated columns, and count undefined
  values as zero before subtracting. Zero book denominators are reported as unavailable.
  Convergence excludes rounding at the tail boundary, neutral shocks reach zero policies,
  and experience studies preserve leading zeros in CSV identifiers.

- Result columns are named in capitals throughout: `MCEV_bel_BE` is now
  `MCEV_BEL_BE`, and `cashflows_net_reserve_pp_reserving` is
  `CASHFLOWS_NET_RESERVE_PP_RESERVING`. The columns that say what a row is, such as
  `Policy_Number`, `Projection_Step` and `cohort`, keep their names. No figure
  changes. Earlier result files open, compare and trace as before, and commands
  accept a measure in either spelling. **A script or spreadsheet that looks columns
  up by their exact name needs the capitals.** `avk.api.with_column_names` gives a
  table read from any result file the current names.

- Studio and the Agent Console show amounts in the currency the run records, and in `$` when
  it records none. Where products, or two compared runs, have different currencies, each is
  named. A job trace states what the policies leave over and how many have no value, a missing
  change shows no percentage, and closing a tab warns while two sets of edits await a choice.

- Studio, the Agent Console, the review pack, the replica workbook and the command
  line show plain names, such as Net reserve per policy (reserving). The variable
  behind a name appears on hover, or beside it in print. `avk.api.column_label`
  gives the same names to scripts and notebooks.

- Amounts are shown in `$`, or in the currency the run records.

- `avk --help` groups the commands by the job they do and shows examples. Every
  command describes its shared arguments, and files a run writes are listed from
  the current folder when they are inside it.

- The review pack's `report.html` opens with its headline counts, marks each
  state in words and colour, and prints cleanly. Its content is unchanged.

- Excel replica workbooks are redesigned. Control now shows the verdict, the
  headline results beside AVK's and charts of the selected policy. A new Annual
  sheet sums its cash flows by projection year. Columns carry a readable name
  above AVK's, months carry their dates, and rates, factors, survivors and money
  each have their own number format. Projection sheets are named for their basis
  (`Proj Best estimate`). The selector stays at `Control!B4`; the header is one
  row taller, so projections start on row 10, and the overall verdict moves from
  `Checks!G5` to `Checks!H5`. No calculated value changes.

- Valuation Studio shows every state of connections, drafts, checks, runs, imports
  and jobs, with one set of status names and colours. Columns, tables, products and
  cases have readable names, and every screen works in both themes down to 800 px.
  Fixes lost draft edits, repeated submissions, stuck dialogs and hidden errors.

- Stopping a run in Studio reports how it really ended. A run that has just
  finished stays completed, a queued job is recorded as stopped, and a worker that
  cannot start no longer holds up the jobs behind it. Studio also opens when its
  printed link is pasted into a tab that already shows it.

- The Agent Console shows every state of the connection, live activity, decisions and
  reviews, with one set of status names and colours. Runs, tools and steps have
  readable names, charts share one palette, and every screen fits a narrow window.

- The Agent Console no longer sends a question twice when its page is left and
  reopened while the question is on its way. The reopened page shows it as being
  submitted, then clears it or offers it again if it was refused.

- On Windows, a job that runs in the background no longer opens terminal windows, which also
  stayed open after it ended.

- The check stops a run that would add or subtract amounts in two known currencies: stress
  capital and the IFRS 17 risk adjustment over several products, a stress that values
  policies of its own, and an IFRS 17 roll-forward. Before, the amounts were combined as if
  they were in one currency. Policy contributions of a case, a movement and an experience
  study by amount are refused too. Studio shows no total over products in two currencies.
- Review packs watch every file of a run by its full name, also the tables a job writes at
  its end, and miss a product or case that the run record never listed. The currency of an
  import is compared with the book it made, not with every case. An IFRS 17 group that
  begins and ends within the period is no longer called missing. A folder that an earlier job
  used shows only what the last run wrote, and a case can be called `High_aggregate`.

- Studio jobs: a run that ends while it is being stopped keeps its result, a stop during
  start-up is kept, and a job whose folder is gone no longer holds up every later one. A
  check that is stopped before it starts leaves no policy data behind. An audit workbook is
  refused when an input file changed after the run.

- Studio never gives the name of a removed workspace to another folder. Before, unsaved
  changes and the setup of an earlier run could open on another book of the same name.
  Linking the same folder again brings its runs and changes back.

- Studio finds every file that a run file names where the engine finds it, also when the
  run file lies in a subfolder, in a case table or in a stress set that is a file of its
  own. Before, it could show and edit another table of the same name, and the run ignored
  the edit. Two edited tables of one name no longer replace each other.
- Studio refuses a selection of policies when a case, a stress or the opening of an IFRS 17
  roll-forward values a policy file of its own. Before, that part kept its whole book and
  its result was compared with that of the selection.

- Studio no longer opens an imported book with the assumptions chosen first when another
  run file is asked for; it says which run exists. A failed last step of an import can be
  repeated.

- The run record lists the size and SHA-256 of every table the run wrote. A review pack
  shows a blocker when one was changed or removed later, and leaves out a table that the
  run did not write. The trace of an amount names a changed file.

- A case whose own book is in another currency than the base run has no change in
  `cases_impact.csv`, and `avk compare` subtracts no amounts in different currencies. Both
  still show the amounts and say why.

- Review packs: the policy file of a case stays out of a pack that carries its basis, and a
  note, title or file name that shows a policy number does not get in, also for a run that
  wrote totals only. Amounts in different currencies are not subtracted. A missing table of
  a case, a missing economic path, a negative IFRS 17 loss recovery, a roll-forward that
  fails only in total and an incomplete product check are now findings or refusals. Write a
  pack again if it carries its basis and the run had a case with a policy file of its own.

- Agent layer: approving changed parameters no longer makes that run official. Only a
  reviewer's designation does, and its receipt says so. A designation made with an earlier
  build of this unreleased version has to be made again.

- The trace of an amount shows no sum of columns when the formula has a condition that
  depends on the policy, names the file it read, and says when policies are missing from it
  or another build of the engine made the run.

- `avk experience` refuses a number of events that is not whole and warns about rows
  entered twice. A deferred annuity that starts after the valuation date is refused when it
  already has an account.

- The job queue starts no other job while the record of a running one cannot be read, and
  goes on when that of a waiting one cannot.

- Agent layer: decisions leave signed receipts, and compute, basis and release are separate
  permissions. A reviewer can withdraw a decision, and a job or an answer that relied on it
  stops. Before upgrading, let the queue run empty: a queued job that needed an approval has
  no receipt, so the worker cancels it.

- A headline amount in Studio opens its source file, its formula, the columns it adds up
  from and the largest policies, with a command that rebuilds them in Excel.
  `api.trace_run` does the same for the output folder of any completed run.

- `avk experience` compares actual with expected lapses or deaths of Term. It can write
  a proposed table with a run file that tests it, and never changes the current basis.

- Policy import from Excel reads number cells as stored when text cells use a decimal
  comma, keeps the day of a time near midnight, and refuses mapped formulas without a
  current value. Policy numbers that differ only in spaces keep their spelling in every
  table of the book.

- The job queue refuses a job ID that an earlier job used, or that ends in a dot or space.
  A group at its own limit no longer holds up the other groups, and a report on a past
  period shows the states and times as they were at its end.

- Riders and credit life refuse a ceded share outside 0 to 1, and riders a waiver
  discount rate of -100% or below. Such a run used to finish.

- `avk snapshot` refuses a statement with text in dollar signs, timestamps finer than a
  microsecond, and integers that a `number` column cannot hold exactly.

- Job manifests record a digest of the engine's source. The drift report and the comparison
  of two jobs say when the same engine version ran from different source.

- `avk check-product` tests how a product behaves on a run file, for the base and each
  case, and compares it with figures calculated independently. It finds an undefined
  value that a formula uses, also when no total shows it. `avk pack write --product-check`
  adds the result to the review pack of the same run.

- Credit life refuses a lapse probability above 1 after margins and shocks, as Term
  and the riders do. Such a run used to finish with no lapses in the months concerned
  and a reserve that looked plausible.

- `avk compare-models` shows what an extension model changed against its template,
  formula by formula, with the formulas that read something changed.

- `avk schedule drift` compares the published months of a schedule with limits you
  state, from month to month and over the whole range, and names the inputs, formulas
  and engine versions that changed.

- A split job can take the unchanged shard results of an earlier job
  (`avk job split --reuse`). A result is taken only when the kernel would read exactly
  the same arrays in the same environment, and its files still match their digests. The
  manifest names every reused result and says what changed for the others.

- `avk snapshot` takes a read-only snapshot of database tables with a receipt that the
  destination acknowledges once. `avk journey` records how long each step of a
  valuation takes, on request, and compares it with figures you enter.

- Review packs of an IFRS 17 run have a section that ties the measurement and the
  roll-forward, with the file and column of every figure. `avk pack verify` works it
  out again. Packs name the opening and prior-assumption tables of a roll-forward by
  their case; they used to call them all Base.

- Runs that read Parquet policies no longer leave policy data in the temporary folder
  when a script still holds the check report at exit, or when the process is stopped.
  Folders named `avk-policies-*` from earlier versions can be deleted.

- The riders refuse a mortality, lapse or morbidity probability outside 0 to 1 after
  margins and shocks. Such a policy's amounts used to become undefined and were left
  out of the aggregate without a message.

- The run record keeps the findings of the check and the notes of the run, without
  policy numbers. A case that ends every life no longer stops the run: its undefined
  headlines stay blank in `cases_impact.csv`.

- A mass lapse is refused for the products whose formulas never read it (participating
  and both annuities). It used to change nothing.

- Policy import covers unit-linked and participating books with their companion
  tables. See `docs/inputs/importing-policies.md`.

- A capacity plan for the job queue: named groups with reserved slots and memory,
  limits per group, priorities that rise with waiting, and workers for one group.
  `avk job queue report` shows waiting and running times, missed deadlines, retries
  and slot use per group from recorded facts. Without a plan nothing changes. See
  `docs/job-queue.md`.

- Independent reference cases for the selectable options of the endowment, both
  annuities, universal life and credit life. A check fails when a new option has
  none. See `docs/reference-cases.md`.

- Every product states the last month in which a policy can still have a life in
  force or a cashflow. A research run that stops earlier warns with the years
  needed, and a governed job refuses it. Universal life, both annuities and
  unit-linked settlement keep refusing. See `docs/projection-horizon.md`.

- `avk capability-manifest` and `avk.api.capability_manifest` list what each
  product supports in this build, with conditions and known limits. The check now
  refuses a GPU run and unit-linked cases, which used to fail while running.

- A run calculates from the same bytes it fingerprinted when a delivery, scenario
  file, correlation matrix, case list, stress set or table index is replaced
  while it is read. Direct and scheduled jobs hold a lease like queued ones, so a
  job that slept is not run twice. A scheduled run with a correlation matrix file
  publishes, and an unreadable publication record marks the month invalid.

- Agent layer: a figure from a computed run is withheld once that run is removed
  or its access is withdrawn, also in an answer without enough evidence. Saved
  references are looked up by their exact id.

- Input checks now return typed findings: a stable code, the affected rows,
  the accepted values and what to change, the same for CSV and Parquet at any
  batch size. The check covers every product and the technical-provisions
  settings before projection. Credit life refuses unknown or blank gender and
  smoker labels, fractional ages and moratorium months, and amounts such as
  `1,5`; a blank `Mode`, `Interest Accrue` or loading flag takes its default
  with a warning. Unit-linked and participating books refuse an unknown
  distribution channel in the check. Savings refuses fractional ages. Blank
  policy numbers and ambiguous digit grouping are refused in every product.
  `avk.api.diagnose` returns the findings and `finding_rules` explains the codes.

- Add `avk contributions`, `avk shock-scope`, `avk movement` (term) and
  `avk convergence`, with matching functions in `avk.api`. They tie a headline
  to its policies, show how much of the book a shock reaches, explain the change
  between two valuations and give the sampling precision of a multi-path run.

- Run a monthly schedule from frozen deliveries, queue jobs by lane, build the
  kernels one run file needs, and estimate a run from recorded runs. Each kernel
  compiles once, and `pytest -n` runs tests in parallel.

- IFRS 17 with a cost-of-capital risk adjustment uses the correlation matrix that
  was checked, and the guarantee cost stops when an input changes between its two
  projections. Results are unchanged when no file changes during a run.

- Studio checks, approves, runs, reruns and launches one frozen scope. Every run
  records the scope and its digest before projecting. `Scope_Digest` in a run
  file makes the run refuse to project if anything it values has changed.

- Import policy extracts from CSV, Excel or Parquet: matched columns with
  reasons, reconciled totals, rejected rows with reasons, and a matching you can
  reuse (`avk import`, Studio **Import policies**). Review packs for finished
  runs can be verified offline, rebuilt and compared with an earlier pack, and
  carry correction requests (`avk pack`, Studio **Review pack**). An offline
  Windows package installs per user, upgrades, goes back and removes itself. It
  is not signed.

- Agent layer: questions are bound to the valuation runs you select, and the
  pair is checked again before an answer is released. The movement drill-down
  reports groups outside the list, suppressed groups and the unresolved amount
  separately. The live console no longer falls back to sample data when the
  service is slow or unreachable.

- Studio's **Compare** screen first shows what the two runs share: run type,
  valuation date, horizon, AVK version, compiled formulas, input contents by
  digest, economic paths and currency. Differences that a reviewer must accept
  are marked `review`. `avk.api.pair_checks` returns the same checks from two
  run records.

- Every public output measure is now classified explicitly. A measure register
  declares the kind and units of every seriatim column and of every column whose
  formula gives no clear reading, with the formula reading behind each entry and
  a review status. Two kinds join the output dictionary: contract amounts and
  policy attributes (time indices, codes, indicators, factors). Attributes are
  never summed. A new `Summable` column says whether policy values add up to a
  book amount at one step. Studio's policy comparison, `avk compare` and
  `avk trace` read it instead of their own lists. Term's policy totals are
  unchanged. Participating codes and timing indicators, deferred annuity vesting
  months and factors, and per-life savings reserves no longer read as sums of
  currency.

- Studio comparisons and results now use complete files on the server. The CSM
  roll-forward chart adds each movement with its exported sign. Policy
  comparisons keep identifiers as text and split the movement into continuing
  policies, entrants and exits. IFRS 17 group totals cover every group and are
  withheld when an amount is missing. Weighted scenario headlines match paths
  by identifier.

- Term validation blocks unsafe inputs before any cast: fractional ages and
  terms, payment terms above the policy term, unsupported frequencies, unknown
  status codes, ambiguous digit grouping and non-finite values. Future-start
  policies have no cash flow before issue. Lapse and mortality probabilities are
  checked after margins and shocks. Projections that end before maturity are
  labelled truncated, and governed jobs refuse them. PARTICIPATING and
  UNIT_LINKED check one Currency across the whole book, whatever the batch size
  or source format. See [Term validation scope](docs/term-validation-scope.md).

- Add Valuation Studio (`avk-studio`, `ui` extra): a local web front end for
  every run type. It edits run settings, valuation date, cases, stresses and
  IFRS 17 options, product parameters and feature tables, assumption tables,
  factors and model points; runs Valuation, Sensitivities, StressCapital and
  IFRS 17; shows headlines, case impacts, IFRS 17 groups and roll-forwards,
  charts and every output table; compares runs; and writes Excel replica
  workbooks for selected model points, reconciled with the run's seriatim
  results. Each run is composed as an ordinary run file in its own folder, so
  it repeats with `avk run`. `avk.api` adds `catalog`, `describe_run` and
  `read_input` to describe products, run files and their input tables.

- On Windows, a program reading `run_status.json` or `run_record.json` while
  a run updates them no longer fails the run: AVK retries the replacement for
  about a second.

- Add an experimental float64 CUDA benchmark for stochastic valuation, with
  deterministic policy-block reduction and a CPU parity check. See the
  [local GPU evaluation](docs/gpu.md).

- Add sharded jobs: `avk job split` validates a Valuation run file, records the
  digest of every input and cuts each product into shards of whole 1,024-policy
  blocks and ranges of paths; `avk job work` (optionally `--processes N`)
  computes shards in local worker processes that claim them through the job
  store; `avk job combine` adds every path's stored block partials in ascending
  global block order and publishes the same CSV and Parquet bytes as the job run
  in one process. A worker that dies loses only its shard, which is computed
  again; a recomputed shard is kept only if its bytes are identical. The combine
  refuses missing, changed, misplaced, overlapping or conflicting shards, inputs
  changed since the split, and workers in different environments unless a
  qualification record accepts them. `avk job shards` shows each shard's state,
  and the combined manifest records the bytes stored and read and the time
  taken. Also `avk.api.split_job`, `work_job`, `job_shards` and `combine_job`.
  Run files with `Cases`, the per-policy-month file and product grid reports
  cannot be split. See [sharded jobs](docs/sharded-jobs.md) and the
  [tutorial](docs/tutorials/sharded_job.md).
- Fix `Annualised_premium` overstating non-annual premiums by the payment frequency for
  TERM, ACCIDENTAL_DEATH_RIDER, CRITICAL_ILLNESS_RIDER, DISABILITY_RIDER and NONPAR_SAVINGS.
  Annual payers and saved tables are unchanged.
- Generate `HullWhiteRatesESG` paths one path tile at a time in a multi-path
  Valuation. The run checks every path before projecting and keeps none, so
  scenario memory follows the tile rather than the path count, and the files
  are byte-identical for any tile size. Generators gain `generate_paths` for a
  range of paths (the default slices the full set). `docs/scenarios.md` adds a
  seeded 1,000-path aggregate-only run with the mean, 99.5% value at risk and
  expected shortfall of the best-estimate liability.
- Add operator tools ([operator guide](docs/operator.md)). `avk outputs dictionary` and
  `avk.api.output_dictionary` describe every output column: table, kind (flow, opening or
  closing stock, present value, book ratio, per-policy value), units, sign, basis, step,
  how to combine it, a ratio's numerator and denominator and the owning formula, with the
  evidence for each kind; the [output dictionary](docs/reference/output-dictionary.md) is
  generated. `avk compare` (`compare_jobs`) compares a base with a case or another job at
  one step (default 1), flags zero baselines, missing measures, sign changes and undefined
  values, splits a book ratio's change between its numerator and denominator, refuses
  incomplete jobs and changed results, and marks a comparison stale when inputs changed.
  `avk trace` (`trace_amount`) follows one amount to its formula, the tables it looks up
  and, where policy rows may be viewed, its largest policy/month contributions and their
  sum. `avk report` (`run_record`) writes a redacted run record without local paths or
  policy rows.
- Add assumption-set approvals (`avk approvals`, `approve_assumption_set`,
  `revoke_approval`, `approval_status`). An approval is a decision, written once, over the
  digest of a run file's assumption tables for products, bases and valuation dates; a
  revocation or a superseding approval ends it from a recorded time, and a byte change
  makes a new version. `avk job submit --governed --basis B` (`submit_governed_job`)
  refuses an unapproved, revoked or superseded set before any job exists; `--research`
  runs any set and labels the job. The job manifest gains an optional `governance` label,
  and `avk job replay --register` shows the original decision beside the set's approval
  now. `resume_job` accepts `detach`.
- Add operator screens to Valuation Studio (**Operations**, the `ui` extra): validate a
  book, launch and watch a job, compare base and shock, trace an amount, manage approvals
  and download the run record. `AVK_OPERATOR_VISIBILITY=aggregate` hides policy rows.

- Add UNIVERSAL_LIFE, universal life with a minimum crediting guarantee, on the shared
  account ledger. Flexible premiums (a planned premium times a premium pattern by policy
  year) are deposited monthly; the account pays a premium load, a policy fee and a cost of
  insurance on the net amount at risk (level or increasing death benefit), and is credited
  at the declared rate (the annualised `roi` less a spread, negative included) raised to the
  policy's minimum credited rate when the floor applies. A charge the account cannot pay
  starts a grace period; when it runs out the policy lapses with no value. Surrender pays
  the account less a surrender charge; maturity pays the account. The opening account and
  grace state are policy inputs, validated before projection with the premium patterns,
  floor switch, grace period, ages and projection horizon. Valuation (deterministic or
  stochastic) and Cases are supported on reserving and best-estimate bases; other run modes
  fail in preflight. Add the invented demo (`avk demo generate --product UNIVERSAL_LIFE`),
  saved 10,000-policy valuation and cases tables, and
  [the product page](docs/products/universal-life.md).
- Add `avk guarantee-cost` (`avk.api.guarantee_cost`): the run projected with the crediting
  floor on and off on identical scenario paths, reporting the paired cost on the
  best-estimate liability, its standard error, each leg's mean and standard error, and the
  paths driving the cost with their returns and floor-binding months. Real-world paths are
  labelled as expectations, not market prices.
- Speed up multi-path projections without changing any number. Each work item now adds
  its policies into a buffer laid out like its scenario scratch, scenario-independent
  output columns are added once per policy for every path, and the default scenario tile
  is sized so that scratch and buffer stay in a core's cache. The earlier driver is still
  generated on request (`driver="reference"`) and the tests compare every bit against it.
  Kernels are compiled again once, because their source changed.
- Valuation and Sensitivities record stage timings in `run_record.json`
  (`stage_validation`, `stage_compile`, `stage_lowering`, `stage_projection`,
  `stage_measurement`, `stage_writing`, and `count_*` work counts); kernel compilation is
  its own stage in every run type.
- Add `scripts/measure_release.py`, which measures multi-path valuations end to end by
  stage, and [the supported envelope](docs/performance.md): the largest stochastic
  valuations measured on the reference laptop, their memory, disk and time, and how to
  reproduce them.

- Add `HullWhiteRatesESG`, a seeded one-factor Hull-White interest-rate
  generator fitted exactly to the product's reference curve. It drives `roi`,
  `vroi`, `reference_forward` and `ifrs_current` with one factor, keeps each
  spread and timing rule, and leaves the two locked-in IFRS 17 bases fixed. It
  samples monthly steps exactly, so the risk-neutral mean discount factor
  carries no discretisation bias. A separately labelled `real_world` mode adds
  a market price of risk. Each path depends only on the seed and its number, so
  subsets reproduce exactly.
- Label exported scenario files with their measure (`avk.measure` metadata). A
  file labelled `risk_neutral` or `real_world` is rejected under a different
  `Measure`.
- Correct the weighted scenario statistics. They now reject empty input,
  negative or non-finite weights, totals other than one (within 1e-12) and
  levels outside their range, which were previously dropped, renormalised or
  accepted. A quantile reaches a level within 1e-12, so weights 0.7 and 0.1
  reach 0.8. Quantiles and tail expectations no longer depend on path order.
- Add run-file versions. A file without `Version` is version 1 and reads as
  before; `Version: 2` uses consistent spellings for five top-level keys
  (`Fiscal_Start_Month`, `Products_To_Run`, `Output_Path`,
  `Output_Seriatim_Cashflows`, `Root_Folder`). Both versions give the same
  settings and outputs. `avk config migrate` (and `avk.api.migrate_run_file`)
  writes a separate, verified file in either version, keeps JSON or YAML,
  rewrites relative paths for another folder, supports `--dry-run`, and
  refuses an existing destination without `--force`. `avk.api.run_file_settings`
  compares two run files. See [run files](docs/run-files.md), which also
  documents how every relative path resolves.
- Reject ambiguous run files before running: one setting given under two
  spellings, a key repeated in one mapping, or keys of the other version.
- Retire `Stream_Parquet_Path`, which no run read: version 1 files ignore it
  with a `FutureWarning`; version 2 files reject it.
- Add the immediate annuity product `IMMEDIATE_ANNUITY`: level monthly income for life,
  in advance or in arrears, with an optional guaranteed period paid to a beneficiary
  after death and payments ending at a terminal age. Valuation and cases report contract
  states, payments, per-payment expenses and reserves on reserving and best-estimate
  bases. Add the policy table `policies_immediate_annuity`, the `annuitant_mortality`
  table, validation before projection (including a projection horizon that reaches every
  last payment), an invented demo basis and book (`avk demo generate --product
  IMMEDIATE_ANNUITY`) and new 10,000-policy saved valuation and cases tables. See
  `docs/products/immediate-annuity.md`.
- Add the product capability matrix: `avk capabilities` and `avk.api.capabilities()` list
  each product's run modes and bases. A product that declares its capabilities is
  rejected during `check`, before any input is read, for a run mode it does not support.
  Products without a declaration keep their own checks.
- Add the `PayoutProduct` family and the shared payout components
  (`products/common/payout.py`) for products that pay income for life or a guaranteed
  period, and definition-layer helpers for adding a product (`avk.products.authoring`).
  `CaseShocks` is now composed of `RateShocks` and `ExpenseInflation`, which a product
  without premiums or lapses can reuse; no existing result changes.
- Add local jobs: `avk job submit|status|cancel|resume|result|manifest|verify|replay`
  and matching `avk.api` functions. Each submission gets a job ID and each attempt an ID
  and its own staging folder. Attempts are claimed atomically, abandoned attempts are
  found by process ID and heartbeat, and one terminal outcome holds even when
  cancellation races completion. Only a verified result inventory is published, with a
  typed, labelled Parquet file beside every CSV (CSV bytes are unchanged). The shareable
  manifest names inputs logically with digests, and errors carry no local paths or
  credentials. An optional custodian snapshot supports replay from another folder. See
  `docs/jobs.md` and the replay tutorial.
- Bound the memory of multi-path valuations. Paths are projected in tiles and
  written tile by tile; block totals are added in a fixed order of 1,024-policy
  blocks with only a bounded window held, so files are unchanged by tiles,
  threads and batch sizes. The new `Output_Request` run-file block adds
  `Aggregate_Only` (no per-policy files, slices or temporary files) and
  optional memory and disk budgets checked before projecting. Supplied
  scenario files are read in path ranges. Fix: a multi-path per-policy-month
  file is now path-major at every `Batch_Size`; batches smaller than the book
  used to interleave the paths batch by batch.
- Add DEFERRED_ANNUITY, a deferred annuity. Premiums build a policy account in the shared
  account ledger, with a guaranteed crediting rate, a management charge and a policy fee.
  In deferral a death pays the larger of the account and premiums paid and a surrender pays
  the account less a surrender charge. At the end of the vesting month the account buys a
  level monthly income, with an optional guaranteed period, at a guaranteed annuity factor
  by age at vesting and guarantee. The contract is then projected by the shared payout
  components, extended rather than copied. Policies may be in deferral, in payment or
  paying only their guarantee at the valuation date. Valuation and Cases run on the
  reserving and best-estimate bases; StressCapital and IFRS17 are rejected by `avk check`
  and preflight. Add the policy table `policies_deferred_annuity`, its surrender rate,
  surrender charge, commission and annuity factor tables, the invented demo
  (`avk demo generate --product DEFERRED_ANNUITY`), saved 10,000-policy valuation and
  cases tables, and an independent calculator test.
- Write the NONPAR_SAVINGS demo tables only into the savings demo folders; other products'
  demo folders are unchanged.
- Add NONPAR_SAVINGS, a non-participating endowment with declared level
  premiums, guaranteed maturity and death benefits, a surrender value scale on
  premiums paid, expenses and a documented order of same-month events (death,
  then surrender, then maturity; no surrender in the maturity month). The opening
  premiums paid come from the policy table and open a reusable per-policy account
  ledger whose policy and in-force roll-forwards reconcile every month. Valuation,
  Cases and Sensitivities run on the reserving and best-estimate bases;
  StressCapital and IFRS17 are rejected before projection. Add the invented demo
  basis and book (`avk demo generate --product NONPAR_SAVINGS`), saved
  10,000-policy valuation and cases tables, and an independent calculator test.
- Add the illustrative `TechnicalProvisions` run type. It reports gross best
  estimate, reinsurance recoverables and a cost-of-capital risk margin by
  declared group, on the IFRS 17 measurement cashflows of TERM, CREDIT_LIFE
  and the riders. Every future capital amount is projected from the stress
  set. A diversification table compares margins combined per group with
  capital pooled across groups. See `docs/technical-provisions.md`. This is
  not a regulatory basis.

- IFRS 17, the roll-forward and stress capital share measurement components:
  curves, grouping, ordered movement steps, assumption snapshots and
  per-policy risk capital. Without monthly detail or diagnostics, IFRS 17
  compiles only the columns it writes. Recognition snapshots with a ratio risk
  adjustment project only the policies issued that month. A roll-forward
  reuses a prior-assumptions case identical to its closing case. Every saved
  table is unchanged. Run records add stage timings (`stage_*`) and work counts
  (`count_*`), and list each measurement's declared scope under `measurements`.

- Add `avk replicate`: an Excel workbook that recalculates a product's valuation
  projection for a testbed of up to 50 policies, one selected policy at a time,
  on one scenario path. Every projection cell is a formula translated from the
  product's compiled formulas (`avk.model.emit.excel`), so the workbook follows
  any change to AVK. A Checks sheet compares every column and month with AVK's
  own values; `--verify excel` recalculates in Microsoft Excel and
  `--verify offline` without it. Writing workbooks needs the `excel` extra.

- Add optional PARTICIPATING best-estimate bonus declarations and dynamic
  lapses. The actions feed scenario guarantee costs and TVOG, IFRS 17 and
  stress capital. Both switches default to 0 in the standard demo. An
  eight-path example compares the original and dynamic projections. Dynamic
  multi-path valuations export year-end declarations and bonus stocks,
  anniversary experience and annual lapse multipliers in
  `PARTICIPATING_actions.csv`.

- Add PARTICIPATING IFRS 17 variable fee measurement and nine-stress capital
  with mortality, discontinuance, expense, equity and interest modules.
  StressCapital can export per-policy non-financial and non-hedgeable capital
  to drive the risk adjustment and CRNHR in a subsequent run. Add the
  10,000-policy measurement and capital reference tables and six opening
  IFRS 17 fields to the participating valuation seriatim table.

- Price the invented PARTICIPATING sum assured from modal premiums, expenses,
  mortality and bonus benefits. Align opening asset shares with the cost of
  cover and calibrate the bonus basis. On the seeded central run, 93.77% of
  premium-paying maturity payout weight meets P10. Refresh the two
  PARTICIPATING saved valuation tables.

- Add the PARTICIPATING scenario library, maturity supportability, scenario
  costs and both undiscounted and discounted TVOG. Add bonus-rate calibration
  and the payout-ratio sensitivity grid.

- Value PARTICIPATING cashflows, floored gross premium reserves, the fund and
  estate, capital, tax and shareholder profit. Report traditional VIF and MCEV
  before TVOG, with monthly valuation layers and opening policy values.

- Project PARTICIPATING bonus, decrements, reduced paid-up stock, guarantee costs,
  surrender values and asset shares on reserving, best-estimate and market-consistent
  bases. The engine grids are available in projection diagnostics.

- Add the PARTICIPATING input contract: policy table `policies_par`, variant, bonus-rate,
  regulation, fund-mix, bonus-scale, GSV-scale and declared-rate tables (new format
  `avk_calendar_key_v1`), fund and spot curves, the scenario variables `par_fund_return`
  and `expense_inflation_add`, validation of every eligibility and status rule before
  projection, model points, the `ParticipatingProduct` family ports and an
  invented demo basis and book.
- Speed up StressCapital without changing a number. Unless diagnostics are requested,
  each run compiles a kernel restricted to the capital sources and the columns they
  read, and projects several 1,024-policy blocks per call so every thread works. The
  10,000-policy demo capital run is about five times faster for UNIT_LINKED and four
  times faster for TERM. Its run record lists the restricted kernel's identity.
  Kernels now compile one parallel driver instead of two, which shortens a cold
  compile by about 13%.
- Generate correlated lognormal economic scenarios in valuation runs. Export them
  to supplied-scenario Parquet or build deterministic paths with `avk scenarios`.
- Summarize multi-path valuation aggregates with weighted means, percentiles and
  conditional tail expectations. Supplied scenario Parquet accepts optional path weights.
- Add a risk-neutral TVOG helper to `avk.api` and optional basis-specific dynamic
  surrender for UNIT_LINKED. Use `avk.api.ul_tvog` to compare step-0 MC PVFP, BEL
  and VIF with a matched certainty-equivalent valuation.
- Add the UNIT_LINKED input contract: policy table `policies_ul`, fund holdings
  companion table `policy_funds_ul`, fund universe, variant, charge-scale and
  regulatory-cap tables with formats `avk_ul_keyed_v1` and `avk_ul_year_key_v1`,
  validation before projection, model points in five fund slots, a skeleton
  Valuation product reporting opening funds, and an invented demo book.
- Add UNIT_LINKED compliance tools: `avk ul compliance` tests every variant against the
  reduction-in-yield caps at 4% and 8% gross, `avk ul additions` reports the residual
  additions that restore a breached cap per policy and policy year, and
  `avk ul illustration` writes a benefit illustration by policy year. The Python entry
  points are `avk.api.ul_compliance`, `ul_residual_additions` and `ul_illustration`.
  Valuation credits the as-sold 4% RIY schedule from the sixth anniversary, with
  matching outgo from the general fund. Benefit illustrations reject policies
  with top-ups enabled, a fund strategy or a highest-NAV guarantee.
- Value UNIT_LINKED business on reserving, best-estimate and market-consistent
  bases: units in five fund slots with active, discontinued (DPF) and reduced
  paid-up states, charges, additions and guarantees. The general fund carries
  commission, expenses and interest. The general fund reserve has its zero and
  mortality-charge floors and a revival provision. The best-estimate profit
  signature has unit and non-unit segments. Solvency capital and MCEV (PVFP,
  frictional cost, CRNHR, VIF, BEL) complete the valuation. Add the final
  UNIT_LINKED output schema and saved 10,000-policy valuation results.
  The demo capital factors are IRDAI's linked-life values: 0.8% of reserves and 0.2%
  of the sum at risk without an investment guarantee, and 1.8% and 0.2% with one.
  A policy with an enabled highest-NAV holding uses the guarantee factors. The
  UNIT_LINKED cost of capital nets the interest on capital of the profit transfer and
  then tax. The reserving-adequacy check compares with the best-estimate liability.
  The general fund pays loyalty, booster and guaranteed additions at the start of the
  month, as the units receive them before that month's growth. A policy whose term ends
  in the valuation month earns its funds' return less the fund management charge until
  it settles at the end of projection month 1.
- Add UNIT_LINKED StressCapital settings and a teaching preset for life and market
  risks, measured on the market-consistent general fund liability.
- Add UNIT_LINKED IFRS 17 measurement and roll-forward under the variable fee
  approach, with issue-state recognition, risk adjustment on non-financial
  risks and release of CSM on fund-value coverage units.
- Add UNIT_LINKED top-ups, lifecycle and systematic transfer fund strategies,
  and a highest-NAV maturity guarantee.
- Add UNIT_LINKED premium funding after eligible deaths, maturity settlement in
  instalments, and pension vesting with a cash and annuity purchase split. Run
  `avk demo generate --product UNIT_LINKED --features` to exercise the three variants.
  Existing variant packs need the eight explicit feature fields with their off settings.
- `python -m avk.testing.demo --products` captures saved results for chosen products.
  Use `--modes` to limit the capture to selected run modes.
- Let a product factory name companion policy tables that the run reads once,
  validates and gives to the model-point adapter; existing products declare none.
- Allow a 1e-10 percentage-point floor in parity checks for percentage-change rate columns.
- Document Windows long paths and check that repository file paths stay within 140 characters.
- Parity checks compare identifier and text columns as written, so CSV policy numbers
  `001` and `1` differ. Two typed numeric columns still compare by value, so an integer
  code `1` matches `1.0`. Coverage-unit columns under any prefix, such as
  `IFRS17_pv_coverage_units`, are counts and never use the monetary floor.
- A rejected run-file value, such as a password in a connection, no longer appears in
  the raised error, the command-line message, `error.log` or `run_record.json`. Errors
  name the field and the reason. A failed record keeps the run file's fingerprint and
  no settings.
- CSV policy books keep policy numbers exactly as written, as Parquet books do. `0001`
  and `1` are two policies, and `000123` is reported as `000123` in every output.
  Companion and roll-forward tables are joined on the same text.
- Supplied scenario files must hold a finite number greater than -1 for every rate,
  scenario and month. A rate of -1 previously passed preflight and gave an infinite
  BEL; Booleans were read as 1. Check and run now both reject such a file and name
  the file, variable, scenario and month.
- TERM and rider books reject a premium payment term or policy term that is not a whole
  number of years. A 2.75-year premium payment term was silently charged as 2 years,
  and a 2.7-year policy term never matured.
- `avk ul illustration` rejects UNIT_LINKED policies with premium funding, maturity
  settlement or the pension variant, as it already rejected top-ups, strategies and
  highest-NAV guarantees. It illustrated them as plain policies, for example showing a
  surrender value for a pension policy after lock-in. Compliance and residual additions
  are unaffected: their RIY basis excludes risk charges and ends at maturity.
- CREDIT_LIFE opens each loan at its balance after every elapsed repayment, whatever the
  projection horizon. A loan 25 months into repayment opened at 89,000 instead of
  75,000 in a one-year projection. Saved results do not move: no demo loan is older
  than its run's horizon.
- IFRS 17 measurement and roll-forward aggregate tables, including the opening and
  prior-assumption snapshots, report the per-policy reserve and BEL columns
  (`cashflows_gross_reserve_pp_reserving`, `cashflows_net_reserve_pp_reserving`,
  `MCEV_bel_pp_BE`, `MCEV_ifrs_bel_pp_BE`) as book ratios, as ordinary valuation does.
  They were sums of the policies' own ratios, so duplicating a book doubled them.
  This moves those four columns in the saved measurement and roll-forward tables of
  TERM, CREDIT_LIFE and the three riders.

## 0.1.0

- Value five life insurance product families: term life, accidental death
  rider, critical illness rider, disability rider, and credit life.
- Run base valuations, what-if cases, stress capital, and IFRS 17 General
  Measurement Model (GMM) measurement and roll-forward.
- Validate books with `avk check`, project them with `avk run`, and generate
  invented examples with `avk demo generate`. The Python API is under `avk.api`.
- Read CSV and Parquet policy books and extend the available assumption-table
  formats with Python entry points. Run records, status and logs accompany
  the projection output.
- Use Python 3.13 or 3.14 on [Windows](docs/WINDOWS.md) or [Linux](docs/LINUX.md).
  Review the [known output conventions](docs/output-conventions.md) for timing,
  cashflow signs, reserves and ratios before using the results.
