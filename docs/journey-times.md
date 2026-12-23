# How long each step takes

If you want to know whether AVK saves you time, record a valuation and hold it against your present
process. You start the record. No other command knows about it, and nothing is sent anywhere.

The record is one small file on your computer. It holds the step, the time and the exit code. It never
holds the command, a path, a user name or policy data.

## Record a valuation

```sh
python -m avk.journey start record.jsonl --name "Q4 valuation" --scope "Term book, one valuation"
```

Put `time` in front of a command. Its output and its exit code stay the same:

```sh
python -m avk.journey time record.jsonl import -- avk demo generate book --product TERM --count 5
python -m avk.journey time record.jsonl check -- avk check book/valuation.json
```

The steps are `import`, `check`, `run`, `review` and `pack`. The second attempt of a step, and every one
after it, counts as rework.

Add the time a person spent. It stays marked as entered:

```sh
python -m avk.journey note record.jsonl import --minutes 20 --kind hands-on
python -m avk.journey note record.jsonl review --minutes 25 --kind hands-on
python -m avk.journey note record.jsonl review --minutes 60 --kind waiting
```

## Describe your present process

Type your own figures. **The figures here are invented.** Leave out what you do not know: a figure that is
missing is shown as missing, never as zero.

```json title="present.json"
{
  "schema": "avk.journey-baseline/1",
  "name": "Spreadsheets, invented figures",
  "scope": "Term book, one valuation",
  "steps": {
    "import": {"hands_on_minutes": 45, "waiting_minutes": 5, "rework_minutes": 30},
    "review": {"hands_on_minutes": 90, "waiting_minutes": 240}
  },
  "packs_accepted": 1,
  "hourly_cost": 80,
  "currency": "EUR"
}
```

`hourly_cost` is optional. Without it the report shows no cost. With it, only hands-on time is costed.

## Compare

```sh
python -m avk.journey compare record.jsonl present.json --packs-accepted 1 --out report.md
```

Some lines of the report:

```text
| Step | Time | Present, entered | Record, measured | Record, entered | Difference |
| import | hands-on | 45.0 | - | 20.0 | -25.0 |
| review | hands-on | 90.0 | - | 25.0 | -65.0 |
| review | rework | missing | missing | - | not available |
| pack | hands-on | missing | - | missing | not available |
```

How to read it:

- **Measured** is the time around a command. It counts as waiting for the first attempt and as rework after
  that. If you worked during that time, the record does not know.
- **Entered** is what a person typed, on either side.
- **Totals** use only the figures that both sides have, and the report says how many those are.
- **Scopes that differ** give a warning. The two sides then do not describe the same work.

The report draws no conclusion. One valuation is one valuation: a first try with a new tool, a small book or
a quiet computer can all change the figures.
