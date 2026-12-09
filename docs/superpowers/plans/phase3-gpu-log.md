# GPU viability work log

## Plan and defaults

1. Start with a seeded stochastic TERM Valuation. Use the CPU run and its
   existing report writers as the baseline. Try the universal-life guarantee
   job through the same valuation hook if its formulas compile.
2. Keep the experimental driver behind the benchmark script. Emit scalar
   formulas from the shared `Stage`, separate the independent and dependent
   passes, and tile scratch storage on the device. Add policies in input order
   inside each logical block and let the existing executor add those blocks in
   ascending order. Use float64 with fast math and contraction disabled.
3. Verify aggregate output, scenario statistics and unrounded per-policy
   values against the CPU. Measure cold and warm full jobs with the shared
   timing lock free. Keep the 2× warm end-to-end gate.

The first launch with `from numba import cuda` failed to load `nvvm.dll`.
Importing `cuda` from the pinned `numba_cuda_mlir` package selected the intended
compiler and a float64 device launch and round-trip succeeded.

The pinned MLIR compiler fused a plain multiply-add even with `fastmath=False`
in an arithmetic probe. The prototype emits `dmul_rn` for multiplication and
uses device `fma` only for formula calls that explicitly request it. The
probe returned the separately rounded zero and the expected fused result
of −2⁻⁵⁴ for the explicit call.

## Checks

- `uv run --locked ruff check .` and `uv run --locked ruff format --check .`
  passed.
- `uv run --locked mypy` passed in 247 source files.
- `uv run --locked lint-imports` kept all 15 contracts.
- `uv run --locked python scripts/generate_reference.py --check` reported
  current pages. The prototype adds no public CLI or run-file option.
- The final targeted run passed 72 tests across GPU projection, path tiling,
  generated paths, scenario statistics, parity and guarantee cost. CUDA emitted
  eight low-occupancy warnings for the small test tiles. The pytest command
  used `-p no:cacheprovider --basetemp=.tmp/pt`. Both GPU tests skipped with
  `CUDA_VISIBLE_DEVICES=-1`.
- The device probe succeeded on Windows with the pinned GPU extra. With
  `CUDA_VISIBLE_DEVICES=-1`, it stopped with `CUDA_ERROR_NO_DEVICE`. With
  `NUMBA_DISABLE_CUDA=1`, it stopped with a disabled CUDA error. Simulating
  failure to load `nvcuda.dll` produced a driver initialization error.
  The one-byte benchmark probe exited with `CUDA tile requires 1,441,712
  device bytes, 1 available`. Pytest exercised this error as well.
- `git diff --exit-code HEAD -- tests/saved` confirmed the saved tables are
  byte-identical.
- Importing the existing API and experimental emitter did not import CUDA.

## Timing and open items

- Discarded a cold TERM CPU attempt after the shared timing lock appeared
  while it was running. The harness waited for the lock to clear before retry.
- The accepted cold and warm measurements for each backend of the 100-path
  and 1,000-path TERM jobs ran with the lock free. Warm speedups were 5.83×
  and 6.56× with zero parity mismatches. The 2× gate stands.
- The accepted cold and warm measurements for both backends of the
  1,000-policy, 100-path universal-life guarantee job also ran with the lock
  free. Both floor legs and the paired report passed parity. The warm
  speedup was 2.06× with 256-policy, four-path device tiles.
- Qualification covers one GPU and driver, with one accepted warm sample per
  workload and backend. Device allocation can require more memory than the
  tracked live buffers because the driver manages its own allocations.
- The accepted local records are in `.tmp/gpu-term-results.jsonl` and
  `.tmp/gpu-ul-results.jsonl`. All entries have a passing parity result and
  `lock_free` set for every timed job.

## Maintainer decisions

- Whether to retain the benchmark and prototype with the decision record.
  The prototype is reachable through the benchmark only.
- Which GPUs, drivers and platforms to qualify if a backend is pursued.
  The initial qualification concerns one laptop GPU and its Windows driver.
- Whether to investigate another precision mode. This prototype uses FP64.

## Re-measurement after the release driver

The first series ran against the CPU driver before the cache-sized scenario tiles. After
that driver was merged the orchestrator reran both benchmarks on the merged branch with
the shared lock held for the whole run. Warm input to report: TERM 100 paths 10.84 s CPU
against 5.31 s GPU (2.04x), 1,000 paths 119.05 s against 49.64 s (2.40x); the
UNIVERSAL_LIFE guarantee job 4.88 s against 5.09 s (0.96x). Parity unchanged. `docs/gpu.md`
now reports these numbers: a narrow go on TERM, no gain on the guarantee job.

