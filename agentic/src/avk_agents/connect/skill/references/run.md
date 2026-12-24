# Run a valuation

## The run file

`avk demo generate` writes working examples; start from one instead of an empty file.

| Key | Meaning |
|---|---|
| `Valuation_Date` | The date of the figures |
| `Products_to_run` | Product codes; `avk capabilities` lists them |
| `Run_Type` | `Valuation`, or capital and IFRS 17 types where the product supports them |
| `Projection_Term` | Years to project; it must cover the longest policy |
| `Inputs` | Where each table is: a `Path` and a `Format` |
| `Output_path` | The folder for results. Give every variant its own |
| `Cases` | Shocks valued beside the base, see below |

Relative paths start at the run file's folder.

## Change an assumption

Copy the table, change the copy, and point `Inputs` of a copied run file at it. Check, run, and
compare with the first result. Show the user the changed rows.

## Add a shock

No table changes are needed. In a copied run file:

```json
"Cases": [{"Name": "deaths up 15", "Shocks": {"mortality": {"Multiplicative": 1.15}}}]
```

`"Multiplicative": 1.15` is 15% more; `"Additive": 0.01` adds one percentage point. A shock adds first,
then multiplies. `avk capabilities` shows which shocks a product takes.

## Results

`avk run` prints the paths. For `TERM`:

- `TERM_Base_aggregate_output.csv`: totals per month. Read the row with `Projection_Step` 1.
- `TERM_Base_seriatim_output.csv`: one row per policy.
- `cases_impact.csv`: every case against the base, with changes.
- `run_record.json`: what was valued, with fingerprints of the inputs.

Start with these columns: `CASHFLOWS_BE_RESERVES_BE` (held reserve, net of reinsurance),
`MCEV_BEL_BE` (present value of best-estimate cashflows: its sign can differ from a liability) and
`MCEV_PVFP_BE` (present value of future profits). `avk outputs dictionary` describes them.
Columns ending in `_PP_...` are ratios of book totals, so do not add or average them.
