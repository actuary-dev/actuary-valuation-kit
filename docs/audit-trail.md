# Run audit trail

Every run with a resolvable, writable output folder leaves four files:

- run_record.json: settings, installed engine version, SHA-256 fingerprints of file inputs,
  kernel identities, named cases and stresses, warnings, completion state and timings.
- main.log: start, finish and emitted engine messages.
- error.log: empty on success; the failure type and message on failure.
- run_status.json: the current status and stage, replaced atomically.

Before projection, `run_record.json` records the checked
[run scope](run-files.md#checking-and-freezing-a-run).

- `scope` contains the specification and its digest. `scope_digest` repeats the
  digest for quick comparison. A rejected pin leaves the actual checked scope here.
- `currency` is the currency shared by all products, or `null` if unknown or mixed.
- `build` records the build ID, engine version, source SHA-256, Python version,
  platform and numerical library versions. Only the first three enter the scope
  from this record.
- `outputs` lists every table of a completed run by its place in the output folder, with its
  size and SHA-256. A table of more than 1 GiB can have its size only. A
  [review pack](review-packs.md) and a trace use it to notice a table that was changed,
  removed or added later.
- `findings` lists the warnings and notes of the check, and the errors that refused a
  run, as typed fields (see `avk check --json`). Policy numbers and observed values are
  withheld; rows and counts stay. `notes` holds the messages of a completed run.

A stopped or failed projection keeps this evidence. Older records and runs that
failed before completing the check may lack a scope.

Hashes describe source bytes, including configuration files, table indexes, case tables,
stress presets and correlations when used. In-memory configurations are recorded as settings.
Run records use sorted JSON keys. Only timestamps and timings vary for identical inputs.
These metadata files are excluded from saved reporting-table comparisons.
Resolved root, output and diagnostics paths include API/CLI overrides.
The optional Python progress callback receives a dictionary with status and stage.
The audit covers invalid settings as well as input/projection errors. CLI --output is
honoured even when settings fail validation. An explicit output override also permits
a failed record for unreadable or malformed configurations; unreadable files have a
null fingerprint and an explicit error. Without a resolvable output path, or when the
output is unwritable, the original configuration error is reported.
When settings fail validation, the record keeps the file's fingerprint and an empty
settings map. Errors, logs and records name each rejected field and the reason, never
the rejected value, which may be a secret placed in the wrong field.
Output folders should be unique per run; files in an existing folder are replaced.

To audit a run's calculations rather than its record, write an
[Excel replica workbook](excel-replica.md) from the same run file: its provenance repeats
these fingerprints and the kernel identities.

To hand a finished run to a colleague, write a [review pack](review-packs.md): it quotes these
fingerprints, reconciles the totals and can be checked without AVK.
