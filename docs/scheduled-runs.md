# Scheduled runs

A schedule turns a local run file into monthly closes. Each delivery replaces one logical
input table. January uses 31 January as its valuation date. February uses its last day.
The other run settings come from the template. Results belong to a [local job](jobs.md).

## Set up two months

Save this as `close.yaml` beside a TERM run file called `valuation.json`. That file must
declare `policies_term` in its input table list or replacements. Keep the template and
its table list available. Put the deliveries in a separate folder.

```yaml
schema: avk.schedule/1
Name: term-close
Run_File: valuation.json
Periods:
  First: "2026-01"
  Last: "2026-02"
Time_Zone: UTC
Require_Read_Only: false
Feeds:
  census:
    Table: policies_term
    File: "inbox/{period}.csv"
    Due: 1
    Cutoff: P2D
```

Use JSON or YAML. Schedule names use lower-case letters, digits and hyphens.
Use a unique name per schedule in a store. Feed names use letters, digits, underscores
and hyphens. File and optional Control patterns can be absolute or relative to the
schedule. Include `{period}` in each. Use a separate feed for each table.

Omit Last to continue through the current month. Use `--period YYYY-MM` to select one
month. Deadlines start at local midnight immediately after month-end. January is due
at 00:00 on 2 February and reaches cutoff at 00:00 on 3 February. Use whole days or
ISO durations such as `PT12H`. Cutoff can equal Due. UTC is the default time zone.
Use an IANA name for another zone. An ISO `--at` with no offset uses local schedule time.
It changes the observation time. Use it with care because observations are recorded.

An optional `Control: "inbox/{period}.json"` might contain
`{"rows": 2, "totals": {"Amount": 0.3}}`. Supply at least one of rows, bytes, sha256
or totals. All controls use the valuation reader and reject repeated CSV or Parquet
column names after trimming whitespace, with totals calculated from parsed values.
Without a control, size and modification time must agree before and
after hashing. A paused transfer can look stable. Use a control for that risk.

## Read the report

Both status and advance record first sight. The first sight at or after Due sets
`arrived_late` permanently for that feed and month. This measures observation time.
A late delivery can still qualify.

| Feed | Action |
|---|---|
| waiting | The file is absent before Due. Wait. |
| late | Due has passed. Ask the supplier for the file. |
| missing | Cutoff has arrived. Investigate the missing file. |
| partial | Check the transfer and the control. Repeat after both are complete. |
| duplicate | The same feed has identical bytes in another frozen month. Check the period. |
| ready | The delivery checks passed. Advance the close. |
| restated | The bytes differ from the frozen version. Review the correction. |

| Period | Action |
|---|---|
| waiting or late | Follow up on outstanding feeds. |
| blocked | Resolve missing, partial or duplicate feeds. |
| ready | Advance to check the inputs and freeze them. |
| invalid | Review the message. Check the template and data privately. Restore damaged copies from trusted backups. |
| frozen | A private copy exists. Advance to continue. |
| running | A job is working. Check again later. |
| interrupted | Advance to resume the same job. |
| failed | Review the failed or cancelled job. Use retry for a new job on the same inputs. |
| published | Read the job results. The highest published version remains current. |
| restated | Review the new file and record a reason before advancing. |

## Work a correction

Deliver distinct files `inbox/2026-01.csv` and `inbox/2026-02.csv`. Run these commands
after February closes. Repeat advance to recover after an interruption.

```sh
avk schedule status close.yaml --store jobs --json
avk schedule advance close.yaml --store jobs
```

Each successful month has its own v001. Replace January's file with a corrected census.
Check the status before accepting it. Use a short public reason. Leave out names, paths,
account details and policy data.

```sh
avk schedule status close.yaml --store jobs --period 2026-01
avk schedule restate close.yaml --store jobs --period 2026-01 --reason "Corrected census"
avk schedule advance close.yaml --store jobs --period 2026-01
```

The decision identifies the old and accepted digests. Keep that delivery in place
until the next advance. If the file changes again first, restate it again with a reason:
the last decision applies and the earlier ones stay on record. Putting the frozen file
back withdraws the correction. January now has v002 if the new job succeeded. January v001
and February v001 remain available. To retry a failed February job, use
`avk schedule retry close.yaml --store jobs --period 2026-02`.

## Watch what moves between months

`avk schedule drift` compares each published month with the one before it. You name the figures and
say how far each may move. AVK assumes no limit.

```json title="limits.json"
{
  "schema": "avk.drift-limits/1",
  "Figures": [
    {
      "Name": "Best-estimate liability",
      "Result": "TERM_Base_aggregate_output",
      "Column": "MCEV_bel_BE",
      "Relative": 0.05,
      "Total_Relative": 0.10
    }
  ]
}
```

```sh
avk schedule drift close.yaml --store jobs --limits limits.json
```

`Relative` and `Absolute` limit the change from one published month to the next. `Total_Relative` and
`Total_Absolute` limit the change from the first month shown to the last, because small moves in one
direction add up. Relative changes are over the size of the earlier value: 0.05 is 5%. `Step` picks the
projection step of the table; it is 0, the valuation date, unless you say otherwise. Choose the
months with `--from` and `--to`. Without them the report runs from the first recorded month to the last
recorded one, so give `--to` if you need to know that the newest month is there. `--json` prints the whole
report.

| Result | Meaning |
|---|---|
| within | Inside every limit you stated for the figure. A change equal to a limit is within it. |
| above | Outside at least one of them. |
| unknown | There is no value to compare, or the earlier one is zero and a relative change is limited. |

The report also names, for each month, the input tables, the formulas and the engine version that are
not the same as in the month before, and the reason of a restatement. It reads only published results
and checks each file against its digest. A month that is not published, or fails the check, is named
and left out; the next month is compared with the last one before the gap. The exit code is 0 only when
every month is there and every figure is within its limits. With one published month there is nothing to
compare yet, and the exit code is 0.

An engine with the same version but different source is reported too. The digest covers all of AVK's
Python source, so it can differ although no formula changed. Months run before the manifest recorded
the digest are compared by version only. Settings in the run file are not compared.

The report shows that a figure moved and what else changed. It does not say how much each change
contributed: use the [movement between valuations](movement.md) for that.

## Operate the schedule

Use a local store outside all feed folders. Keep feeds outside the store too.
Restrict the account to read access on deliveries. The probe opens the existing
file for writing without truncation and closes it immediately. The private index
records true for success, false for denied access or null for an inconclusive probe.
Set Require_Read_Only to true to refuse a successful write probe.

In Windows Task Scheduler, set the working directory to the schedule folder.
Use this action with the installed executable.

```text
avk.exe schedule advance close.yaml --store jobs
```

Example hourly cron entry with the executable on PATH and the schedule in the home folder.

```text
0 * * * * cd "$HOME" && avk schedule advance close.yaml --store jobs
```

Commands may overlap. While one runs a job, another reports it as running and leaves it
alone. A changed file never stops the job on a version that is already frozen.
Seeing the original delivery or a different complete correction withdraws the pending
correction, so it needs a fresh restatement if it returns.

Exit 1 flags a late, blocked, invalid, failed or restated period. Inspect each period
in the report. A problem in one month can leave another published. No daemon runs.
There are no notifications, remote sources or approval workflow.

```text
jobs/schedules/term-close/2026-01/
  arrivals/census.json
  v001/run.json
  v001/inputs/
  v001/index.json
  records/v001/deliveries.json
  records/v001/binding-001.json
  records/v001/publication.json
  records/v002/change-001.json
jobs/jobs/<job_id>/result/
```

Keep the store private. The read-only version folder contains raw policy data.
Restrict filesystem access and keep backups. Each retry adds a numbered binding.
Publication records identify the job, manifest, CSV and Parquet digests, snapshot
digest, superseded publication and reason. Publication verifies the frozen input digests and
result files, and the highest published version stays current even if an older job finishes
later. Separate delivery digests keep duplicate checks working across damaged months.
A failed job has no schedule publication.
An unreadable publication marks the month invalid and blocks another run until the record is restored.

