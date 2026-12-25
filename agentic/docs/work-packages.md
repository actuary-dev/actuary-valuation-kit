# Agent layer: work packages for milestones M1 to M3

This file is the build plan for the rest of the agent layer. Use it to hand each package to one
implementation session (a Codex subagent or a nested Claude session) and to review its result. The
binding contract is [`interfaces.md`](interfaces.md). The design comes from `AGENTIC_ECOSYSTEM_PLAN.md`
at the repository root.

## State of the branch

Branch `ccr-2700fbc3-c8mp6k` contains:

- `main`, including phase 3: the products UNIVERSAL_LIFE, NONPAR_SAVINGS, DEFERRED_ANNUITY and
  IMMEDIATE_ANNUITY, the TechnicalProvisions run type, and the public job, governance, capability and
  trace API in `src/avk/api.py`;
- the Valuation Studio pull request (#7, `feature/studio`). It is not merged into `main` yet; merge
  `main` again once it is;
- M0 of the agent layer: run store, ingester, DuckDB catalogue, semantic layer, analytics library and
  capability matrix;
- the foundation commit:
  - the dependencies;
  - the shared schemas in `schemas/tools.py`, `docs.py`, `plan.py` and `service.py`;
  - `config.Settings`;
  - the package skeletons;
  - the import contracts;
  - `interfaces.md`.

Six agentic tests fail until WP1 lands: the new products are missing from the capability matrix, the
counts of saved runs are hard-coded, and two tests pin the old engine build.

## Orchestration

- Run at most **three to four packages at a time**, in the waves below. Give each package its own git
  worktree and branch (`agentic/wpN-<slug>`) from the branch head. Merge each branch into
  `ccr-2700fbc3-c8mp6k` after review. Re-lock `agentic/uv.lock` with `uv lock` when two branches both
  added dependencies.
- After a wave is merged, run every agentic check on the merged branch before starting the next wave.
- The orchestrator reviews each result against the brief and the rules below before merging.

| Wave | Packages (in parallel) | Why this order |
|---|---|---|
| 1 | WP1 Rebaseline, WP4 Docs server, WP5 Governance, WP6 Graph | WP1 fixes the shared catalogue and capabilities. WP4 and WP5 have no dependencies. WP6 is the longest and works against fakes. |
| 2 | WP2 Data server, WP3 Engine server, WP7 Frontend | They build on WP1's catalogue and capabilities and on WP5's pseudonymiser and ledger. |
| 3 | WP8 Integration | Needs everything above. |
| 4 | WP9 Finish | CI, Docker, documentation and the showcase page. |

## Rules for every package (give these to every session)

1. Read `CLAUDE.md`, `agentic/docs/interfaces.md`, the plan sections named in the brief, and the
   existing code in `agentic/src/avk_agents/` with its tests. Reuse that code; don't duplicate it.
2. Work only under `agentic/`. Never change engine code (`src/`), engine tests (`tests/`), the saved
   tables, the root `uv.lock` or the root `pyproject.toml`.
3. Import only `avk.api` and `avk.testing.parity` from the engine; import-linter enforces this. Prefer
   the public API to re-implementing engine behaviour. That API covers:
   - jobs, governance and approvals;
   - `capabilities()`, `output_dictionary()`, `trace_amount()` and `compare_jobs()`;
   - `catalog()`, `describe_run()`, `read_input()` and `preflight()`;
   - `compile(explain=True | listing=True)` and `generate_demo()`.
4. Numbers:
   - Compare with the `avk.testing.parity` tolerance classes (`analytics/tolerance.py`). Never relax
     decrement tolerances.
   - A language model never computes a number (P1).
   - Use no real policy or assumption data: only invented demo books (`avk.api.generate_demo`) and the
     saved demo tables.
5. The engine and its kernel cache:
   - Set one kernel cache shared by every worktree, outside the repository: `AVK_CACHE_DIR` and
     `NUMBA_CACHE_DIR` (for example `~/avk-work/kernel-cache` and `~/avk-work/kernel-cache/numba`).
     Warm it once with `avk.api.compile([code])` for every product. UNIT_LINKED takes about 3 minutes
     cold and the others 5 to 30 seconds.
   - StressCapital, IFRS17 and TechnicalProvisions use separate kernel identities and compile on first
     use.
   - **Run engine work one job at a time across all sessions**: take a shared lock file around each
     engine run (`flock` on macOS or Linux; `scripts/reproduce_demo.py --lock` does this per run).
   - Tests that run the engine are marked `@pytest.mark.engine` and deselected by default. Prefer
     Valuation and Sensitivities runs on books of at most 1,000 policies.
6. Restrictions inside tests and runtime code:
   - No network and no model API calls in tests. A real model call is marked `live_model`.
   - DuckDB extensions are not installed at runtime, so don't use `INSTALL fts` or httpfs.
7. Code standards:
   - Python 3.13+, `mypy --strict`, ruff with line length 100.
   - Pydantic v2 frozen models, based on `schemas.provenance.Frozen`.
   - Docstrings cite the plan section they implement.
   - Tests state their hand calculations.
   - No TODO stubs in delivered code.
8. Shared files: touch only the files you own, plus additive changes to `schemas/`, `pyproject.toml`
   and `interfaces.md` when unavoidable. Report every such change.
9. Checks, run from `agentic/`; all must pass:
   ```sh
   uv sync --locked
   uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports
   uv run pytest -q
   ```
   Also run your own `-m engine` and `-m integration` tests. The frontend adds
   `npm ci && npm run typecheck && npm test && npm run build`.
10. Commits:
    - Make them in logical steps, with the subject `agentic: <summary>` and a short body.
    - Add the session's attribution trailers.
    - Put no model identifiers in code, comments or documents.
    - Don't push or open pull requests from a package session; the orchestrator does that.
11. Report:
    - branch and commits;
    - files changed;
    - what was implemented;
    - test counts and the tail of each check;
    - changes to shared files;
    - deviations from the plan, with reasons;
    - known gaps.

---

## WP1 Rebaseline (wave 1)

**Plan sections:** 2.5, 2.6, 6.2 (semantic layer), 11 (M0 row). Also read `agentic/README.md` and
`agentic/docs/m0-evidence.md`.

1. **Capability matrix.**
   - Add the four new products to `semantic/product_capabilities.yaml`: run types, native cases,
     supported shocks, bases, IFRS 17 model, capital step, seriatim step and case-impact metrics.
   - Derive them from the engine: `avk.api.capabilities()`, `avk.api.output_dictionary()`,
     `src/avk/products/*`, `docs/products/*` and the saved tables.
   - Re-check the existing seven products and fix any drift.
   - Extend `tests/test_capabilities_contract.py`:
     - an always-on, in-process comparison of the YAML with `avk.api.capabilities()`;
     - the opt-in `-m engine` probe, now covering every product with 24-policy demo runs.
2. **Saved demo.**
   - Derive expected counts from `tests/saved/demo/MANIFEST.json` (now 40 runs and 129 tables); never
     hard-code them.
   - Catalogue every saved run, checking new folder layouts and table names.
3. **Semantic layer.**
   - Add measures for the new products to `semantic/measures.yaml`: reserves on each basis, best
     estimate, capital where it applies, and IFRS 17 where it applies.
   - Give each measure correct columns, steps, units, signs and identities.
   - Extend `column_classes.yaml` as needed.
   - Prove every new measure resolves through `catalog.measures.Resolver` on the saved tables, and that
     its identities close.
4. **Baseline policy.** Fail only when the numbers can change, not on unrelated engine merges.
   - The `BASELINE` in `catalog/engine_build.py` records:
     - the wheel SHA-256 and engine version;
     - the `git rev-parse HEAD:src` tree hash;
     - every product's kernel identity, from `avk.api.compile([], listing=True)`;
     - the SHA-256 of the saved-table manifest.
   - Tests:
     - saved-table digests, or `src/avk/testing/parity.py`, differ from the baseline: hard failure;
     - kernel identities differ: hard failure, telling the reader to run `scripts/rebaseline.py` and
       re-run the reproduction;
     - only the wheel or the source tree differs: a pytest **warning**, not a failure.
   - Write `scripts/rebaseline.py`: idempotent, with a `--check` mode.
   - Remove the old `git diff … uv.lock pyproject.toml` assertion.
5. **Reproduction.**
   - Run `scripts/reproduce_demo.py run --lock <lockfile>`, then `verify`, for all 40 saved runs.
   - Regenerate the table in `docs/m0-evidence.md` from the script's output; never type it by hand.
   - Update counts, baseline, CSM roll-forward residuals and identities, and note what changed since the
     old baseline.
   - Exit criteria: every saved run reproduces bitwise or within tolerance, with none different, and
     the UNIT_LINKED roll-forward closes.
6. **README.** Update `agentic/README.md`.

**Owns:** existing `catalog/` modules; `semantic/` capabilities, measures and classes;
`scripts/reproduce_demo.py`; `scripts/rebaseline.py`; `docs/m0-evidence.md`; `README.md`; and the
existing tests `test_project.py`, `test_catalog.py`, `test_capabilities_contract.py`, `test_semantic.py`,
`test_exit_criteria.py` and `conftest.py`.

## WP2 actuarial-data MCP server (wave 2)

**Plan sections:** 3, 5, 6.0, 6.2, 7, 9 (which data tools each walkthrough step calls) and 15 (R7, R9).

Implement exactly the tools in `interfaces.md` §4.1, returning models from `schemas/`.

- **`service.py`.** `ActuarialDataService(settings, principal, …)`, built on `RunStore`, `Catalog` and
  `Resolver`. Extend those only additively. Every tool filters by `Principal.products` (G-11); a run
  outside the user's entitlement returns the `not_entitled` ToolError.
- **Evidence cache.** Store every returned `EvidenceItem` in `<home>/evidence-cache.duckdb`, with
  table-shaped evidence written as Parquet. Then `get_evidence` and `run_analytic(evidence_ids=…)` work
  by id, and the graph never sends numbers to a tool.
- **`run_analytic`.** Dispatch through `analytics.registry.ANALYTICS`. Derived items carry
  `provenance.function`, `parents`, `arguments` and `arguments_sha256`, and are sealed with
  `schemas.provenance.seal`.
- **`compare_runs`.**
  - Deltas come from analytics, never from inline arithmetic.
  - Each row gets a parity verdict under the tolerance class rules.
  - A8 comparability: same engine build, kernel identity and template lineage. Otherwise set
    `comparable=False` with notes.
- **`attribute_movement`.**
  - Check that the seriatim rows sum to the aggregate (G8) before joining on Policy_Number.
  - Classify policies as stayers, new or exits.
  - Aggregate by the requested dimension and rank the contributions.
  - Merge cells smaller than `min_cell` into "other".
  - Return an `unexplained` item.
  - Test fixtures: two small invented books run through the engine with seriatim output; mark those
    tests `engine`. Also unit-test the logic on synthetic frames.
- **`sql_guard.py`.**
  - Parse with sqlglot. Accept only a single SELECT or WITH.
  - Forbid COPY, ATTACH, INSTALL, LOAD, PRAGMA, SET, CREATE, EXPORT and every table function.
  - Relations must be catalogue views of the entitled `run_ids`. Deny PII columns.
  - Use a read-only connection that is locked down.
  - Limits: a 10 s timeout, 200 rows to the model, 1 M rows materialised.
  - For stable evidence, use threads=1 and append an ORDER BY on the grouping keys (G12).
  - Write adversarial tests: comments, CTE tricks, Unicode, string-built function names, subqueries
    into other runs, `information_schema` and the `duckdb_*` functions.
- **`catalog/assumption_registry.py`.**
  - Wrap `avk.api.assumption_set`, `approve_assumption_set`, `approval_status` and `approval_history`,
    with the register under `Settings.approval_register`.
  - Ids take the form `<name>@<version>`, with per-table digests.
  - `diff_assumptions` reports which tables changed, with the mean and maximum change by axis.
  - Also provide `get_assumption_table` and `register_from_run_file(path, name)`.
- **Cross-basis (M3).**
  - `semantic/crossbasis_map.yaml` links each product's measures across bases: statutory, best
    estimate, IFRS 17 BEL, RA and CSM, and Solvency II technical provisions and SCR where they are
    produced. It names the mechanism that differs: discount curve, margins, contract boundary, RA, CSM
    or floors.
  - `analytics/crossbasis.py` registers a tested `crossbasis.bridge` analytic. See plan §9.2.
- **`server.py`.**
  - `build_server(settings, principal=None) -> FastMCP`, named `actuarial-data`.
  - Annotations: read-only, idempotent, `openWorldHint=False`.
  - `main()` runs it over stdio (`avk-data-mcp`).
  - Test through `fastmcp.Client(server)` in memory, plus one stdio test marked `integration`.

**Owns:** `mcp_servers/actuarial_data/`, `catalog/assumption_registry.py`, `catalog/evidence_cache.py`,
`analytics/crossbasis.py` and `semantic/crossbasis_map.yaml`, with their tests.

## WP3 valuation-engine MCP server, jobs and transforms (wave 2; the largest)

**Plan sections:** 2 (engine audit), 3, 5, 6.0, 6.1 (including guardrails G-1 to G-11 and the chained
AoC), 8.5, 9.1, 9.3, 12, 13 (work around the engine gaps; don't fix them). Read all of
`src/avk/api.py`, `docs/reference/run-file.md`, `docs/audit-trail.md` and `src/avk/runs/cases.py`.

- **`catalog/templates.py`.** The registry of official run templates (`TemplateRef`):
  - content-addressed and immutable, with ids `<slug>@<n>`;
  - `bootstrap_demo_templates(settings, policies=…)` writes an invented book with `generate_demo` and
    registers its run files;
  - it includes an opening and closing pair at two valuation dates for UNIT_LINKED and for one product
    with native cases. If the generator gives only one date, derive the second deterministically and
    document how.
- **`catalog/artefacts.py`.** A content-addressed store of derived artefacts, recording the transform,
  inputs, parameters and approval (G-5).
- **`transforms/`:**
  - `derive_shocked_curve`, with an equivalence test against the engine's own interest case where one
    exists;
  - `filter_policies`: predicates compiled to Polars expressions, never `eval`; companion tables
    filtered on Policy Number;
  - `swap_assumption_group`.
- **`semantic/aoc_groups.yaml`.** Input groups mapped to the logical tables of each product, verified
  against the inputs each product declares.
- **`jobs/`:**
  - `queue.py`: SQLite at `Settings.jobs_db`, idempotent by content-addressed run id.
  - `worker.py`: use the engine's job API, with its store at `Settings.engine_jobs`, if it supports
    per-job cancel; otherwise a subprocess around `avk.api.run`. Justify the choice. Cancel terminates
    the job and quarantines its partial output, which is never ingested.
  - `limits.py`: G-1 to G-11, configurable per role.
  - `estimator.py`: the plan's formula, plus cold-compile risk from the listed kernel identities.
  - `approvals.py`: HMAC-SHA256 tokens bound to the spec hash, user, role and expiry, with a key under
    `Settings.keys` and a constant-time check. Adversarial tests: wrong spec, wrong user, expired,
    tampered, role too low.
  - `warmup.py` (G-10): refuse uncached kernel identities during business hours unless overridden.
  - Ingest completed runs into the shared RunStore and catalogue, with `parent_run_ids` and purpose.
- **`mcp_servers/valuation_engine/`:**
  - `spec_builder.py`: materialises a RunSpec as `run.json` deterministically from a template, using
    `Inputs.Replace`, `Cases` and policy filters. `run_id = "run_" + sha256(canonical spec, input
    digests, engine build)[:16]`, with deduplication.
  - `capabilities.py`, `service.py` and `server.py`: server `valuation-engine`; submit tools are not
    read-only but are idempotent; cancel is destructive; stdio entry point `avk-engine-mcp`.
  - The tools in `interfaces.md` §4.2, plus `get_aoc_result(job_id)` and `get_ladder_result(job_id)`,
    with result models added to `schemas/engine.py`. An AoC result holds the runs per step, the
    movement evidence per step (`analytics.attribution.sequential`), the telescoping check, and the A6
    reproduction verdicts: S0 against the official opening and Sn against the official closing.
  - Approval: when the estimate requires approval and the token is missing or invalid, return
    `JobTicket(state="awaiting_approval")` and execute nothing (P5). Test this adversarially.
  - Pass engine ConfigError and InputError messages through, with policy numbers pseudonymised.
- **AoC and ladder mechanics:**
  - Products with native cases: a single Sensitivities run with Cases and Overrides.
  - UNIT_LINKED: one Valuation per step, with different `Inputs.Replace`.
  - UNIT_LINKED interest ladder: derived curves plus Valuations. Other UNIT_LINKED risks are refused
    with a capability ToolError.
- **`mcp_servers/sandbox/runner.py`** (`run_sandboxed_script`):
  - a `python -I` subprocess with no network and writes only to a temporary folder;
  - resource limits;
  - evidence values in as JSON, named scalars and vectors out;
  - outputs become derived evidence with provenance function `sandbox:<sha256>`.
- **Engine tests** (marked `engine`, run under the engine lock, small books):
  - submit with deduplication, cancel, timeout, and `awaiting_approval` without a token;
  - chained AoC on a native-cases product and on UNIT_LINKED, with exact telescoping and A6 passing;
  - shock ladders of both kinds;
  - cohort rerun.

  Add FastMCP in-memory tests and one stdio test.

**Owns:** `catalog/templates.py`, `catalog/artefacts.py`, `transforms/`, `jobs/`,
`semantic/aoc_groups.yaml`, `mcp_servers/valuation_engine/` and `mcp_servers/sandbox/`. Don't edit the
existing catalogue modules; add functions in your own modules instead.

## WP4 methodology-docs MCP server (wave 1)

**Plan sections:** 3, 6.0, 6.3, 8.6 (A10), 9, 15 (R7, R9).

Implement exactly the tools in `interfaces.md` §4.3, using the models in `schemas/docs.py`.

- **`indexer.py`.** The corpus is pinned to a git commit, read with `git show <commit>:<path>` and
  `git ls-tree`, never from the working tree. It covers:
  - `docs/**/*.md`, including the generated references, `docs/audit-trail.md` and the output
    conventions;
  - `docs/superpowers/specs/*` and `plans/*`;
  - `src/avk/presets/README.md` and `CHANGELOG.md`.

  Chunk by H2 or H3, 300 to 800 tokens, with metadata: doc_id, path, GitHub-style anchor, commit,
  doc_type, regime, product and heading. Passage ids are `ps_` + the first 12 hex of
  sha256(doc_id, anchor, commit, text). Store the index in DuckDB at `Settings.docs_index`, keyed by
  commit.
- **`retriever.py`.** Hybrid retrieval without DuckDB extensions:
  - BM25, tested against a hand-computed score on a three-document corpus;
  - a deterministic dense signal: hashed character n-gram TF-IDF with cosine similarity; no model
    downloads;
  - reciprocal-rank fusion with k = 60;
  - the best row of each generated column table keeps its rank; its other rows follow every other match;
  - filters on scope, product and commit;
  - at least 15 realistic queries with the expected path in the top 3; report recall@3 and MRR.
- **R7.** Passages are returned verbatim, as data. A planted "ignore previous instructions" chunk comes
  back unchanged and has no effect.
- **`lineage.py`.**
  - `explain_formula` parses `avk.api.compile([product], explain=True)` output into `FormulaLineage`,
    cached per kernel identity.
  - Check the result against `trace_amount` and `output_dictionary`.
  - Test that UNIT_LINKED `gf_reserve_held` is equivalent to `max(gf_reserve_dcf, 0.0,
    gf_reserve_floor)`, or record the current engine's form.
- **Reference tools.**
  - `get_output_column`: `avk.api.output_dictionary()` plus the passage in
    `docs/reference/output-columns.md`.
  - `get_run_settings_explained`: pairs `run_record.json` settings with `docs/reference/run-file.md`.
- **Regulatory corpus** (`get_regulatory_reference`).
  - A loader for a licensed directory at `Settings.regulatory_corpus`. Citations normalise, so
    "Art 39", "Article 39" and "2015/35 art. 39" are the same.
  - No regulation text ships in the repository. Without a corpus the tool returns `not_found` with a
    remediation.
  - Tests use a clearly synthetic fixture corpus.
- **Governance records** (`get_governance_record`).
  - Records in force at a date, from YAML or JSON under `Settings.governance`, plus
    `avk.api.approval_history`.
  - Ship a demo store under `agentic/demo/governance/` whose records are clearly invented: a model
    change log, assumption sign-offs and a methodology note.
- **`server.py`.**
  - Server `methodology-docs`, read-only, with the stdio entry point `avk-docs-mcp`.
  - Also expose `build_index(settings, commit=None)`.
  - Test in memory, plus one stdio test.

**Owns:** `mcp_servers/methodology_docs/`, `agentic/demo/governance/`, and their tests.

## WP5 Governance, audit gate and observability (wave 1)

**Plan sections:** 3 (P1, P2, P7, P8), 5, 8.2, 8.5, 8.6, 9, 12, 14, 15 (R9). The graph-facing modules
must not import DuckDB, the engine or the catalogue (an import contract checks this).

- **`governance/ledger.py`.** The `EvidenceLedger` protocol from `interfaces.md` §6, plus
  `InMemoryLedger`. The ledger is content-addressed: the same id with different content is an error.
- **`governance/ledger_store.py`.** `DuckDBLedger`:
  - append-only, with insert-only code paths;
  - every row carries `prev_hash` and `row_hash`, chaining the rows of each table;
  - `verify_chain()` detects tampering; test it by editing the file from another connection;
  - safe across threads with a lock.
- **`governance/audit.py`.** The deterministic gate, A1 to A10, exactly as plan §8.6:
  - Grammar: placeholders `{{E:ev_<12 hex>|fmt}}`, with fmt one of money, money_k, money_m, pct, bp,
    ratio, count or raw; citations `[[C:ps_<12 hex>]]`.
  - A1 lints digits, written numbers ("ten", "half", "double"), percentages and currency amounts. It
    whitelists IFRS 17, Solvency II, article numbers, dates, variant names, AoC step names and "Q1".
  - A5 checks:
    - direction words against the sign of the referenced delta under the sign registry, including
      releases stored as negatives;
    - units against formats;
    - that "primary driver" references the rank-1 driver.
  - A10 recognises methodological sentences by a vocabulary of method terms.
  - Then `async def audit(...) -> AuditReport`, with an optional advisory critic that can only
    downgrade the verdict to `qualified` and add caveats.
  - Any deterministic failure gives `fail`. The gate fails closed on errors from the `Verifier`.
- **`governance/render.py`.**
  - Formatters for each unit and format.
  - `render(draft, evidence, passages, *, precision)` returns the markdown, the numbered citations
    (path#anchor@commit) and the evidence appendix rows.
  - Rendering only formats stored values; it never computes.
- **Other modules:**
  - `governance/answer_record.py`;
  - `governance/redaction.py`: deny-listed fields, policy-number patterns and free-text scrubbing;
  - `governance/pseudonymise.py`: HMAC `pn_<10 hex>`, with the key under `Settings.keys`;
  - `observability/tracing.py`: OpenTelemetry, off unless `AVK_AGENTS_TRACING=console|otlp`, with a
    redacting span processor tested through an in-memory exporter;
  - `observability/metrics.py`.
- **Planted errors.** `governance/planted.py` generates at least 25 faulty drafts. Each must be blocked
  with the right check id, and the clean drafts must pass. The faults include:
  - a wrong sign word, a free digit or a number word;
  - an unknown id, a stale digest or a recomputation mismatch;
  - an undisclosed residual, a wrong primary driver, or a comparison across engines without
    disclosure;
  - an uncited or unresolved citation;
  - a policy-number leak or a small cell;
  - a failed reproduction;
  - a percentage formatted as money.

**Owns:** `governance/` and `observability/`, with their tests.

## WP6 LangGraph orchestration (wave 1; the longest)

**Plan sections:** 3, 4, 5, 6 (the tool tables), 8 (all), 9 (all three walkthroughs, which the graph
must reproduce), 10, 14, 15. The graph never imports the engine, catalogue, jobs, transforms, servers,
service or DuckDB.

- **`runtime.py`.** `AgentRuntime` holds the gateway, ledger, models, events, verifier and settings,
  plus `auditor` and `renderer` callables. Those default to `governance.audit.audit` and
  `governance.render.render`, imported lazily; inject fakes in the tests.
- **`gateway.py`.**
  - `ToolGateway`, `ToolCallFailed` and `FastMCPGateway`. It takes one `fastmcp.Client` per server,
    and accepts either FastMCP objects (in-memory) or stdio commands.
  - The tool-result guard:
    - truncates results;
    - wraps passages as data;
    - validates results into the schemas;
    - stamps evidence and passages into the ledger;
    - enforces the budget of 40 calls per question and 3 retries per task;
    - emits events.
  - `FakeGateway`: canned, schema-valid results for the walkthroughs, stored as JSON fixtures that are
    internally consistent.
- **`state.py`.** Plan §8.2, plus `passages` and `events_seq`.
- **`models.py`.** `ModelFactory`: the tiers strong, mid and small map to
  `langchain_anthropic.ChatAnthropic` when `model_provider == "anthropic"`. The **offline
  deterministic mode** is first-class:
  - rule-based intake;
  - a template planner and a template synthesiser covering Q1, Q2 and Q3 and their variants for every
    product;
  - refusal and `insufficient_evidence` paths;
  - drafts with no digits.
- **`prompts/`.** Versioned prompt files: role; the no-arithmetic rule word for word; measures and
  signs; capability rules; output schema. `load(name) -> (text, sha256)`.
- **`nodes/`:**
  - intake and clarify (interrupt);
  - `scope_resolver`, deterministic, using `list_runs`;
  - the planner, with structured `Plan` output;
  - `validate_plan`: acyclic, known agents, capability matrix, budget and known measures;
  - the dispatcher, a `Send` fan-out;
  - `job_waiter`: `wait_job` of at most 25 s, checkpointed, never resubmitting; long jobs move the
    thread to `awaiting_human`;
  - the approval gate, `approve_compute` and `approve_override` interrupts. On approval it calls
    `issue_approval` and then submits;
  - join and the synthesiser;
  - `audit_gate`: on failure it re-plans, at most twice, then answers `insufficient_evidence`;
  - the release interrupt;
  - the renderer, which writes the `AnswerRecord` to the ledger.
- **`specialists/`.** Five specialists: aoc, cross_basis, sensitivity, data_analyst and methodology.
  - LLM mode: LangChain v1 `create_agent` with fixed tools, Findings as the response format, and
    human-in-the-loop on `submit_*`.
  - Offline mode: deterministic recipes calling the same tools.
- **`graph.py`.**
  - `build_graph(checkpointer=None)` builds the topology of plan §8.1, with `context_schema`.
  - Add `langgraph.json` and an `AsyncSqliteSaver` helper.
  - Budgets: 40 tool calls and 10 minutes of model time per question.
- **Tests**, offline and with LangChain fake chat models:
  - the three walkthroughs, end to end;
  - clarify then resume; approve, edit and reject;
  - an audit failure that re-plans and ends in `insufficient_evidence`;
  - the job waiter resuming after a simulated crash;
  - a parallel fan-out;
  - budget exhaustion;
  - refusal;
  - plan-validator rejections;
  - no digits in any offline draft;
  - one deselected `live_model` test.

**Owns:** `agents/`, `langgraph.json` and `tests/agents/`.

## WP7 Agent Console frontend (wave 2)

**Plan sections:** 1, 3, 4, 8.1, 8.5, 8.6, 9. The contract is `interfaces.md` §7 and §8.

- **Stack and look.** Reuse the stack and exact versions of `studio/`: React 18, Vite 7, TypeScript
  5.9, Tailwind 4, Radix, TanStack Query, zustand, lucide, and the Fraunces, Inter and JetBrains Mono
  fonts. Reuse its design language too. Don't modify `studio/`.
- **Build.**
  - The build goes to `src/avk_agents/service/static/` and is committed.
  - The development server runs on port 5174 and proxies `/api` to `127.0.0.1:8770`.
- **Screens.** All of them are responsive, keyboard accessible, and work in light and dark.
  - **Ask and thread workspace:**
    - the thread list and a composer with the three walkthrough questions as suggestions;
    - a live timeline streamed over SSE from `/events`: intake, scope, plan, parallel tasks and tool
      calls, jobs, audit and rendering;
    - the plan as a graph of tasks;
    - the rendered answer, with an evidence chip for every figure. Hovering shows the label, run,
      measure, basis and step. Clicking opens a drawer with the full provenance: runs, template, date,
      assumption set, engine build, kernel identity, SQL or function and arguments, and digests;
    - citations open their passages;
    - the verdict and caveats.
  - **Approvals inbox:**
    - clarify-scope choices;
    - approve-compute cards with the spec diff, cost, compute class, cold-compile risk and artefact
      digests, and approve, edit and reject actions;
    - approve-override, for reviewers only;
    - release-answer;
    - a role switcher using the headers `X-AVK-User` and `X-AVK-Role`.
  - **Audit report:** A1 to A10 plus the critic, with the offending tokens highlighted.
  - **Evidence and answer records:** a searchable table, and JSON export.
  - **Runs catalogue:**
    - filters, and run detail with columns, tolerance class, unit, sign and measures;
    - a measure browser;
    - two-run comparison with delta and parity verdict;
    - the CSM roll-forward waterfall, showing closure and residual;
    - the AoC waterfall.
  - **Jobs monitor**, **methodology search**, **capability matrix**, and an **About** page from
    `/api/info`.
- **Data layer.**
  - A typed client for every endpoint, plus SSE with reconnect and an `after` cursor.
  - A mock backend, used with `VITE_MOCK=1` or automatically when the API is unreachable, and labelled
    "demo data".
  - Fixtures in `web/src/mocks/recordings/*.json.gz` follow the schemas exactly and are internally
    consistent: waterfalls telescope, and deltas equal b − a. They cover:
    - the three walkthroughs;
    - one thread awaiting approval;
    - one qualified answer;
    - one `insufficient_evidence`.

    WP8 replaces them with recordings from the real offline graph.
- **Showcase build.** `npm run build:showcase` writes `web/dist-showcase/index.html`: a single file
  with everything inlined and the mock data forced (a pinned single-file Vite plugin).
- **Rules.**
  - The UI never computes numbers; it only formats stored values in the renderer's formats.
  - Tests use vitest.
  - Capture screenshots with Playwright and fix the visual problems they show.

**Owns:** `agentic/web/` and `src/avk_agents/service/static/`.

## WP8 Integration (wave 3)

- **`service/wiring.py`.** Build the three servers in process, a `FastMCPGateway` over in-memory
  clients, a `DuckDBLedger`, a `Verifier` over the gateway, the `ModelFactory` and the checkpointer.
  It also accepts stdio servers.
- **`service/threads.py`.** Run the graph in background tasks. Persist events in the ledger and stream
  them; resume interrupts; recover after a restart through the checkpointer.
- **`service/app.py`.**
  - The FastAPI app exactly as `interfaces.md` §7.
  - It serves the built frontend at `/`.
  - Write `scripts/export_openapi.py`.
- **`service/cli.py`** (`avk-agents`):
  - `serve`;
  - `ask` (prints the rendered answer and the audit);
  - `demo init`: templates, official runs executed and ingested, saved references ingested,
    assumption sets registered, the docs index built and the demo governance store loaded;
  - `index-docs`, `warmup`, `evals`;
  - `mcp <server>` over stdio or HTTP.
- **End to end.** The offline graph answers Q1, Q2 and Q3 on the demo workspace with an audit pass.
  Record their threads as the frontend's fixtures, then check the frontend against the live service
  with Playwright.
- **Evaluation suite** (plan §14), in `evals/` and `src/avk_agents/evals/`:
  - question datasets with expected evidence and verdicts;
  - planted books and planted drafts;
  - evaluators for numeric fidelity, traceability, gate block rate and latency;
  - `run_evals.py` with the thresholds.
- **Exit criteria.** The M1 to M3 rows of plan §11 hold wherever they are testable without people:
  - 100% numeric fidelity and traceability on the evaluation set;
  - every planted error blocked;
  - A6 reproduction passing on the demo books;
  - no compute without approval, tested adversarially;
  - median read-only answer under 60 s, offline.

## WP9 Finish (wave 4)

- **Docker.** `docker/worker.Dockerfile`, `mcp.Dockerfile` and `compose.yaml`.
- **CI.** A separate GitHub Actions workflow for `agentic/**` only (path filter):
  - `uv sync --locked`, ruff, mypy, lint-imports, pytest and `scripts/rebaseline.py --check`;
  - the frontend typecheck, tests and build.

  No engine-marked tests, and no change to the existing root workflow.
- **Documentation.** `agentic/README.md`, an operations guide, and an M1 to M3 evidence document
  generated from the evaluation run.
- **Showcase.** Publish the single-file build as a showcase page with recorded demo data only.
- **Final pass.** Merge `main` again, which by then includes the studio pull request. Run every check
  and push the branch. No pull request unless asked.
