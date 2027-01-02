# Capability manifest

Can this build project a product on the requested basis, on this device, and write the
requested output? Use the manifest to choose a run before loading a policy book. Then use
`avk check` on the actual run file to validate its inputs and settings.

```sh
avk capability-manifest
avk capability-manifest TERM UNIT_LINKED
```

```python
from avk.api import capability_manifest
from avk.runs.capabilities import support

manifest = capability_manifest(["TERM"])
answer = support("TERM", "Valuation", basis="be", output="seriatim")
```

Both interfaces default to all installed products. The existing `avk capabilities` and
`avk.api.capabilities()` still show factory declarations only.

## Reading the answer

This shortened TERM result shows why a GPU run will fail before policy preparation.

```json
{
  "schema_version": 1,
  "products": [{
    "code": "TERM",
    "label": "Term",
    "measurement_model": "GMM",
    "bases": ["reserving", "be"],
    "time_step": "month",
    "policy_table": "policies_term",
    "devices": {
      "gpu": {
        "supported": false,
        "reasons": ["GPU execution is not available in this release"]
      }
    }
  }]
}
```

- `build` identifies the engine version, source digest, Python, platform and numerical
  packages. Keep `build_id` with the answer. `devices` describes execution availability
  and `run_types` lists the names accepted in a run file.
- Each product lists its code, label, measurement model, projection bases, time step,
  supported shocks, policy table and possible companion tables. Some companions depend
  on settings. The product also lists its device support.
- Each entry in `modes` gives `supported`, applicable `bases`, refusal `reasons`,
  `conditions` and `outputs`. Output names include detail levels and column labels.
  The list describes possible outputs. Features, settings and detail flags determine
  which appear. Names created from user-supplied risks and cases depend on the run file.
- A **condition** is something to check for this run. Cases need one deterministic path.
  Every book is subject to the [projection horizon check](projection-horizon.md).
  A product extension without declarations retains its own checks.
- A **restriction** limits interpretation even after a successful check. TERM projects
  every policy as in force and premium-paying. A mortality shock leaves prescribed flat
  direct credit life rates unchanged. See [shock scope](shock-scope.md). Nine products
  enforce entry-age table minima even for in-force policies. No currency conversion is
  performed. [Technical provisions](technical-provisions.md) are illustrative.

Use `support` with `cases=True` or `roll_forward=True` to select a mode. Query one
detail level (`aggregate`, `seriatim`, `policy_month`, `scenario_summary` or
`policy_capital`) or column with `output=`. For a loaded run file, `config_support`
returns one answer per product in file order. `require_support` raises a configuration
error with one `capability.unsupported` finding per refused product.

## Verified combinations

The table covers the generated eight-policy books with seed 209. Checks used the
generated files and additional configurations derived from those books, including
technical provisions from capital settings and a participating roll-forward with
a continuing policy. Cases covers Valuation with Cases and Sensitivities with Cases.
SolvencyII was checked on generated books of 24 policies with seed 7, for both rule versions.
USReserves is for US_TERM, US_WHOLE_LIFE and US_UNIVERSAL_LIFE. USAnnuityReserves is for
US_FIXED_ANNUITY and US_INCOME_ANNUITY. [USGAAP](us-gaap.md) uses the best estimate for
all five United States products. The table leaves out these run types.

- For the [time value of participating guarantees](solvency-ii.md#the-time-value-of-guarantees),
  set `Guarantees.Participating_Shares` to the share class in your market paths.
- The [minimum death benefit under section 7702](united-states.md#minimum-death-benefit-under-section-7702)
  applies to US_UNIVERSAL_LIFE in valuation, cases and statutory reserves only.
- A [connected tool's results table](connect.md#4-make-a-product) shows nonzero totals at the
  reporting step. Open the original tables for individual policies and other months.

| Product | Valuation | Cases | StressCapital | IFRS17 | IFRS17 roll-forward | TechnicalProvisions | SolvencyII |
|---|---|---|---|---|---|---|---|
| ACCIDENTAL_DEATH_RIDER | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| CREDIT_LIFE | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| CRITICAL_ILLNESS_RIDER | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| DEFERRED_ANNUITY | Yes | Yes | No | No | No | No | Yes |
| DISABILITY_RIDER | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| IMMEDIATE_ANNUITY | Yes | Yes | No | No | No | No | Yes |
| NONPAR_SAVINGS | Yes | Yes | No | No | No | No | Yes |
| PARTICIPATING | Yes | Yes | Yes | Yes | Yes | No | Yes |
| TERM | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| UNIT_LINKED | Yes | No | Yes | Yes | Yes | No | Yes |
| UNIVERSAL_LIFE | Yes | Yes | No | No | No | No | Yes |
| US_TERM | Yes | Yes | No | No | No | No | No |
| US_WHOLE_LIFE | Yes | Yes | No | No | No | No | No |
| US_UNIVERSAL_LIFE | Yes | Yes | No | No | No | No | No |
| US_FIXED_ANNUITY | Yes | Yes | No | No | No | No | No |
| US_INCOME_ANNUITY | Yes | Yes | No | No | No | No | No |

The two rows of the United States annuities were checked on generated books of 1,000 contracts and
against the second calculation in `tests/us`, for Valuation and Valuation with Cases.

UNIT_LINKED lacks a required aggregate measure for the Cases impact report.
For PARTICIPATING policy capital export, run StressCapital for that product alone
with nonfinancial and nonhedgeable scopes.
