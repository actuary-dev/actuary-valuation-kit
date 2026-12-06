# Known faults: fixes, moved results and progress log

Branch `fix/known-faults`, cut from `origin/main` at 3c94882. Eight faults are fixed in
order, one commit each. Each fix has a check that fails before it and passes after it.
A fix that moves saved results has a second commit holding only the regenerated tables.

## Progress

| # | Fault | State | Commit |
|---|---|---|---|
| 1 | Comparator reads CSV identifiers as numbers; prefixed coverage units use the money floor | done | 15b5fc2 |
| 2 | Rejected run-file values leak into the exception and audit files | done | 65b46be |
| 3 | CSV policy numbers lose leading zeros | done | 23d6218 |
| 4 | Supplied scenario values are not type- or range-checked | done | (this commit) |
| 5 | Fractional premium payment terms are truncated | pending | |
| 6 | Unit-linked benefit illustration ignores three variants | pending | |
| 7 | Credit-life outstanding loan stops replaying at the horizon | pending | |
| 8 | IFRS 17 aggregate per-policy columns are sums | pending | |

## 1. Comparator

- `avk.testing.parity` reads identifier and text columns of a CSV as text and compares
  every exact column by its written spelling. A typed Parquet reference still matches,
  because its integers are compared in their CSV spelling.
- A "value" column named after a non-monetary column with any prefix, for example
  `IFRS17_coverage_units`, `IFRS17_pv_coverage_units`, `nb_coverage_units`,
  `leaver_coverage_units` and `survivor_coverage_units`, no longer gets the 1e-5 money
  floor. No tolerance was relaxed.
- Saved results: none moved. In every saved table the five newly strict columns are
  large enough that the 1e-5 floor never exceeded the ordinary allowance on any row, so
  the stricter rule cannot reject a result the old rule accepted. All twelve 10,000-policy
  measurement and roll-forward regressions pass.

## 2. Rejected run-file values

- Every settings model now hides its input in validation errors (`hide_input_in_errors`
  on the shared base model). The error still names the field, for example
  `Inputs.Connections.warehouse.Password`, and the reason.
- The failure audit no longer copies the raw run file into `run_record.json`. It
  records an empty settings map and the run file's SHA-256 fingerprint.
- The audit writer renders any validation error without its input, so a plug-in model
  that does not hide its input still cannot leak through `error.log` or `run_record.json`.
- The earlier test that expected the rejected `Batch_Size` value in the record now
  expects an empty settings map.
- Saved results: none moved.

## 3. Policy numbers in CSV books

- The input layer names the policy identifier columns (`Policy Number`, and `Policy ID`
  for credit life). Every CSV table read for a run keeps those columns as written text,
  so type inference can no longer turn `000123` into 123 or merge `0001` and `1`. This
  covers policy, companion and roll-forward books without touching the product registry
  or the run check, which the participating build also edits.
- Preparation casts the identifier to text for every source, so a Parquet book with
  integer numbers and a CSV book give the same prepared identifiers and outputs.
- Checks cover TERM, ACCIDENTAL_DEATH_RIDER, CREDIT_LIFE and UNIT_LINKED (policy and
  fund-holding tables), a TERM roll-forward (opening and closing books joined on the
  numbers) and byte-identical CSV and Parquet outputs.
- Saved results: none moved. The demo books use text numbers such as `DEMO17`; the
  CSV-versus-Parquet byte comparisons for all products and modes pass.

## 4. Supplied scenario values

- Each scenario variable declares an exclusive lower bound, default -1: every built-in
  variable (`roi`, `vroi`, `reference_forward`, the IFRS 17 rates and the unit-linked
  asset returns) is a monthly rate or return that formulas apply as `1 + value`.
- The supplied-file reader rejects a non-numeric column (Boolean, text) and any missing,
  non-finite or out-of-range value. The message names the file, variable, scenario and
  month of the first failing row. Preflight and run call the same reader, so they agree.
- Checks: -1, -1.5, a single bad month, a missing value, Booleans and text are rejected
  by both preflight and run; 0, -0.01 and -0.999 are valued with a finite BEL.
- Saved results: none moved (no saved run reads a supplied file).
