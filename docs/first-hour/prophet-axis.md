# Your first hour, if you come from Prophet or AXIS

You know the work already: policy data in, assumption tables, a projection, results by policy and by
month. This page says what those things are called here, what works the same, and what AVK does not do.
The names on the left are common words among users of such systems. Your company may use others.

## What is called what

| You look for | In AVK | Where to see it |
|---|---|---|
| Model points, in-force or seriatim file | **Policy file**: CSV, Excel or Parquet, one row per policy | [Import policies](../inputs/importing-policies.md) |
| Assumption or parameter tables, globals | **Assumption tables**, one file each, and one table of product parameters | **Assumptions** in the Studio, [input reference](../reference/inputs.md) |
| Library, code, formula table | **Formula components** in Python. A product is a composition of them | [Concepts](../concepts.md) |
| Product | **Product**, with a code such as `TERM` | [Capabilities](../reference/capabilities.md) |
| Run setting, batch | **Run file**: date, products, tables, run type | **Run setup** in the Studio, [run-file keys](../reference/run-file.md) |
| Sensitivity or stress run | **Case** in the same run | [Analysis settings](../reference/analysis-settings.md) |
| Workspace, dataset | **Book**: a folder with policies, tables and run files | **Books** in the Studio |
| Accumulated or aggregate results | **Aggregate output**: one row per month | [Output columns](../reference/output-columns.md) |
| Results by policy | **Seriatim output**: one row per policy, or per month on request | [Policy contributions](../contributions.md) |
| Stochastic scenarios | **Scenario paths** from a file or a generator | [Economic scenarios](../scenarios.md) |
| Audit log | **Run record**, with a fingerprint of every input | [Audit trail](../audit-trail.md) |

## What is the same

- The projection is monthly, policy by policy, with a reserving and a best estimate basis.
- Formulas depend on each other, and AVK works out the order.
- A new product starts from an existing one and changes only what differs. You can also
  [describe a reserving basis](../describe-a-product.md) and compare it with the reserve held.
- A run can be repeated from its record, and two runs can be compared figure by figure.

## What is different

- **You can read every formula**, change it, and see it as [live Excel formulas](../excel-replica.md).
- **Policies are valued one by one.** There is no tool to group them into model points.
- **Models are text files**, so versions and reviews can use Git.
- **It runs on one computer.** [Performance](../performance.md) lists the largest runs measured.

## What AVK does not do

- It does not read Prophet or AXIS models, workspaces or result files.
- It has no asset portfolio, reinvestment or asset-liability model.
- It calculates [US GAAP](../us-gaap.md), [US statutory reserves](../united-states.md) and [Solvency II](../solvency-ii.md),
  but fills in no reporting templates. VM-21 is missing.
- Annuities, savings and universal life have no IFRS 17 run. Their capital comes from the Solvency II run only.
- It has no server for a team with roles, no compute grid and no vendor support contract.
- Nobody has approved it for statutory reporting. The [validation report](../validation-report.md) says
  what was checked, and which faults are open.

## One hour with it

1. **Minutes 0 to 10.** [Start AVK](../getting-started.md). It values an invented term book and a case with
   15% more deaths.
2. **Minutes 10 to 25.** Follow steps 1 and 2 of [the Excel page](excel.md): read the results, change
   the mortality table, run again, compare.
3. **Minutes 25 to 40.** Open **Audit workbook** and follow one policy month by month. This is the
   quickest way to see AVK's timing: when deaths, lapses and premiums fall within a month.
4. **Minutes 40 to 60.** Read [one policy worked by hand](../tutorials/term.md): one premium, one sum
   assured, a death rate of 0.012 and the first expected claim. Work out the same policy in your
   present system and compare.

Differences usually come from timing, from how annual rates become monthly ones, or from the
[sign of a result](../output-conventions.md).

## Next

- [AVK beside other tools](../comparison.md).
- [Compare models](../developer/comparing-models.md) and [check a product](../developer/checking-a-product.md)
  against independent figures.
