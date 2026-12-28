# Input diagnostics

A finding records one result from the input gate. It can explain which rule fired,
which policies were affected, and what to change. One finding can cover many rows.

- **Error** stops the run.
- **Warning** records a condition the run can proceed with.
- **Information** records a choice or other detail, such as the scenario generator used.

Rows are numbered from 1 in the data, with the header excluded. A later rule is
reported only once earlier rules pass. Fix the reported errors and check again to
see findings from later stages.

A check covers the whole policy book. In a file shared by several products, rows are those
of the file. Changing the order of the rows changes the row numbers and samples, not the
verdict. Where a column must hold one value, the rows that differ from data row 1 are counted.
Text dates such as 05/03/2024 are read day first. When no such date in the book has a day
above 12, the check gives the warning `value.ambiguous_date`.

Use `avk check RUN.json` to read the product summaries and notes at the terminal.
Use `avk check RUN.json --json` to get a JSON diagnosis on stdout. Both modes exit
with 0 for a pass and 1 for a validation failure.

In Python, import `diagnose`, `Diagnosis`, `Finding`, `Occurrence` and
`finding_rules` from `avk.api`. Use `diagnose(config).to_dict()` for the same schema
as the command line. A diagnosis lists errors first, then warnings, then information.
Its `counts` count findings by severity. Use each finding's `count` for the number of
rows it covers. The `summaries` describe the products on success. On failure the
`error` field gives the exception type.

## Finding fields

| Field | Type | Meaning | Masked by default |
|---|---|---|---|
| `code` | string | Stable rule identifier for grouping, filtering and translation | No |
| `severity` | string | `error`, `warning` or `info` | No |
| `message` | string | Human-readable explanation | Sampled policy numbers in templates are withheld. A path matching `file` is shortened to its name |
| `product` | string or null | Factory product code | No |
| `case` | string or null | Name of the case in which the finding was recorded | No |
| `table` | string or null | Logical input table | No |
| `file` | string or null | Resolved path when a file is known | File name only |
| `column` | string or null | Field that the rule checked | No |
| `row` | integer or null | First affected data row in the sample | No |
| `policy_id` | string or null | Policy number in the first sample entry | Null |
| `observed` | string or null | Cell text in the first sample entry, with an empty string for a blank cell | Null |
| `accepted` | string or null | Description of the accepted domain | No |
| `action` | string or null | Suggested correction | No |
| `count` | integer or null | Number of affected rows | No |
| `total` | integer or null | Number of rows examined by the rule | No |
| `sample` | array of occurrences | Up to five affected places, each with `row`, `policy_id` and `observed` | Policy number and observed value are null |
| `masked` | boolean | Whether default masking is in effect | No |

A finding with a null `case` holds for the base run. A named case lists only what it adds,
so a warning of the base run is not repeated for every case.

Masking covers sampled policy numbers, observed values and paths. A rule that declares no
template writes its whole message itself, and some of those messages quote a rejected code
or label. Read such a message before sending it outside the team.

Optional details are null when a rule supplies no value. In Python, `stage`
(an integer) and `template` (a string or `None`) are rule metadata. They are
omitted from JSON. The Python finding and its occurrences can hold raw data.

Use `--json --show-values` or `to_dict(reveal=True)` to include sampled policy
numbers, observed values and full paths. Values rejected by run-file schema validation
stay withheld, including in revealed output.

## Example

Output from `avk check valuation.json --json` on a four-policy TERM demo book with
one premium set to zero.

```json
{
  "schema_version": 1,
  "ok": true,
  "error": null,
  "counts": {
    "error": 0,
    "warning": 1,
    "info": 1
  },
  "summaries": [
    "TERM: 4 policies; 16 tables; bases reserving, be; 372 months; 1 scenario"
  ],
  "findings": [
    {
      "code": "unclassified",
      "severity": "warning",
      "message": "[TERM] policy data: column 'Premium Amount' has row(s) with zero premium",
      "product": "TERM",
      "case": null,
      "table": null,
      "file": null,
      "column": null,
      "row": null,
      "policy_id": null,
      "observed": null,
      "accepted": null,
      "action": null,
      "count": null,
      "total": null,
      "sample": [],
      "masked": true
    },
    {
      "code": "note",
      "severity": "info",
      "message": "No scenarios in the run file (Inputs.Scenarios): one path follows the interest curve",
      "product": null,
      "case": null,
      "table": null,
      "file": null,
      "column": null,
      "row": null,
      "policy_id": null,
      "observed": null,
      "accepted": null,
      "action": null,
      "count": null,
      "total": null,
      "sample": [],
      "masked": true
    }
  ]
}
```

## Rule codes

| Code | Meaning |
|---|---|
| `policy.empty` | The policy table has no rows |
| `policy.missing_column` | A required column is absent |
| `policy.repeated_column` | Two columns have the same name once spaces are trimmed |
| `policy.missing_id` | A row has no policy number |
| `policy.duplicate_id` | A policy number appears on more than one row |
| `policy.matured` | The policy ended before the valuation date |
| `policy.product_mismatch` | The row's product label is not the product being valued |
| `product.not_requested` | The row's product is not in Products_to_run |
| `value.missing` | A required value is blank |
| `value.not_numeric` | The value cannot be read as a finite number |
| `value.ambiguous_grouping` | Commas in the number are not thousands groups |
| `value.not_whole` | A whole number is required |
| `value.too_many_decimals` | The amount has more decimal places than accepted |
| `value.out_of_range` | The number lies outside its accepted range |
| `value.not_accepted` | The code or label is not in the accepted list |
| `value.unparseable_date` | The date cannot be read |
| `value.ambiguous_date` | The day and month of the dates could be read either way round |
| `value.defaulted` | A blank was read as the documented default |
| `value.rounded` | The engine uses a rounded form of the value |
| `value.zero` | A zero amount was accepted; confirm that it is intended |
| `fields.payment_term` | The premium payment term disagrees with the policy term |
| `fields.single_premium` | Frequency and payment term disagree on a single premium |
| `fields.paid_up` | Paid-up amounts disagree with the policy status |
| `fields.age` | The entry age disagrees with the birth and start dates |
| `fields.dates` | The row's dates are out of order |
| `fields.state` | The policy status disagrees with its dates or amounts |
| `fields.premiums_paid` | Premiums paid disagree with the premium schedule |
| `fields.eligibility` | The policy lies outside its variant's or regime's limits |
| `fields.ignored` | A supplied value is not used for this policy |
| `book.mixed_value` | The book holds several values where a run needs one |
| `companion.missing_row` | A policy has no row in a companion table |
| `companion.orphan` | A companion row names a policy that is not in the book |
| `companion.duplicate` | A companion table repeats a key |
| `companion.mismatch` | A companion row disagrees with its policy |
| `companion.invalid` | A companion table value is missing or not accepted |
| `basis.unknown_key` | The policy's key has no row in an assumption table |
| `basis.age_outside_table` | The policy's age lies outside an assumption table |
| `basis.below_band` | The amount lies below the first band of an assumption table |
| `basis.invalid_table` | An assumption or product table breaks one of its own rules |
| `basis.expense_years` | Policies reach a policy year that the IFRS 17 renewal expense table does not have |
| `basis.invalid_parameter` | A product parameter is missing or not accepted |
| `basis.unread_parameter` | A product parameter that the product does not use is set |
| `decrement.above_one` | A final decrement probability exceeds 1 |
| `decrement.below_zero` | A final decrement probability is below 0 |
| `horizon.truncated` | The projection stops before some policies end (research only) |
| `horizon.short` | The projection must reach the end of every policy and does not |
| `capability.unsupported` | The product does not support what the run file asks for |
| `provisions.settings` | A technical-provisions setting is missing or not accepted |
| `provisions.group` | A policy has no technical-provisions group |
| `config.invalid` | The run file is missing, unreadable or invalid |
| `input.invalid` | An input table is missing, unreadable or invalid |
| `formula.invalid` | A formula cannot be used |
| `kernel.failed` | The compiled formulas could not be built or run |
| `output.failed` | An output could not be written |
| `error` | Another failure |
| `note` | Information recorded with the run |
| `unclassified` | A rule that declares no code (for example in an extension) |

To add a code, register its rule and meaning in
[the rule register](../src/avk/inputs/rules.py) and add a row here. Keep existing
codes stable. Give a new rule the appropriate stage, and use `row_finding` for
row checks so the gate can report counts and bounded samples. Put raw policy
numbers and observed values in occurrences. Use the supported template tokens
for counts, row numbers and sampled identifiers so masking and row offsets work.
