# Parquet policy books

To convert an extract with different column names or units, see the
[policy import guide](importing-policies.md).

Use the same policy columns as CSV and declare the storage format explicitly:

    {"Inputs": {"Replace": {"policies_term": {
      "Source": "parquet", "Path": "/books/term.parquet"
    }}}}

The same location contract works for every built-in product, case policy overrides and
opening/closing books. Arrow decodes policy files in bounded batches; single-product
preparation uses Batch_Size. Source fingerprints use streaming SHA-256.

Every batch is validated before projection, also after a batch has failed, so one check
reports the faults of the whole book. The findings, their counts and their row numbers do
not depend on Batch_Size, on the row groups of the file or on whether the same values are
stored as CSV or Parquet. Duplicate policy numbers are found across batches through a
temporary index on disk. An unclassified finding of an extension product can still depend
on the batches.
Policy numbers are compared and reported as text in both formats. A CSV book keeps
them as written; store them as strings in Parquet to keep leading zeros.

Single-product preparation spills to temporary, memory-mapped Arrow files. Its valuation lowers one
1024-policy logical block at a time through the existing compiled kernel, preserving
the original summation order. Per-policy slices spill to disk, and CSV writers stream
them in source order. Temporary files are released after the run; allow disk space for
the prepared book and policy slices. On Linux, set `TMPDIR` to an existing writable directory outside synced folders.
Diagnostic exports are for small books and intentionally retain diagnostic grids.

The perf group measures single-product Term valuation, not mixed-product dispatch.
It creates seeded 100k and 1M Term books outside the repository, then
measures fresh run-only child processes. The 1M peak limit is 2 GiB; growth from 100k
to 1M is limited to 256 MiB. Run only on idle mains power:
uv run pytest -m perf -s
PowerShell (idle mains power only):

```powershell
uv run pytest -m perf -s
```

On Windows, set TEMP and TMP to an unsynced folder before starting Python;
see [Windows](../WINDOWS.md). Use a native path such as C:/books/term.parquet
in JSON, or escape backslashes as C:\\books\\term.parquet.
The CSV speed guard retains its existing baseline.
