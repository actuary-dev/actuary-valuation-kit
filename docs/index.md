# Documentation

## Use AVK

- New here? [Getting started](getting-started.md): install, first result, and what to do when a step fails.
- [Ten wishes](ten-wishes.md) shows what a connected AI built and what the checks missed.
- [Your first ten minutes, without programming](tutorials/ten-minutes.md): a value, a change, the reason
  and an Excel file.
- Your first hour, if you [work in Excel](first-hour/excel.md), [write Python](first-hour/python.md) or
  [come from Prophet or AXIS](first-hour/prophet-axis.md).
- [Valuation Studio](studio.md): set up, run, compare and audit runs in the browser.
- [How to run analyses](how-tos.md): valuations, cases, capital, IFRS 17 and the Python API.
- [Use AVK from the tools you already have](connect.md): ask a connected AI for a results table.
- [Ask the assistant](../agentic/docs/assistant.md): runs, comparisons and movements in plain words.
- [Describe a reserving basis or a product](describe-a-product.md): a worked example, with its limits.
- [Add a product or a reserving basis](extending.md): by hand, or from a description.
- [AVK beside other tools](comparison.md): open models and commercial systems.
- [Notebooks](../notebooks/README.md): a valuation, capital and an IFRS 17 roll-forward.

## Understand it

- [Concepts](concepts.md): components, bases, runs and measures.
- [Output conventions](output-conventions.md): signs, ratios and timing.
- [Validation report](validation-report.md): what was recomputed independently, and the faults found.
- [Audit trail](audit-trail.md): the files a run leaves, so that it can be checked and repeated.
- [Trace an amount](operator.md) from a reported figure to its formula and policies.
- [Policy contributions](contributions.md): which policies make up a headline figure or its change.
- [Movement between valuations](movement.md): time, policies, assumptions and economics.
- [Shock scope](shock-scope.md): how much of the book each case shock reaches.
- [Solvency II](solvency-ii.md): the rules before and from 2027, including the
  [time value of participating guarantees](solvency-ii.md#the-time-value-of-guarantees).

## Products

| Product | Page |
|---|---|
| Term | [Build your own Term](tutorials/term.md), [validation scope](term-validation-scope.md) |
| Unit-linked | [Unit-linked](products/unit-linked.md), [yield and illustrations](products/unit-linked-compliance.md), [stochastic runs](unit-linked-stochastic.md) |
| Participating endowment | [Participating](products/participating.md) |
| Savings endowment, deferred annuity | [Savings](products/savings.md) |
| Immediate annuity | [Immediate annuity](products/immediate-annuity.md) |
| Universal life | [Universal life](products/universal-life.md) |
| United States level term and whole life | [United States](united-states.md) |
| Financial reporting for United States life and annuity products | [US GAAP](us-gaap.md) |
| United States universal life with a no-lapse guarantee | [United States](united-states.md#universal-life-with-a-no-lapse-guarantee), [minimum death benefit under section 7702](united-states.md#minimum-death-benefit-under-section-7702) |
| United States fixed and income annuities | [Annuities](united-states.md#annuities) |
| Riders, credit life | [Input reference](reference/inputs.md) |

[Product capabilities](reference/capabilities.md) lists the run types each product supports, and the
[capability manifest](capability-manifest.md) adds conditions and known limits.

## Bring your data

- [Import policies](inputs/importing-policies.md), [public formats](inputs/public-formats.md),
  [Parquet policies](inputs/parquet-policies.md), [database snapshots](inputs/database-snapshots.md).
- [Input diagnostics](diagnostics.md): what a finding means and what to change.
- [Run files](run-files.md): versions, paths and migration.
- [Economic scenarios](scenarios.md): generated and supplied paths.
- [Experience study](experience-study.md): actual against expected lapses or deaths.

## Check the figures

- [Reference cases](reference-cases.md): what an independent calculation proves, and what is open.
- [Bring an old Excel model into AVK](old-excel-models.md) and check the differences.
- [Excel replica workbooks](excel-replica.md): the projection recalculated in live Excel formulas.
- [Review packs](review-packs.md): a finished run for a reviewer.
- [Convergence](convergence.md): how precise a multi-path result is.
- [Projection horizon](projection-horizon.md): when a projection stops before its policies end.
- [Technical provisions](technical-provisions.md): an illustrative risk margin on the cash flows.
- [Solvency II](solvency-ii.md): best estimate, risk margin and capital requirement, before and from 2027.
- [What the Solvency II run covers](solvency-ii-scope.md): products, rules, and simplifications with their effect.

## Run it regularly

- [Operator guide](operator.md): approve assumptions, compare base and shock, trace an amount.
- [Local jobs](jobs.md), [job queue](job-queue.md), [scheduled runs](scheduled-runs.md) and
  [sharded jobs](sharded-jobs.md).
- [Performance](performance.md): the largest runs measured, and how to measure your own.
- [Run times](run-times.md): how long each kind of run takes, before and now.
- [Journey times](journey-times.md): how long each step of your process takes.
- [GPU benchmark](gpu.md) (experimental).

## Extend it

- [Developer reference](developer/README.md) and [adding a product](developer/adding-a-product.md).
- Tutorials: [Term](tutorials/term.md), [premium refund](tutorials/return_of_premium.md),
  [table format](tutorials/table_format.md), [job replay](tutorials/job_replay.md),
  [nine products made as packages](tutorials/extending.md),
  [sharded job](tutorials/sharded_job.md).
- [Checking a product](developer/checking-a-product.md),
  [comparing models](developer/comparing-models.md),
  [table format plug-ins](developer/table-format-plugins.md), [saved demo](developer/saved-demo.md).
- [Agent layer](../agentic/README.md): the assistant that answers questions about runs.
- [Good first issues](good-first-issues.md) and [how to contribute](../CONTRIBUTING.md).

## Reference

[Run-file keys](reference/run-file.md), [input locations](reference/inputs.md), [location schema](reference/location.md),
[analysis settings](reference/analysis-settings.md), [table formats](reference/table-formats.md),
[output columns](reference/output-columns.md), [output dictionary](reference/output-dictionary.md),
[job files](reference/job-files.md), [demo basis](../src/avk/demo/README.md).

Installation from a copy of the project: [Windows](WINDOWS.md), [Linux](LINUX.md).
