# avk-agents

The agent layer for Actuary Valuation Kit, as described in `../AGENTIC_ECOSYSTEM_PLAN.md`. This
package holds milestone **M0 (foundations)**: run store, catalogue, semantic layer, analytics
library and capability matrix. The MCP servers, job queue and LangGraph orchestration come in M1 and
M2.

It is a separate uv project, not a workspace member of the engine. It depends on the engine through
a non-editable path source (`[tool.uv.sources]`), so it runs against an installed wheel, as a
worker would. It uses only `avk.api` and `avk.testing.parity` from the engine, a rule that
`lint-imports` enforces.

## Layout

```text
src/avk_agents/
  schemas/      Pydantic models: provenance (RunRef, SavedRunRef, EvidenceItem, ...),
                engine specs (RunSpec, ShockSpec, AocRequest, ...), catalogue and data results
  catalog/      engine_build (wheel identity), run_store, ingest, duckdb_catalog, measures
  semantic/     measures.yaml, sign_conventions.yaml, product_capabilities.yaml,
                column_classes.yaml, and their typed loaders
  analytics/    attribution, waterfall, identities, ratios, sensitivity, floors,
                parity_bridge, evidence (registered with tolerance classes)
  agents/       M1 placeholder; may reach data and compute only through MCP
scripts/reproduce_demo.py   re-run the saved demo through the engine, compare under parity,
                            close roll-forwards and identities, render the evidence section
scripts/rebaseline.py       record or check the engine baseline in catalog/engine_build.py
docs/m0-evidence.md         exit criteria, baseline, reproduction results, engine findings
```

Import layers, from top to bottom: `catalog`, `analytics`, `semantic`, `schemas`. `analytics`,
`semantic` and `schemas` import neither DuckDB nor `avk.api`.

## Engine baseline

The agent layer is built and tested against the engine source recorded in
`catalog/engine_build.py` (`BASELINE`): the last commit that changed `src/`, the `src` tree hash,
the engine version and wheel SHA-256, every product's Valuation kernel identity (per machine,
because identities hash the target machine), and the SHA-256 of the saved demo tables, their
manifest and `src/avk/testing/parity.py`. The current baseline is the engine at `db90f79`, after
PR #5, phase 3 (eleven products) and the Valuation Studio merged.

`tests/test_project.py` fails only when the numbers can change:

- the saved tables, their manifest or the tolerance policy differ: the numerical reference
  moved, which needs maintainer approval;
- a kernel identity differs: run `scripts/rebaseline.py`, then re-run the reproduction
  (`scripts/reproduce_demo.py`) and update `docs/m0-evidence.md`.

A different wheel, version, source tree or installed build only raises
`EngineBaselineWarning`. `uv run python scripts/rebaseline.py --check` reports every difference
and exits 1 only on hard drift. Soft drift alone prints a notice and exits 0. Use `--strict`
to exit 1 on any drift. Both checks are read-only. Run the script without flags to record the
baseline. A second write-mode run with the same inputs leaves the recorded baseline intact.

The engine is installed from `..` as a wheel, so changes to the engine source are not picked up
until you reinstall it:

```sh
uv sync --reinstall-package actuary-valuation-kit
```

`EngineBuild.from_checkout` builds the wheel and checks that the installed files match it. That
wheel's SHA-256 becomes `RunRef.engine_build`. It depends on the checkout's line endings: a
Windows checkout with `core.autocrlf=true` packs CRLF sources and gets another digest.

## Products and measures

`semantic/product_capabilities.yaml` covers all eleven products: run types, native Cases,
shocks, bases, IFRS 17 model, capital step, seriatim step and case-impact metrics. The four
account and annuity products (UNIVERSAL_LIFE, NONPAR_SAVINGS, DEFERRED_ANNUITY,
IMMEDIATE_ANNUITY) run Valuation and Cases only; TERM, CREDIT_LIFE and the riders also run
TechnicalProvisions. `semantic/measures.yaml` has reserves on each basis, best estimate,
capital and IFRS 17 measures where they apply, including the policy-account ledger, whose
identity subtracts outflows (`identity_subtract`).

## Use

```python
from pathlib import Path

from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.catalog.ingest import ingest_saved_tree
from avk_agents.catalog.measures import Resolver
from avk_agents.catalog.run_store import RunStore

repository = Path("..").resolve()
store = RunStore(Path("runstore"))
refs = ingest_saved_tree(store, repository / "tests/saved/demo/10000", repository)
resolver = Resolver(Catalog(store))
ul = next(r for r in refs if r.products == ("UNIT_LINKED",) and r.mode == "rollforward")
waterfall = resolver.get_rollforward(ul.run_id, "csm")
assert waterfall.closes and waterfall.release_sign_holds
```

Engine output folders are ingested with `ingest_run(store, output, EngineBuild...)`. The ingester:

- copies every file, including `run_record.json`, and hashes it;
- captures each input once into `artefacts/<sha256>/`;
- converts CSV to Parquet, keeping identifier and text columns as written text;
- registers one DuckDB view per table.

Read-only catalogue connections can open only the stored Parquet files.

## Checks

```sh
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run lint-imports
uv run pytest
uv run python scripts/rebaseline.py --check
```

`uv run pytest -m engine` projects every run type of every product on 24-policy demo books and
shows gap G2 failing at run time. Take the machine's engine lock around it, and set
`AVK_CACHE_DIR` to a warm kernel cache: StressCapital, IFRS 17 and TechnicalProvisions kernels
compile on first use, and a cold UNIT_LINKED kernel takes minutes.
