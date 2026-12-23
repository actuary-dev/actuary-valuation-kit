# Operator guide

This page is for an actuary who values a book with AVK without reading its Python: run a
book as a job, follow it, compare a base with a shock, trace one displayed amount to its
formula and policies, and share a redacted record of the run. It also covers assumption-set
approvals, which decide whether a run counts as governed.

Everything here works three ways: the **Operations** screen of [Valuation Studio](studio.md),
the `avk` commands and `avk.api`.

## Start the Operations screen

```sh
uv sync --extra ui
uv run avk-studio
```

The studio opens in a browser tab (`python -m avk.ui` starts it too); choose **Operations**
in the sidebar. It reads three settings from the environment when it starts:

| Variable | Meaning | Default |
|---|---|---|
| `AVK_JOB_STORE` | the job store ([local jobs](jobs.md)) | `./avk-jobs` |
| `AVK_APPROVALS` | the approval register (below) | `./avk-approvals` |
| `AVK_OPERATOR_VISIBILITY` | `policy`: drill to policy rows; `aggregate`: totals only | `policy` |

The screen may name another job store or register; the visibility comes only from the
environment. Its tabs follow the work: **Validate and run** (check a run file, see its
assumption set and approval, launch a governed, research or plain job), **Jobs** (state, run
stage, tables written; cancel or resume), **Compare**, **Trace** (with the run-record
download) and **Approvals** (history, approve, revoke). The screen uses only `avk.api`.

## A walkthrough with the commands

The invented demo book stands in for a real one.

```sh
avk demo generate book --product TERM --count 8 --seed 209
avk approvals approve book/valuation.json --name term-basis --by "A. Approver" \
    --product TERM --basis be --from 2025-01-01
avk job submit book/cases.json --store jobs --governed --basis be --detach
avk job status <job_id> --store jobs --wait
avk compare <job_id> --store jobs
avk trace <job_id> --store jobs --product TERM --measure CASHFLOWS_BE_RESERVES_BE
avk report <job_id> --store jobs --case "mortality increase" --output record.json
```

`avk compare` and `avk trace` print one line per measure; `--csv` and `--json` write the
full rows. Per-policy rows need `Output_seriatim_cf_flag: 1` in the run file.

## The output dictionary

`avk outputs dictionary [CODE]` (or `avk.api.output_dictionary()`) describes every output
column: its table, kind, units, sign, basis, projection step, how it may be combined, a
ratio's numerator and denominator, and the formula that owns it. The
[generated page](reference/output-dictionary.md) lists every product.

| Kind | Combine over policies | Combine over steps |
|---|---|---|
| flow | sum | sum |
| opening stock, closing stock | sum at one step | never |
| present value (at the end of month t) | sum at one step | never |
| contract amount (sum assured, contractual premium, account per contract) | sum at one step for a control total | never |
| book ratio | sum numerator and denominator, then divide | never |
| per-policy value | weight by lives | never |
| policy attribute (time index, code, indicator, factor, rate) | never | never |

The `Summable` column is `true` for the kinds whose policy values may be summed at one step.
Studio's policy comparison, `avk compare` and `avk trace` all read it. They give book
totals only for summable measures.

Schema keys, seriatim steps and book ratios are declared by the products. The measure
register (`src/avk/runs/operator/measures.py`) declares every other seriatim column and
every column whose formula gives no clear reading. Each entry records the formula reading
behind it and a review status: `proposed` until the model's actuarial owner approves it.
For those rows `Evidence` starts with `register (proposed)` or `register (reviewed)`. The
kind of every remaining column is read from its formula, and `Evidence` names the rule used
(`structure`, `name` or `description`). A test fails when a new output column would fall
back to a default reading or a seriatim column is left undeclared.

## Comparing a base with a shock

`avk compare <job>` compares the job's `Base` with its only case; `--case` names another,
and a second job ID compares the bases of two jobs. The comparison is at one projection
step, by default step 1, the valuation-date row (step 0 is the internal valuation instant
and is flagged).

For each product and measure the comparison shows base, shock, change and relative change,
with the measure's kind and owning formula. By default the relative change divides by the
size of the base, so a liability of -200 moving to -150 is +25%.

AVK uses two conventions, and each comparison names its own in the `Change_Metric` column,
the command's header and the run record:

| Change metric | Formula | Zero base | -200 to -150 | Used by |
|---|---|---|---|---|
| `change_over_absolute_base` | (value - base) / \|base\| | undefined | +25% | `avk compare`, Studio's Operations screen |
| `change_over_signed_base` | (value - base) / base | 0 from zero to zero, otherwise undefined | -25% | the `*_change_pct` columns of `cases_impact.csv` in case, capital and IFRS 17 runs (times 100) |

The first has the sign of the change. The second says how the amount moved relative to
itself, so a negative base reverses the sign. The two agree for a positive base. To set a
comparison beside a case impact table, use
`avk compare <job> --change-metric change_over_signed_base`. The change itself (value less
base) is the same under both.

When the relative change cannot be given, the status says why:

| Status | Meaning |
|---|---|
| `ok` | both values present and the base is not zero |
| `zero baseline` | the base is zero: the change is shown, the relative change is not |
| `both zero` | nothing to compare |
| `sign change` | base and shock have opposite signs |
| `missing in base`, `missing in shock` | the measure (or product) exists on one side only |
| `undefined value` | a ratio with no lives left (NaN) |
| `different currency` | the two sides give this amount in different currencies: both are shown, no change is |
| `ratio: not additive` | a book ratio: see below |
| `policy attribute: not additive` | a time index, code or indicator: the aggregate file holds a count or sum of codes, which is not a book amount |

A book ratio is never compared as a sum. Where its numerator is itself an output (for
example `MCEV_BEL_BE` for `MCEV_BEL_PP_BE`), the comparison shows both numerators, the
implied denominators and the split of the change into a numerator effect and a denominator
effect. A worked example, calculated by hand: a reserve of 800 on 4 lives (200 a life)
becomes 900 on 3 lives (300 a life). The numerator effect is (900 - 800) / 3 = 33.33, the
denominator effect is 800 x (1/3 - 1/4) = 66.67, and together they make the change of 100.
Where the numerator is not an output, the status says so and only the ratios are compared.

Before reading, both jobs must have **succeeded**: a queued, running, interrupted, failed or
cancelled job is refused with its state. A published result that changed after publication
is refused. An input changed since a job read it makes the comparison **stale**: the numbers
are what the job computed, but no longer what its inputs give; rerun to compare current
inputs. Two jobs with different formulas (kernel identities), engine versions, engine source or
valuation dates are compared with a warning.

## Tracing an amount

`avk trace <job> --product P --measure M [--step 1] [--case C] [--policy N]` shows:

- the dictionary entry: kind, units, sign, aggregation;
- the formula: its owner, expression, description and the columns it uses;
- every assumption table the formula looks up, directly or through other columns, with
  the SHA-256 the job recorded (tables applied while preparing policies, such as expense
  rates, and parameters are in the job's full input list, `avk job manifest`);
- with policy visibility and a per-policy-month file, the largest policy/month
  contributions with the exported columns the formula uses, and their sum, which
  reproduces an additive amount.

Policy rows hold the policy number, policy month and computed values only, never input
fields such as ages or sums assured. `--visibility aggregate` (or
`AVK_OPERATOR_VISIBILITY=aggregate` in the studio) shows counts and totals without policy rows.

### An amount of a run folder

`trace_run` does the same for the output folder of any completed run, without a job:

```python
found = api.trace_run(
    "output/valuation", product="TERM", measure="CASHFLOWS_NET_CASHFLOWS_RESERVING"
)
found.terms_gap  # the amount less the columns it adds up from
found.evidence.unresolved  # the amount less the sum of all policies
found.evidence.other  # the policies that are not listed
```

- `components` are the columns the formula reads, each with the step it is read at. A present
  value reads the next step, so it is not a sum of this step's columns.
- `terms` are given only when the amount is a plain sum of written columns of the same step.
  A formula with a condition that depends on the policy, such as the end of a guarantee, is
  not one: the columns include policies that the amount leaves out.
- `evidence` comes from the policy-month file, or from the per-policy file at the one step it
  holds. A policy with a blank amount counts in `missing` and is in no total.
- `other` and `unresolved` are different things. The first is known and only not listed. The
  second is a difference nothing explains.
- An amount per policy, a ratio or a policy attribute has no total over policies.
- `visibility="aggregate"` shows counts and totals but no policy.
- `notes` say when the file holds another number of policies than the run valued, and when the
  run used another build of the engine than the one whose formula is shown. The record holds no
  digest of the output files, so an edit that keeps the totals and the count is not noticed.

## Assumption sets and approvals

An **assumption set** is every table a run file declares (`Tables` and `Inputs.Replace`)
apart from policy data: each product's policy and companion tables and the roll-forward
opening balances. Its digest is the SHA-256 of the members' logical names, formats and
content digests. `avk approvals digest <run file>` shows it. A byte changed in any member
gives a new digest: a new **version** that needs its own decision. Inputs from SQL or a
generator have no digest before the run, so a set holds files only.

An **approval** covers one digest for a scope: products, bases and an interval of valuation
dates, with the approver, the decision time and a note. Approving a run file registers its
set as the next version of a name (`term-basis v1`, `v2`, ...). A **revocation** ends an
approval from its effective time (now by default, or `--effective` later). An approval made
with `--supersedes <decision>` ends the earlier one when it is recorded. Nothing is changed
or deleted: every decision is a new file, so the decision in force at any past time can be
read again (`avk approvals status ... --at <time>`).

| Command | What it does |
|---|---|
| `avk approvals approve <run file or digest> --by ... --product ... --basis ... --from ...` | record an approval |
| `avk approvals revoke <decision> --by ... --reason ...` | record a revocation |
| `avk approvals status <run file or digest> [--product --basis --date --at]` | approval for a scope, now or then |
| `avk approvals history` | every decision |
| `avk approvals job <job>` | a job's decision then and its set's approval now |

A **governed** run (`avk job submit ... --governed --basis be`) is refused before any job
exists unless an approval in force covers the run's products, the basis and the valuation
date. A **research** run (`--research`) runs any set; its manifest says `research` and the
Operations screen, the run record and `avk approvals job` show it as not for reporting.
After a governed or research job succeeds, the inputs it read are checked against the set's members.

A replay of a custodian snapshot (`avk job replay <snapshot> --register <register>`) is
never refused: it reproduces the original amounts and shows the decision in force when the
original ran beside the set's approval now. For example: `term-basis v1` is approved and a
job runs on it; one mortality rate is then edited, which makes `term-basis v2`; then the
approval of v1 is revoked. A governed run on v2 is refused until v2 has an approval of its
own, a governed run on v1's files is refused as revoked, and a replay of the first job
reproduces its results with "then approval d000001; now revoked".

The register is a folder:

```text
<register>/sets/<digest>.json        a version: name, number, members by logical name
<register>/names/<name>/v0001.json   the digest holding each version number
<register>/decisions/d000001.json    one approval or revocation, written once
```

It records the approver's name as given; it does not authenticate anyone. Keep the register
where only approvers can write.

## The run record

`avk report <job> --output record.json` (or the Trace tab's download, or `avk.api.run_record`)
writes a shareable record of a finished job: job and attempt states, engine and library
versions, the run summary, kernel identities, input digests by logical name, the governance
label then and the approval now, verification of results and inputs, result digests and row
counts, timings, and optionally a comparison and a trace without policy rows. It holds no
local path, credential or policy row: it is built only from the shareable manifest and
aggregate results, scrubbed again, and refused if an absolute path remains.

## Python

```python
from datetime import date
from avk import api

api.approve_assumption_set(
    "book/valuation.json",
    name="term-basis",
    by="A. Approver",
    products=["TERM"],
    bases=["be"],
    effective_from=date(2025, 1, 1),
)
job = api.submit_governed_job("book/cases.json", basis="be", store="jobs")
comparison = api.compare_jobs(job.status.job_id, store="jobs")
print(comparison.row("TERM", "CASHFLOWS_BE_RESERVES_BE"))
trace = api.trace_amount(
    job.status.job_id, store="jobs", product="TERM", measure="CASHFLOWS_BE_DEATH_BENEFITS_BE"
)
record = api.run_record(job.status.job_id, store="jobs", comparison=comparison)
```

Also: `assumption_set`, `approval_status`, `approval_history`, `revoke_approval`,
`job_governance`, `replay_governed_job`, `job_progress` and `resume_job(..., detach=True)`.
