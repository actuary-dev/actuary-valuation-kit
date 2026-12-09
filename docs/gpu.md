# Local GPU viability

**Narrow go for further evaluation on this GPU.** Measured against the current
CPU driver, the 10,000-policy TERM valuation ran **2.40× faster** warm with
1,000 paths (119.0 s on CPU, 49.6 s on GPU) and **2.04× faster** with 100
paths (10.8 s against 5.3 s). Both clear the 2× warm input-to-report gate, the
100-path job only just, and both pass AVK's numerical parity checks. The
UNIVERSAL_LIFE guarantee cost job gained nothing (4.88 s on CPU, 5.09 s on
GPU). Each figure is one warm sample. The experimental driver runs through
`scripts/measure_gpu.py`.

An earlier series measured 5.8× and 6.6× for TERM and 2.1× for the guarantee
job, against the CPU driver as it was before the cache-sized scenario tiles
(see [performance](performance.md)). That driver made the same CPU jobs 2.1 to
2.9 times faster, which is most of the GPU's former lead.

## Run the benchmark

```sh
uv run --locked --extra gpu python scripts/measure_gpu.py --probe
uv run --locked --extra gpu python scripts/measure_gpu.py --paths 100 1000
```

The script prints JSON results and retains the generated run files and reports
under `.tmp/gpu-benchmark/`. `--backend cpu` runs the CPU baseline on its own.
Use `--warm-runs 3` to report the median of three warm jobs. The default is
one warm job after the cold job. On a shared machine, `--lock <folder>` names
a folder that other heavy jobs hold while they run: the script waits for it to
clear, checks for it during and after each job, and discards a series if it
appears. The reported timings were taken this way.

## Method

The evaluation machine has an Intel Core i7-13620H (16 logical CPUs), Windows
11, and an NVIDIA GeForce RTX 5050 Laptop GPU (8 GB, compute capability 12.0,
driver 610.91, WDDM watchdog enabled, FP32:FP64 throughput ratio 64:1).
The locked environment used Python 3.14.8, NumPy 2.5.3, Numba 0.67.0,
Numba-CUDA-MLIR 0.5.3 with the CUDA 13 extra, and Polars 1.44.2.

Both backends use the invented TERM demo with 10,000 policies (seed 209), 372
projection months and risk-neutral Hull–White paths (seed 2026, annual mean
reversion 0.05, annual volatility 0.01). Each loads the same run file, prepares
the book in the same order and generates the same paths. Both write the normal
aggregate CSV and scenario summary. The loss statistics use step-zero
`MCEV_bel_BE`, the median and 99.5th percentile, and the upper 99.5% tail mean.

The GPU computes scenario-independent passes once per policy tile and the
remaining passes once per policy and path. It uses the same scalar formula
emitter as the CPU, with float64, fast math disabled and explicitly rounded
multiplication. The default device launch tiles hold up to 1,024 policies and
eight paths. Partial sums add policies in input order within each logical
1,024-policy block, including across physical tiles. The existing host
executor adds completed blocks in ascending order.

Input-to-report time starts just before the run reads its inputs and ends
after it writes the reports. A cold job has a fresh process and an empty
kernel cache. A warm job runs in the same process with compiled kernels and
reloads its inputs. Compute-only time covers the projection executor with
device compilation and explicit transfers subtracted. The GPU also reports
synchronized launch time separately. Transfer time measures synchronous
copies, including the host API call. Peak host working set is sampled every
50 ms. Device buffer bytes count the arrays explicitly owned by AVK. The
minimum free device memory sampled after allocation also reflects the driver
and other device users.

The script uses `avk.testing.parity` on the reports and on unrounded
policy-month samples from the first three paths and up to 1,027 policies. The
sample reports rates, decrements and amounts, including the largest absolute
difference among CPU values with magnitude at most `1e-5`.

## TERM results

| Paths | Run | CPU input to report (s) | GPU input to report (s) | CPU compute only (s) | GPU compute only (s) | Speedup |
|---:|---|---:|---:|---:|---:|---:|
| 100 | Cold | 31.15 | 12.97 | 19.90 | 4.91 | 2.40× |
| 100 | Warm | 10.84 | 5.31 | 10.40 | 4.86 | 2.04× |
| 1,000 | Cold | 136.63 | 57.09 | 123.29 | 45.98 | 2.39× |
| 1,000 | Warm | 119.05 | 49.64 | 116.10 | 46.01 | 2.40× |

| Paths | Run | CPU peak host (MiB) | GPU peak host (MiB) | Peak device buffers (MiB) | Upload (s) | Download (s) | Longest GPU launch (ms) |
|---:|---|---:|---:|---:|---:|---:|---:|
| 100 | Cold | 441 | 595 | 2,048 | 0.046 | 0.042 | 89 |
| 100 | Warm | 496 | 659 | 2,048 | 0.050 | 0.046 | 71 |
| 1,000 | Cold | 952 | 1,164 | 2,099 | 0.434 | 0.470 | 144 |
| 1,000 | Warm | 956 | 1,173 | 2,099 | 0.445 | 0.503 | 74 |

The reported runs had the shared timing lock free. The lowest sampled free
device memory was 2,858 MiB, on the cold 1,000-path run. Both jobs had the same
maximum relative error of `4.32e-11` for values, zero for decrements, and zero
for the sampled rates. The largest scaled value errors were `2.31e-15` at
100 paths and `7.22e-16` at 1,000 paths. The sampled policy-month cells within
`1e-5` of zero had zero absolute error.

| Paths | Backend | Mean BEL | Median BEL | 99.5th percentile | Upper 99.5% tail mean |
|---:|---|---:|---:|---:|---:|
| 100 | CPU and GPU | 41,442,883.08 | 41,482,388.25 | 44,219,799.39 | 44,219,799.39 |
| 1,000 | CPU and GPU | 41,494,958.01 | 41,502,590.22 | 44,290,605.02 | 44,775,498.22 |

## Universal life guarantee

The 1,000-policy, 100-path job values both floor legs and writes the paired
cost report. Both backends reported a guarantee cost of 1,553,832.76, with an
absolute difference of `2.33e-10`. The largest relative errors were
`1.96e-10` for values, `8.53e-13` for rates and zero for decrements. The
aggregate legs, guarantee files and policy sample passed parity. CPU values
within `1e-5` of zero in the policy sample had zero absolute error.

| Run | CPU input to report (s) | GPU input to report (s) | CPU compute only (s) | GPU compute only (s) | Speedup |
|---|---:|---:|---:|---:|---:|
| Cold | 24.44 | 12.79 | 12.94 | 3.97 | 1.91× |
| Warm | 4.88 | 5.09 | 3.60 | 3.87 | 0.96× |

| Run | CPU peak host (MiB) | GPU peak host (MiB) | Peak device buffers (MiB) | Upload (s) | Download (s) | Longest GPU launch (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Cold | 525 | 668 | 473 | 0.016 | 0.012 | 46 |
| Warm | 559 | 675 | 473 | 0.014 | 0.016 | 20 |

The shared timing lock was free for these runs. This job had a single warm
sample per backend. With the current CPU driver the GPU is no faster warm; the
cold run still gains from the CPU kernel's longer first compile.

```sh
uv run --locked --extra gpu python scripts/measure_gpu.py --product UNIVERSAL_LIFE --policies 1000 --paths 100 --policy-tile 256 --path-tile 4
```

## Failure behavior

The benchmark exits with a CUDA initialization error when the driver or
device cannot be initialized. An undersized device budget produces an error
with the required and available bytes. The CPU remains available through
`--backend cpu` without the optional extra.

On Windows, hiding the GPU produced `CUDA_ERROR_NO_DEVICE`. Disabling CUDA
or simulating failure to load `nvcuda.dll` also produced a driver
initialization error. To exercise the first two cases in PowerShell:

```powershell
$env:CUDA_VISIBLE_DEVICES = '-1'
uv run --locked --extra gpu python scripts/measure_gpu.py --probe
Remove-Item Env:CUDA_VISIBLE_DEVICES
$env:NUMBA_DISABLE_CUDA = '1'
uv run --locked --extra gpu python scripts/measure_gpu.py --probe
Remove-Item Env:NUMBA_DISABLE_CUDA
```

To exercise a device-memory error explicitly, use a one-byte artificial
budget. `--probe` checks discovery and context creation.

```sh
uv run --locked --extra gpu python scripts/measure_gpu.py --backend gpu --policies 32 --paths 2 --years 2 --device-budget 1
```
