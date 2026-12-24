# Run files: versions, paths and migration

A run file is the JSON or YAML file you pass to `avk run`, `avk check` and the
other commands. A file ending in `.json` is read as JSON; any other file is read
as YAML. This page covers the two run-file versions, how the paths in a run file
are found, and how to move a run file to version 2 without changing a result.
See [input diagnostics](diagnostics.md) for validation findings and rule codes.

## Two versions, one calculation

| Version | How a file declares it | Keys |
|---|---|---|
| 1 | No `Version` key (every file written for 0.1) | The 0.1 spellings |
| 2 | `Version: 2` | Canonical spellings, listed below |

Both versions are read by this release and become the same validated run
settings, so a version 1 file and its version 2 equivalent give byte-identical
outputs. A version 1 file reads exactly as before. `Version: 1` may also be
written explicitly. Any other `Version` value, including the text `"2"`, is
rejected.

Version 2 renames only the top-level keys whose 0.1 spelling was inconsistent
with the rest of the file. Values never change, and every nested key (under
`Inputs`, `Cases`, `Stress_Set`, `IFRS17`, `Scenario_Summary` and
`Dynamic_Lapse`) is spelled the same in both versions.

| Version 1 key | Version 2 key | Why |
|---|---|---|
| `fiscal_start_month` | `Fiscal_Start_Month` | It was the only lower-case setting |
| `Products_to_run` | `Products_To_Run` | Capitalised like the other keys |
| `Output_path` | `Output_Path` | Capitalised like `Path` in input locations |
| `Output_seriatim_cf_flag` | `Output_Seriatim_Cashflows` | Spells out the abbreviation; the value stays 0 or 1 |
| `root_folder` | `Root_Folder` | Capitalised like the other keys |
| `Stream_Parquet_Path` | (removed) | No run ever read it |
| `Valuation_Date`, `Projection_Term`, `Run_Type`, `Batch_Size`, `Inputs`, `Cases`, `Stress_Set`, `IFRS17`, `Scenario_Summary`, `Dynamic_Lapse`, `Device` | unchanged | Already consistent |

A version 1 file may also spell a key by its Python field name, for example
`valuation_date` or `Inputs: {replace: ...}`; a version 2 file accepts only
the spellings in the table. The [generated run-file schema](reference/run-file.md)
lists every key with its type and both spellings.

### What is rejected before anything runs

- The same setting given twice, under two spellings (`Output_path` and
  `output_path`) or as a repeated key in one mapping.
- A version 1 key in a version 2 file, or a version 2 key in a version 1 file;
  the message names the spelling to use.
- An unsupported `Version`, a lower-case `version` key, or a missing required
  key (named in the file's own spelling).
- `Stream_Parquet_Path` in a version 2 file. A version 1 file that still has it
  runs as before; the key is ignored with a `FutureWarning`, because no run has
  ever read it. Delete it, or let the migration remove it.

## Checking and freezing a run

Both versions accept two optional settings with the same spelling.

- `Currency` takes three upper-case letters, such as `INR`. Use it for products
  whose policy data has no currency. A policy `Currency` column supplies the
  product's currency. The run stops if a declaration disagrees with the data.
  The same rule applies to `Technical_Provisions.Currency`. The whole run has
  one currency only if every product has the same known currency.
  AVK converts no amounts. The check therefore stops a run that would add or
  subtract two known currencies: stress capital over several products, a stress
  that values policies of its own, an IFRS 17 risk adjustment over several
  products and an IFRS 17 roll-forward. Products and cases of a valuation stand
  side by side, so they can differ. Policy contributions of a case, the movement
  between two runs and an experience study by amount need one currency too.
- `Scope_Digest` takes the 64 lower-case hexadecimal characters of a checked
  scope. A run or job checks the inputs again. If the digest differs, it stops
  before projection. Check the change and approve the new scope before updating
  the pin.

Use Python to check a run without projecting or writing results.

```python
from avk import api

scope = api.resolve_scope("BOOK/valuation.json")
print(scope.digest, scope.summaries, scope.notes)
print(scope.as_dict())
```

After review, put the digest in `Scope_Digest` in the run file, or pass it to
`api.run("BOOK/valuation.json", expected_scope=scope.digest)`. If you supply both,
they must agree. To inspect a change, resolve the file again even if it still
has a pin. Use `api.scope_differences(scope.body, current.body)` with the new
scope as `current`. A saved scope from the [run record](audit-trail.md) works too.

The digest is the SHA-256 of the scope's canonical JSON. It covers the run type,
ordered products, valuation date, term, currencies, bases, prepared policy counts,
cases and stresses. Each economic path set has a measure, a count and a digest of
its IDs and weights. Each base table has a logical name, format, role and content
digest. Other files read by the check include overrides and correlations.
The scope includes their digests, the validated settings with defaults, output
choices and the engine build and source. It includes the module digest of any
external product factory.

IFRS 17 uses the stress settings and the correlation matrix read by the check that fixes the
scope digest. A later change to those files does not reach the run.

Changing `Batch_Size` changes the scope even though the results are independent of
batch size. Moving the book or output folder and migrating the run file preserve
the digest. The scope omits file locations, connection details, policy identifiers,
the pin, check messages and Python and library versions. Files the check never
reads do not contribute.

## How paths are resolved

| Setting | Relative to |
|---|---|
| `Inputs.Tables`, `Inputs.Replace` paths, `Inputs.Scenarios.Path` and generator file settings (`Assets`, `Correlations`) | The run file's folder |
| `Cases.CSV`, case `Overrides` paths, `IFRS17.Roll_Forward.Opening` paths | The run file's folder |
| `Stress_Set` and `IFRS17.Stress_Set` file names, and the paths inside a stress set (its `Cases.CSV`, `Correlation`) | The run file's folder, also when the stress set is a separate file |
| Paths inside a cases CSV (`Overrides.Tables.*` and similar columns) | The run file's folder |
| Files named in a table list (`FolderName`, `FileName`) | The table list's folder |
| `Output_Path` (`Output_path`) | `--root`, else `Root_Folder`, else the working directory |
| `Root_Folder` (`root_folder`) | The working directory |
| `avk run --output`, `--diagnostics` and `avk check --dump-inputs` | The working directory |

`--output` replaces the run file's output folder; `--root` only changes where a
relative output folder is placed. Inputs always resolve against the run file's
folder, so the same run file reads the same inputs from any working directory.
A `RunConfig` built in Python, with no file behind it, resolves its inputs
against `root`, else `Root_Folder`, else the working directory.

## Migrating a run file

`avk config migrate` writes a new file and never changes the source:

```sh
uv run avk config migrate BOOK/valuation.json --out BOOK/valuation-v2.json --dry-run
uv run avk config migrate BOOK/valuation.json --out BOOK/valuation-v2.json
uv run avk config migrate BOOK/capital.yaml --out reviewed/capital.yaml
uv run avk config migrate BOOK/valuation-v2.json --out BOOK/valuation-v1.json --to-version 1
```

The dry run prints the keys it would rename, any key it would remove and any
path it would rewrite, then writes nothing. Every migration:

- reads and validates the source as `avk run` would, and stops on any of the
  errors above;
- keeps the format: a JSON source needs a `.json` destination and a YAML source
  a YAML destination;
- refuses an existing destination unless you pass `--force`, and refuses the
  source itself even with `--force`;
- when the destination is in another folder, rewrites each path that is
  relative to the run file's folder so that it still names the same file.
  `Output_Path` and `Root_Folder` are left as written because they do not
  depend on the run file's folder;
- keeps the comments and layout of a YAML file when it only needs to rename
  top-level keys and rewrite path values; otherwise it writes the YAML afresh
  and says that comments were not carried over;
- reads the new text back and checks that it gives the same settings and names
  the same files before it writes anything.

A relative `--out` is relative to the working directory. A file in another
folder cannot always be made equivalent. Paths inside a separate stress-set
file or a cases CSV resolve against the run file's folder, and the settings of a
scenario generator this release does not know may be file names. In those cases
the migration names each such path and stops; migrate into the source folder, or
make those paths absolute first. `--to-version 1` writes the 0.1 spellings
again, so a migration can be reversed; the retired `Stream_Parquet_Path` is not
restored.

From Python:

```python
from avk.api import migrate_run_file, run_file_settings

result = migrate_run_file("book/valuation.json", "book/valuation-v2.json")
print("\n".join(result.lines()))
assert run_file_settings("book/valuation.json") == run_file_settings("book/valuation-v2.json")
```

`run_file_settings` returns the validated settings of a run file of either
version, keyed by the version 1 names, with every file it names made absolute.
Two run files with equal settings run identically from the same working
directory and root.

## Proposed retirement of version 1

The maintainer has not yet decided when version 1 stops being read. The
proposal is:

1. This release: both versions are read; version 1 without any warning
   (except for `Stream_Parquet_Path`). The demo generator still writes version 1.
2. Next minor release: version 2 becomes the documented form; the demo
   generator, examples and tutorials write version 2.
3. The release after that: a version 1 file still runs, with a `FutureWarning`
   that names `avk config migrate`.
4. Version 1.0: version 1 is no longer read by `avk run`; `avk config migrate`
   still converts version 1 files.
