# Agent layer: interfaces and ownership

This is the integration contract for the agent layer (milestones M1 to M3 of
`AGENTIC_ECOSYSTEM_PLAN.md`). The plan says *what* and *why*; this file fixes the names, signatures and
boundaries that independently built parts must agree on. If you need to change something here, change
it in one place, say so in your report, and keep the change additive.

## 1. Rules for every contributor

- Follow `../CLAUDE.md`. **Never change engine code (`src/`), engine tests (`tests/`), saved tables
  (`tests/saved`), the root `uv.lock` or the root `pyproject.toml`.** Work only under `agentic/`.
- Import only `avk.api` and `avk.testing.parity` from the engine (import-linter enforces this). The
  public API is large: jobs (`submit_job`, `wait_job`, `cancel_job`, `job_progress`, `job_result`,
  `verify_job`), governance (`assumption_set`, `approve_assumption_set`, `approval_status`,
  `approval_history`, `submit_governed_job`), `capabilities()`, `output_dictionary()`, `trace_amount()`,
  `compare_jobs()`, `catalog()`, `describe_run()`, `read_input()`, `preflight()`, `compile(explain=True)`,
  `generate_demo()`. **Prefer these to re-implementing engine behaviour.** Read `src/avk/api.py`.
- Compare numbers with `avk.testing.parity` tolerance classes (`analytics.tolerance`). Never relax
  decrement tolerances. A language model never computes a number (P1).
- No real policy or assumption data anywhere. Demo books from `avk.api.generate_demo` are invented.
- **Engine runs are serialised machine-wide.** Wrap any command that calls `avk.api.run`,
  `avk.api.compile` (without `listing=True`), `submit_job`/`work_job`, or `pytest -m engine` in
  `flock $HOME/avk-work/engine.lock …`. Always export
  `AVK_CACHE_DIR=$HOME/avk-work/kernel-cache NUMBA_CACHE_DIR=$HOME/avk-work/kernel-cache/numba`.
  Every product's Valuation kernel is warm. StressCapital, IFRS 17 and TechnicalProvisions kernels are
  separate identities (G-10) and may be cold (UNIT_LINKED cold ≈ 3 min, others ≈ 10–30 s): prefer
  Valuation and Sensitivities runs on small demo books (≤ 1,000 policies) in tests.
- Do not run the root engine test suite. Run the agentic checks from `agentic/`:
  `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports && uv run pytest -q`.
  All must pass before you report. Tests must not call a model API or need network access.
- DuckDB extensions cannot be downloaded here (no `INSTALL fts`); use only built-in DuckDB features.
- Python 3.13+, `mypy --strict`, Pydantic v2 frozen models (`schemas.provenance.Frozen`), ruff line 100.
- Commit in logical steps with messages ending in the two trailer lines you were given. Do not push.

## 2. Ownership

| Package / folder | Owner (work package) |
|---|---|
| `schemas/`, `config.py`, this file, `pyproject.toml` deps | Foundation (orchestrator). Additive changes allowed; report them. |
| `catalog/` (existing), `semantic/` measures for new products, `scripts/reproduce_demo.py`, `docs/m0-evidence.md`, `tests/test_project.py`, capability matrix | WP1 Rebaseline |
| `catalog/assumption_registry.py`, `mcp_servers/actuarial_data/`, `analytics/crossbasis.py`, `semantic/crossbasis_map.yaml` | WP2 Data server |
| `jobs/`, `transforms/`, `catalog/artefacts.py`, `catalog/templates.py`, `semantic/aoc_groups.yaml`, `mcp_servers/valuation_engine/`, `mcp_servers/sandbox/` | WP3 Engine server |
| `mcp_servers/methodology_docs/`, `governance` corpus loaders | WP4 Docs server |
| `governance/`, `observability/` | WP5 Governance |
| `agents/` (graph, state, nodes, specialists, prompts, gateway, models), `langgraph.json` | WP6 Graph |
| `agentic/web/` (frontend), `service/static/` (its build) | WP7 Frontend |
| `service/` (wiring, FastAPI app, CLI), `evals/`, `docker/` | Integration (phase B) |

## 3. Workspace

`config.Settings.from_env()` gives every location; never hard-code paths. Home is `AVK_AGENTS_HOME`
(default `./.avk-agents`, git-ignored). Inside it: `runstore/` (RunStore + catalogue), `artefacts/`,
`templates/`, `engine-jobs/` (the `avk.api` job store), `approvals/` (the `avk.api` approval register),
`jobs.sqlite`, `ledger.duckdb`, `checkpoints.sqlite`, `docs-index.duckdb`, `keys/` (approval signing key),
`governance/`. Tests use `tmp_path` homes. `Settings.principal` is the caller (`schemas.tools.Principal`).

## 4. MCP servers

Each server package has:

- `service.py`: a plain class whose public methods are the tools. Constructor
  `(settings: Settings, principal: Principal)` plus injected collaborators. Methods are synchronous or
  `async`, take and return the schema models below, and **return `ToolError` instead of raising** for
  expected failures.
- `server.py`: `build_server(settings: Settings, principal: Principal | None = None) -> FastMCP` wrapping
  every method as a tool with `ToolAnnotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`,
  `openWorldHint=False`), and `main()` running stdio (`avk-data-mcp`, `avk-engine-mcp`, `avk-docs-mcp`).
  Server names: `actuarial-data`, `valuation-engine`, `methodology-docs`. Tool versions are recorded in
  provenance as `"<server>/<tool>@<semver>"`, starting at `1.0.0`.
- Pydantic return models give clients `structuredContent`. Lists are returned as
  `{"items": [...]}`-free plain lists of models.

### 4.1 `actuarial-data` (read-only; WP2)

| Tool | Arguments | Returns |
|---|---|---|
| `list_runs` | `product: str \| None, run_type: str \| None, valuation_date_from: date \| None, valuation_date_to: date \| None, template_id: str \| None, kind: "engine_run"\|"saved_reference"\|None, limit: int = 50` | `list[RunRef \| SavedRunRef]` |
| `describe_run` | `run_id` | `RunDescription` |
| `list_measures` | `product: str \| None` | `list[dict]` (key, product, table, column, unit, sign, step, doc, description) |
| `get_measure` | `run_id, measure, group_by: list[str] = [], filters: dict[str,str] = {}, case: str = "Base", scenario: str \| None = None, step: int \| None = None` | `list[EvidenceItem]` |
| `compare_runs` | `run_a, run_b, measures: list[str], group_by: list[str] = []` | `ComparisonResult` |
| `get_rollforward` | `run_id, balance, group_by: list[str] = ["Product"]` | `Waterfall` |
| `check_identity` | `run_id, measure` | `IdentityResult` |
| `attribute_movement` | `run_a, run_b, measure, dimension, top_n: int = 10, min_cell: int = 10` | `AttributionResult` |
| `list_assumption_sets` | `product: str \| None` | `list[AssumptionSetRef]` |
| `diff_assumptions` | `set_a, set_b, logical_names: list[str] \| None = None` | `AssumptionDiff` |
| `get_assumption_table` | `assumption_set_id, logical_name, filters: dict = {}, max_rows: int = 200` | `AssumptionTable` |
| `run_analytic` | `function: str, evidence_ids: list[str], params: dict = {}` | `AnalyticResult` |
| `get_evidence` | `evidence_id` | `EvidenceItem` (from the server's evidence cache) |
| `query_sql` | `sql, run_ids: list[str], purpose: str, max_rows: int = 200` | `QueryResult` |

`run_analytic` resolves `evidence_ids` from the server's evidence cache (every item it has returned,
keyed by id, persisted under `<home>/evidence-cache.duckdb`) so the graph never sends numbers to a tool.
Derived items set `provenance.function`, `provenance.parents` and `provenance.arguments`.

Run ingestion or integration should attach the registered `RunRef.template_id`
and a stable `RunRef.template_lineage` spanning comparable versions. A8 requires
the lineage to be known on both sides. Saved references carry no engine-build
or lineage claim. For Unit-Linked movement attribution, the total and components
use the seriatim step (0). The default headline reserve measure uses step 1.

`crossbasis.bridge` takes IFRS evidence followed by Solvency II evidence. The
optional `split_at` gives the number of IFRS items. The optional `labels` name
the mapped lines per input when semantic measure keys do not identify a line
(for example, `opening` and `closing` for two observations of `capital.total`).
The mapping argument, when supplied, is `"semantic/crossbasis_map.yaml"`.

WP17 (plan 9.2): the Solvency II side maps the capital movement by module. The map's `sii_keys`
name the bridge key of each capital measure (`capital.lapse` -> `life_lapse`, `capital.equity` ->
`market_equity`, `capital.diversification_ul` -> `diversification`,
`capital.operational_risk` -> `operational`, and so on); the data server applies them to
labels, and the specialist labels its inputs with them. The lines are `Life underwriting risk`
and `Market risk` (`match: any`: the sum of the product's modules present, null when none is),
`Diversification` and `Operational risk`. `crossbasis.diversification(combined, modules)` is the
combined capital less the sum of the module capitals: the engine correlates the modules (square
root of m' C m, then any diversification floor), which is not additive, so diversification is
stated as that difference. The semantic layer's derived `capital.diversification_*` measure for
a product names every module its stress set correlates. With every line present the side's
`Unexplained` is the residual of the engine's exact identity `capital.total = capital.combined +
capital.operational_risk` (a `check_identity` identity). The Q2 specialist ranks the Solvency II
lines with `attribution.rank_drivers` and checks them against the capital movement with
`identities.check_sum`, whose residual it states as unexplained (with its cause when it does not
close). The Solvency II side measure is `capital.total`, which holds no risk margin, so the
bridge has no risk-margin line.
Analytic table evidence includes a bounded preview in `AnalyticResult.tables`.
Movement attribution returns its step-matched aggregate inputs so clients can
record the delta's parent evidence. Its private drill-down evidence can be
replayed through `attribute_movement` using the recorded arguments.
The result splits the movement into amounts that add to the total:

| Field | Meaning |
|---|---|
| `contributions` | the listed groups, at most `top_n` |
| `other_attributable` | groups large enough to name that fell outside the list, with `other_groups` and `other_policies` |
| `suppressed` | the pool of groups below `min_cell`, when the list does not already show it as `other`. `suppressed_policies` is null for a book below `min_cell` |
| `unexplained` | the total less every policy's movement. It does not depend on `top_n` |

`closes` says whether `unexplained` is within the value tolerance. It is null in results recorded
before the split, whose `unexplained` also held the groups outside the list. When
`seriatim_reconciles` is false, the whole movement stays unexplained. Suppressed groups are never
named, and only a pool of at least `min_cell` policies states its size.

### 4.2 `valuation-engine` (WP3)

`describe_capabilities() -> CapabilityMatrix`, `list_templates(product) -> list[TemplateRef]`,
`validate_run_spec(spec: RunSpec) -> ValidationReport`, `estimate_cost(spec) -> CostEstimate`,
`submit_run(spec, purpose, approval_token=None) -> JobTicket`,
`submit_shock_ladder(request: ShockLadderRequest, purpose, approval_token=None) -> JobTicket`,
`submit_aoc(request: AocRequest, purpose, approval_token=None) -> JobTicket`,
`submit_cohort_rerun(spec, purpose, approval_token=None) -> JobTicket`,
`get_job(job_id) -> JobStatus`, `wait_job(job_id, timeout_s: int = 20) -> JobStatus` (≤ 25 s),
`cancel_job(job_id) -> JobStatus`, `list_jobs(limit=50) -> list[JobStatus]`, `get_run(run_id) -> RunRef`,
`get_cashflow_vectors(run_id, columns, steps: tuple[int,int] | None, scenario=None, case="Base") -> list[EvidenceItem]`,
`issue_approval(spec_sha256, decision, note) -> ApprovalRecord` (reviewer/requester per compute class;
the token is HMAC-SHA256 over `spec_sha256|user_id|role|expiry` with the key in `<home>/keys`),
`run_sandboxed_script(script, evidence_ids, purpose) -> AnalyticResult` (M2 sandbox).
Completed runs are ingested into the shared RunStore and catalogue, so `actuarial-data` sees them.
`JobTicket.state == "awaiting_approval"` when a required token is missing or does not match.
WP8: a job is visible to `get_job`, `wait_job`, `cancel_job` and `list_jobs` for reviewers and
admins, for its submitter, and for every principal whose own submission resolved to its spec (the
queue's `requests` table). A deduplicated submission therefore joins the job it names, and its
requester can follow it.

WP3 additions (all additive): `get_aoc_result(job_id) -> AocResult` and
`get_ladder_result(job_id) -> LadderResult` read a completed `submit_aoc` or `submit_shock_ladder`
job (runs per step or point, `attribution.sequential` movements, the telescoping check and the A6
reproduction verdicts). `issue_approval` also takes `requester: str | None = None` (default: the
job's submitter), the user the token is bound to. `JobTicket` carries `spec_sha256` (pass it to
`issue_approval`) and `kind`. Derived inputs are `ArtefactRef`s in `<home>/artefacts/`. Each
ingested run has `lineage.json` (template, job, role) beside its `run_ref.json`. Evidence this
server returns is cached in `<home>/engine-evidence.sqlite` for `run_sandboxed_script`. Engine
workers hold the machine-wide lock file `AVK_AGENTS_ENGINE_LOCK` (`Settings.engine_lock`) around
each run; `AVK_AGENTS_ENGINE_WORKER=0` serves `avk-engine-mcp` without its background worker.
The server also writes `run-specs/`, `job-logs/`, `quarantine/`, `demo-books/`,
`engine-build.json` and `warm-kernels.json` in the home folder.

WP12 additions (all additive): `TemplateRef` carries `counterfactual_of` (the template id a
reviewer-registered counterfactual variant switches one mechanism off in) and `switches_off`
(its plan 9.3 mechanism id, such as `N3`); `TemplateRegistry.register_run_file` takes both
together, and a variant never has an official source run. The worker appends the kernel cache
state of each run it starts (`hit`, `miss` or `unknown`) to `job-logs/kernel-cache.jsonl`.

### 4.3 `methodology-docs` (read-only; WP4)

`search_methodology(query, scope=["engine","product"], product=None, commit=None, k=8) -> list[Passage]`,
`get_section(doc_id, anchor, commit=None) -> Passage`, `get_passage(passage_id) -> Passage`,
`explain_formula(product, column, basis=None, depth=2) -> FormulaLineage`,
`get_output_column(column) -> ColumnReference`, `get_run_settings_explained(run_id) -> list[SettingExplanation]`,
`get_regulatory_reference(regime, citation) -> Passage` (ToolError `not_found` unless the licensed
corpus at `Settings.regulatory_corpus` has it), `get_governance_record(subject, as_of) -> list[GovernanceRecord]`.
`get_run_settings_explained` reads the run's `run_record.json` from the RunStore (read-only).

### 4.4 Streamable HTTP and OAuth 2.1 (WP19, plan §§6.0, 12 and 15)

**Transport.** `avk-data-mcp`, `avk-engine-mcp` and `avk-docs-mcp` (and `avk-agents mcp <server>`)
accept `--transport stdio|http`, `--host` (default `127.0.0.1`), `--port` (default 8771 data,
8772 engine, 8773 docs) and `--path` (default `/mcp`). Stdio stays the default and is unchanged:
one fixed principal from the environment. Over HTTP each server is its own deployment serving
stateless Streamable HTTP with JSON responses, and the principal comes from the bearer token of
each request. The engine deployment also runs the job worker unless `AVK_AGENTS_ENGINE_WORKER=0`.

**Token checks** (`mcp_servers/http.py`). Every request except the metadata and `GET /health`
needs `Authorization: Bearer <JWT>`. The server, an OAuth 2.1 resource server, verifies an RS256
signature against `AVK_AGENTS_AUTH_JWKS` (a JWKS URL or a local JWKS file), the issuer
(`AVK_AGENTS_AUTH_ISSUER`), its own audience (`AVK_AGENTS_AUTH_AUDIENCE_<DATA|ENGINE|DOCS>`)
and the expiry, which must be present (`nbf` is honoured). It strips the header before the MCP
layer sees the request, so no token reaches a tool, a log or a trace.

**Claims to principal.** `sub` becomes `Principal.user_id`; the `role`, `products` and
`legal_entities` claims (names configurable: `AVK_AGENTS_AUTH_ROLE_CLAIM`,
`AVK_AGENTS_AUTH_PRODUCTS_CLAIM`, `AVK_AGENTS_AUTH_LEGAL_ENTITIES_CLAIM`) must all be present.
An entitlement claim is an array of allowed values, and an explicit JSON `null` grants every
value; a missing claim, a non-array or an unknown role is an invalid token, so a missing
entitlement never grants access. Each principal gets its own service instance (cached per
principal), so one request never reads through another principal's service; G-9 filtering and
approval binding (§5.2) therefore hold per request. Two rules apply over HTTP only, where the
principal comes from a token rather than the workspace owner: jobs are also filtered by product
(a reviewer sees every job of their products), and a caller restricted to legal entities gets no
whole-run result (runs, jobs, template source runs, assumption sets, run-less evidence) and
cannot submit runs, because runs carry no legal-entity coverage yet. Documentation passages
still apply legal entities as in §4.3.

**Scopes.** One table, `mcp_servers/scopes.py` `TOOL_ACCESS`, drives the 403 checks, the
metadata, the development issuer's grants and the agent's token requests; the table below is
`access_table()` (a test keeps it in step). A grant needs both the scope in the token and the
caller's role. A requester confirming their own request rides on `avk:compute`; the engine then
applies §5.2 itself (a requester approves only their own requests, and only those that need no
reviewer).

<!-- scope-table:start -->
| Server | Tools | Needs |
|---|---|---|
| data | `list_runs`, `describe_run`, `list_measures`, `get_measure`, `compare_runs`, `get_rollforward`, `check_identity`, `attribute_movement`, `list_assumption_sets`, `diff_assumptions`, `get_assumption_table`, `run_analytic`, `get_evidence`, `query_sql` | `avk:read` with any role |
| engine | `describe_capabilities`, `validate_run_spec`, `list_templates`, `list_jobs`, `get_cashflow_vectors`, `estimate_cost`, `get_job`, `wait_job`, `get_run`, `get_aoc_result`, `get_ladder_result`, `get_decision`, `get_run_standing`, `run_sandboxed_script` | `avk:read` with any role |
| engine | `submit_run`, `submit_shock_ladder`, `submit_aoc`, `submit_cohort_rerun`, `cancel_job` | `avk:compute` with requester, reviewer, admin |
| engine | `issue_approval` | `avk:approve` with reviewer, admin; or `avk:compute` with requester (own requests that need only requester approval) |
| engine | `revoke_decision` | `avk:approve` with reviewer, admin |
| docs | `search_methodology`, `get_run_settings_explained`, `get_governance_record`, `get_section`, `get_passage`, `explain_formula`, `get_output_column`, `get_regulatory_reference` | `avk:read` with any role |
<!-- scope-table:end -->

**Errors.**

| Case | Answer |
|---|---|
| No `Authorization` header | 401, `WWW-Authenticate: Bearer resource_metadata="<metadata URL>"` |
| Malformed, expired, wrong issuer or audience, bad signature, missing claim | 401 with `error="invalid_token"` added |
| `tools/call` without a grant of the table | 403 `{"error": "insufficient_scope"}`, the challenge naming `scope="<needed>"` |
| Authorised call | the tool's normal result or `ToolError` |

**Protected-resource metadata** (RFC 9728) is public at `/.well-known/oauth-protected-resource`
and at the resource-path form (`/.well-known/oauth-protected-resource/mcp`): `resource` (the
public URL: `AVK_AGENTS_AUTH_RESOURCE_<SERVER>`, else the agent URL, else the bind address),
`authorization_servers` (the issuer), `scopes_supported` (the server's scopes in the table) and
`bearer_methods_supported: ["header"]`.

**Agent side** (`service/wiring.py`, `service/mcp_tokens.py`). `Wiring` reaches each server with
an `AVK_AGENTS_MCP_<DATA|ENGINE|DOCS>_URL` over Streamable HTTP; the others stay in process or on
stdio, and the service starts no local worker when the engine is remote. Tokens come from the
client-credentials grant against `AVK_AGENTS_MCP_TOKEN_ENDPOINT`, with one client per subject in
`AVK_AGENTS_MCP_CLIENT_CREDENTIALS_FILE` (`{user: {"client_id", "client_secret"}}`) and a
`resource` parameter per server, or, in development only, from `AVK_AGENTS_MCP_TOKEN_FILE`
(`{user: {"data"|"engine"|"docs": token}}`). The gateway keeps one connection per principal:
each call carries a token for the thread's requester, and `issue_approval` one for the reviewer
who decided the card. Before forwarding a token the agent checks that it names that principal
and grants no wider entitlements. A refusal fails one call and keeps the connection: 403 becomes
`ToolError(not_entitled)`, no credential for the principal `not_entitled`, a rejected token
`unavailable` (retryable), and a dropped connection `unavailable` (retryable) and is reopened
on the next call. Tokens are never logged, traced, rendered or put in a `ToolError`;
credentials appear only as set or not set.

**Development issuer.** `avk-agents dev-issuer` (development only; refused unless
`AVK_AGENTS_ENV` is unset or `dev`) keeps a signing key and one client per demo user under
`AVK_AGENTS_HOME/dev-issuer/`, writes `jwks.json`, and either writes five-minute tokens for the
demo users (`tokens.json`, or `AVK_AGENTS_MCP_TOKEN_FILE`) or, with `--serve` (port 8774), serves
`/jwks.json`, `/token` (client credentials, HTTP Basic, `resource` and `scope` checked against
the table) and `/.well-known/oauth-authorization-server`.

## 5. Graph runtime (WP6)

The graph never imports servers. It receives an `AgentRuntime` (defined in `agents/runtime.py`) through
LangGraph's runtime context:

```python
class ToolGateway(Protocol):  # agents/gateway.py
    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any: ...
    def list_tools(self, server: str) -> list[str]: ...


# Raises ToolCallFailed(ToolError) for a ToolError result. Implementations: FastMCPGateway (fastmcp
# Client per server; in-memory transport for a FastMCP instance handed over by the service wiring, or a
# stdio command) and test fakes. Every call passes through the tool-result guard (truncation, data
# fencing of passages, evidence stamping into the ledger, call budget, event emission).


@dataclass
class AgentRuntime:
    gateway: ToolGateway
    ledger: EvidenceLedger  # governance.ledger protocol
    models: ModelFactory  # agents/models.py: tier -> chat model, or offline
    events: EventSink  # callable(ThreadEvent-like dict); the service streams these
    verifier: Verifier  # governance.audit protocol, implemented over the gateway
    settings: Settings
```

`ModelFactory` maps tiers (`strong`, `mid`, `small`) to `langchain_anthropic.ChatAnthropic` when
`Settings.model_provider == "anthropic"`, and to the **offline deterministic mode** otherwise: rule-based
intake, template planner and template synthesiser that cover the three walkthrough questions (§9) and
their variants. The offline mode is a first-class path (tests, evals, demos without a key), not a stub.

Interrupts use `interrupt()` with payloads shaped as `schemas.service.PendingInterrupt.payload`, and
resume with `Command(resume={"decision": ..., "value": ..., "note": ...})`. Checkpointer: `SqliteSaver`
(`AsyncSqliteSaver`) at `Settings.checkpoints_db`. Entry point: `agents.graph:build_graph(checkpointer=None)`.

### 5.1 Runtime as built (WP6)

`AgentRuntime` (`agents/runtime.py`) also carries, with defaults: `auditor = governance.audit.audit`,
`renderer = governance.render.render`, `recorder = governance.answer_record.build_answer_record`,
`verifier = None` (the runtime then builds `agents.verifier.GatewayVerifier` over its gateway),
`semantic`, `capabilities`, `budget: Budget` (tool calls, model seconds, retries per task), `clock`,
`poll_seconds`, `long_job_seconds`, `max_audit_replans` (two) and `render_precision`. Tests replace any
of them. `GatewayVerifier` refetches or recomputes an item by issuing again the guarded call that first
produced it (`AnalysisState.evidence_origins`: evidence ID to `{server, tool, arguments}`, first
producer wins), then finds the same claim in the fresh result by run IDs, label, measure, basis, step,
filters, unit, sign convention and shape. `run_ref` asks `valuation-engine/get_run`, then
`actuarial-data/list_runs(kind="saved_reference")`. `passage` asks `methodology-docs/get_passage`.

### 5.2 Approval digest

An approval binds to `spec_sha256 = sha256_hex(canonical_json({"tool": tool, "request": request}))`
(`schemas.provenance`), where `tool` is the submit tool's name (`submit_aoc`, `submit_shock_ladder`,
`submit_run`, `submit_cohort_rerun`) and `request` is its `request` argument, or its `spec` argument
for `submit_run` and `submit_cohort_rerun`, as JSON. The graph first submits without a token (the engine
parks the job as `awaiting_approval` with its estimate), shows the approval card, then calls
`issue_approval(spec_sha256, "approve", note)` and submits again with the token. An edited request is
estimated and shown again before it is approved, so a token never covers a request nobody saw.

Server side (WP3): `valuation-engine` computes the same digest (`jobs.approvals.request_digest`)
for every submission, returns it as `JobTicket.spec_sha256`, and records which job it resolved
to. `issue_approval` accepts that digest (or a job spec hash) and returns
`schemas.plan.ApprovalRecord` with `approval_token`. The token itself binds the *resolved* job
spec hash (every run's input digests and the engine build; plan 6.1, `submit_run`), the
requester, the approver's role and an expiry. So a token for a request stops working if the
request resolves to a different computation before it is used (another engine build); the new
job waits for approval with a fresh estimate, and the graph sees `awaiting_approval` again. The
server's principal approves: a requester approves only their own `standard` jobs; `heavy` jobs
and parameter overrides need a reviewer principal calling `issue_approval`.

### 5.2.1 Decision receipts

Every decision leaves a `schemas.decisions.DecisionReceipt`: who decided, who asked, the role, the
time, the expiry, the exact subject, a digest and a signature made with the workspace key. There
are three permissions, and none implies another:

| Permission | Subject | Who grants it |
|---|---|---|
| `compute` | the resolved job spec | whoever may approve that compute class |
| `basis` | the same job spec, linked to the compute decision | a reviewer or an admin |
| `release` | one audited render of one thread (`AuditReport.render_sha256`) | a reviewer or an admin |

`jobs.decisions.DecisionBook` stores receipts in the queue's database and only appends. A
revocation is a new receipt linked to the one it withdraws. `DecisionBook.check` refuses a
receipt that is missing, changed, expired, revoked, made without the required role or made about
something else. It also refuses when another receipt about the same subject was changed. The
clocks of the service and the workers may differ by up to 60 seconds. Expiry gets no such allowance.

- `issue_approval` grants `compute`. It also grants `basis` when the request changes parameters,
  or when a reviewer passes `designate_official=True` for an unmodified template. Only the second
  makes the run official, and its receipt says so with `designated: true`. The returned
  `ApprovalRecord` carries the receipts. A rejection is recorded too and issues no token.
- The worker checks the decisions a job was queued under again before each run. It cancels the job
  if one was revoked or changed, and starts no engine process.
- Each derived artefact keeps the receipts that cover it in `decisions/<decision_id>.json`.
  `ArtefactRef.basis_approved` states what was decided when the artefact was approved. A later
  revocation is only in the decision book.
- `get_run_standing(run_ids)` returns a `RunStanding` per run: `official` (a reviewer
  designated it and the decision still holds), `research` (an agent job made it) or `unrecorded` (stored before receipts
  existed, or ingested without a job), with the ids of the decisions about it that were withdrawn.
  `list_templates` gives a `source_run_id` only for official and unrecorded runs. The graph never
  picks a research run by itself. A person may select one, and the answer then says so.
- `get_decision(decision_id)` returns a `DecisionView`: the receipt, its revocations and why it no
  longer holds, if it does not. `revoke_decision(decision_id, note)` needs a reviewer or an admin.
- The service signs the `release` receipt when a person decides a `release_answer` card and passes
  its id to the graph. Before the renderer records the answer, it checks that the receipt covers
  this thread and this audited render, and that no decision about a cited run was withdrawn since
  the review. If either check fails, the thread ends without an answer and states the reason.
- `AnswerRecord.approvals` carry the receipts. `extra["run_standing"]` maps each cited run to its
  standing; a run the engine cannot vouch for is left out. An answer tagged `external` or
  `regulatory` names the cited runs that are not official, on the card and as a caveat.

Records, artefacts and databases from before receipts still load. They have no receipts, and their
runs are `unrecorded`.

### 5.3 Interrupt kinds

The interrupt kinds are `clarify_scope`, `approve_compute`, `approve_override`, `release_answer` and
`job_running`. `job_running` tells the requester that a job estimated above `long_job_seconds` moved
the thread to `awaiting_human`. Any resume polls the job again. A language-model specialist's
`HumanInTheLoopMiddleware` raises its own value (`action_requests`, `review_configs`).
`agents.interrupts.pending_from` shows it as `approve_compute` with
`payload.source = "specialist"`, and `resume_for` turns a service decision into its
`{"decisions": [...]}` resume value. Resume values for graph interrupts are
`{"decision", "value", "note", "user"}`. An edit of compute carries `value = {"request": <edited>}`.
A named clarification choice appears in the answer's interpretation.

### 5.4 Evidence conventions for analytic results

`run_analytic` items are derived: `provenance.parents` lists the input evidence IDs in order and
`provenance.arguments` holds the function's other arguments. A derived item keeps its inputs' `measure`
when every input has the same measure. The labels a function puts in `filters` (a selector-style
`step`, `driver`, `stress` and so on) are shown below; specialists look items up by these labels and
the audit reads them.

| Function | Item filters |
|---|---|
| `attribution.sequential` | `{"step": <name>}` per step, `{"step": "Total"}`, `{"step": "Unexplained", "telescopes": "true"/"false"}` |
| `attribution.rank_drivers` | `{"driver", "rank", "material", "tied", "primary"}`; share items `{"driver", "component": "share"}` |
| `identities.check_sum` | the residual `{"component": "residual", "holds": "true"/"false"}` |
| directional shocks | `{"stress": "down"/"up"}` |
| `floors.bite`, kink | no filters |
| roll-forward waterfall steps | `{"step": <name>}` |
| `attribute_movement` contributions | `{<dimension>: <key>, "status": ...}` |
| `crossbasis.bridge` | `{"step": <line>, "basis": "ifrs"/"sii"}` per line, with each basis's own `Unexplained` line |
| `crossbasis.diversification` | no filters; named by the product's `capital.diversification_*` measure when its inputs are that measure's inputs |

As built in WP8, the data server writes these labels itself (`analytic_runner._labels`):

- a labelled row comes before the unlabelled ones;
- `attribution.sequential` takes `params.labels`, one name per input: the first input, then one per step;
- the primary row of `floors.bite` is the bite and of a kink the shock;
- a derived item keeps the selectors that every input shares (`_shared_filters`);
- its measure is the semantic derived measure where one is registered (for example
  `ul.gf_reserve_floor_bite`), else the shared input measure, else the function name;
- `ratios.book_ratio` takes `params.numerators`, the number of leading items that form the numerator;
  its unit is `fraction` when every input has the same unit.
- `sensitivity.effective_duration` returns a signed scalar with unit `duration`. Its default display
  uses the `number` format at the configured precision.

A finding cites only items whose filters are selectors. On a derived item, A9 reads the annotation
labels `component`, `holds`, `telescopes`, `driver`, `material`, `tied` and `primary` as row names,
not as groupings that need a cell size. A derived item counts as grouped only when one of its inputs
is grouped, so a non-closing residual can be cited (WP8 seam 2). A chain or
ladder reproduces its official run when `compare_runs` reports parity `identical` (proof `bitwise`)
or `within_tolerance`. An identity endpoint (the chain's run is the official run) counts as `bitwise`.

### 5.5 Audit facts

The tool-result guard derives facts from validated results only. They accumulate in
`AnalysisState.audit_facts` (reducer `agents.facts.merge_facts`), and the audit gate builds the
`AuditScope` from them with `agents.facts.audit_scope` (§6, WP5 runtime inputs).

| Source | Fact |
|---|---|
| `compare_runs` with `comparable = true` | one template lineage for both runs (A8) |
| `attribute_movement` | `cell_sizes` by contribution ID and for the other and suppressed subtotals (A9), `variant_names` (A1) |
| `get_rollforward` | closure proof over the step IDs (A7) |
| completed `JobStatus` | `allowed_run_ids` (A2) |
| `identities.check_sum` | closure proof keyed by the residual and the total (A7) |
| `attribution.sequential` | closure proof with the `Unexplained` residual (A7), `aoc_step_names` (A1) |
| `attribution.rank_drivers` | `driver_ranks` by the ranked parent ID; tied drivers get none (A5) |
| a specialist's chain or ladder | `chains["<kind>:<product>"] = {kind, runs, officials, proofs}` from its `compare_runs` reproductions (A6) and one lineage for the chain and its official runs (A8) |

| `crossbasis.bridge` with an `Unexplained` row for both `ifrs` and `sii` | `cross_basis_pairs` for the runs the bridge reconciles (A8) |
| a reviewer-approved counterfactual (`approve_override`) | `counterfactual_run_ids`: declared runs outside the audited ladder (A6) |
| the AoC chain's sequential attribution | `aoc_bridges[product] = {run_id, measure, opening, steps, closing, residual, runs}` as ledger IDs; the renderer shows it as `extra.aoc_waterfall` (§7) |

**Every cited chain is audited (WP17; replaces WP8 seam 4).** `Work.fact(chain(kind, runs,
officials, proofs, product=...))` keys a chain `<kind>:<product>`, so an AoC chain, a shock ladder
and the chains of several products are all kept. `scope_fields` puts every chain whose runs the
draft cites into `AuditScope.chains` (`ChainScope`: `kind`, `run_ids` in execution order,
`officials`, `reproduction_pairs`, `reproduction`), AoC chains first; a chain that no cited item
uses is left out. A6 checks each chain on its own (provenance, endpoints and proof verdicts), and a
failure in any of them blocks. A cited run with a parent must belong to an audited chain unless it
is a declared counterfactual run, and a cited sequential attribution needs an audited AoC chain.
The single-chain fields (`reproduction_kind`, `chain_run_ids`, `reproduction_pairs`,
`reproduction`) repeat the first chain for older readers; when `chains` is empty, A6 reads them
as before. The planted gate cases `second chain reproduction failed`, `second chain official run
differs` and `second chain not audited` block at A6 beside the clean control `clean two chains`.

Runs of different run types share a claim only through `cross_basis_pairs`. The Q2 mechanisms
recipe reconciles each basis with `crossbasis.bridge`, and each side keeps its own unexplained line.
A bridge with both residual rows is the only source of these pairs (WP8 seam 3).

The scope records each chosen run's engine commit (`Scope.commits`). A specialist's methodology
searches are pinned to the one commit of its product's runs (`Work.docs_commit`), so A10 still holds
after later repository commits. Answers whose cited runs come from different engine commits fail A10.
That is a known limit.

The counterfactual runs of Q3 are children of the ladder's base point, as the engine plans them.
A6 excludes declared `counterfactual_run_ids` from chain provenance and rejects one that stands in
the chain.

**UNIT_LINKED market-consistent reserve (WP8 seam 5, kept).** The semantic layer has no
market-consistent reserve measure for UNIT_LINKED. The `MCEV_BEL_MC` columns are AoC groupings, not a
registered measure. A question about that variant therefore ends `insufficient_evidence` with the
reason, and no measure is improvised.

### 5.6 Offline fixtures

`agents/fixtures/world.py` is an invented unit-linked book that answers every tool the offline recipes
call (`WorldGateway`). `q1_movement.json`, `q2_cross_basis.json` and `q3_asymmetry.json` are recorded
from it, with one call per line: `{name, description, calls: [{server, tool, arguments, responses}]}`.
`FakeGateway` replays the calls, repeating the last response when one is asked for again. Regenerate
them with `uv run python -m tests.agents.support` from `agentic/`; a test fails when they are out of
date.

## 6. Governance (WP5)

- `governance/ledger.py`: `EvidenceLedger` protocol (`record(thread_id, items)`, `get(thread_id, id)`,
  `items(thread_id)`, `record_passages(thread_id, passages)`, `passages(thread_id)`,
  `record_answer(AnswerRecord)`, `answers(thread_id=None)`, `record_event(thread_id, event)`,
  `events(thread_id, after_seq=0)`), plus `InMemoryLedger`. `governance/ledger_store.py`:
  `DuckDBLedger(path)`, append-only (no UPDATE/DELETE paths; hash chain over rows; `verify_chain()`).
- `governance/audit.py`: checks A1–A10 as pure functions plus `async def audit(draft, findings,
  evidence, passages, verifier, scope, attempt) -> AuditReport`. `Verifier` protocol:
  `refetch(item) -> EvidenceItem | ToolError` (A3), `recompute(item, parents) -> EvidenceItem | ToolError`
  (A4), `run_ref(run_id) -> RunRef | SavedRunRef | None` (A3, A8), `passage(passage_id) -> Passage | None`
  (A10). Placeholder grammar: `{{E:ev_<12 hex>|<fmt>}}` with fmt in `money`, `money_k`, `money_m`,
  `pct`, `bp`, `ratio`, `count`, `raw`, `number`; citations `[[C:ps_<12 hex>]]`.
  Any format accepts the optional `:abs` suffix to display the magnitude. Use it only after a
  direction word that describes the figure in the same clause, as in
  `fell by {{E:ev_0123456789ab|money:abs}}`. A1 recognises the suffixed token. A5 checks the base
  format against the unit, matches the direction word to the nearest movement figure, and checks
  the word against the stored signed evidence.
- `governance/render.py`: one formatter per unit, `render(draft, evidence, passages) -> (markdown,
  appendix rows)`. Display rounding represents zero without a sign. `number` formats a `duration`
  as a plain signed number. `governance/answer_record.py`: builds `AnswerRecord`. `redaction.py`,
  `pseudonymise.py` (HMAC pseudonyms for policy numbers in messages), `observability/tracing.py`
  (OpenTelemetry, off unless `AVK_AGENTS_TRACING=otlp|console`, with a redacting span processor).

### WP5 runtime inputs

- Ledger evidence and passage listings are mappings keyed by ID. Answer and event listings are
  tuples in append order. Record events with a thread-matched ThreadEvent and a positive, increasing
  sequence. Retrying the same record is idempotent. Evidence computation time and passage search
  score do not participate in collision checks. Pass the optional node and agent keywords to
  record the first producer for a thread's evidence ID. Row hashes include both fields. A trusted
  external head would be needed to detect truncation to a valid prefix or full chain resealing.
- The evidence and passage mappings passed to audit are snapshots of the current thread's ledger.
  The Verifier can use synchronous or asynchronous methods. Refetch must read current source bytes
  and re-execute the original query, with table result parity verified by the tool when the value
  is represented by a table reference. Recompute receives a mapping of parent IDs to evidence.
  For source-derived catalogue measures emitted before parent recording, replay measure resolution
  against the same run, product, case and folder through the registered semantic recipe. Check the
  source-file bytes before replay. New run_analytic results should carry their parents and arguments.
- Supply AuditScope, or add its fields to the existing scope mapping, from trusted tool results.
  Set driver_ranks by evidence ID from the ranking result, leaving tied drivers without a unique
  rank-one assertion. Supply template_lineages by run ID, cell_sizes by evidence ID, and
  grouped_evidence_ids for grouped outputs where filters do not identify the grouping.
  Set ifrs_pp_compatible_builds only for builds verified to contain the IFRS 17 aggregate fix.
  Evidence run IDs must be included in the scope roles or an explicit allowed_run_ids set. Supply
  run_document_commits from a known wheel or saved-bundle revision when the RunRef cannot provide it.
  Set model_change_pairs from registered model-change steps and cross_basis_pairs from the
  verified bridge when two different run types use compatible inputs and lineage.
- For an agent-built chain, set reproduction_kind to aoc or shock, provide the required
  (candidate run ID, official run ID) reproduction_pairs, and attach the corresponding parity
  verdicts as reproduction proofs. Set chain_run_ids in execution order and use official_opening
  and official_closing roles for an AoC chain or official_base for a shock ladder. AoC requires
  both endpoints and a shock ladder requires its base. Attach closure proofs by the evidence ID
  used for each checked identity or waterfall.
  A non-closing result requires a residual ID and an explicit unexplained disclosure with that
  placeholder in the draft. Supply variant_names and aoc_step_names from registered names for
  additional numeral-lint exceptions.
- The optional critic receives the draft and returns Critique containing caveats. The graph may
  bind context into the callable. Render returns (markdown, ordered citation sources, appendix
  rows), with first-use citation numbers in markdown. Pass precision for money, and optional runs
  and templates mappings to populate the appendix's run metadata. For release, build_answer_record
  takes the draft, evidence, passages and audit report, verifies the audited snapshot, and renders
  it with the report's caveats. The answer record retains the audited draft. At release use the
  release decision time as created_at when replay or retry must preserve the answer ID.
- configure_tracing returns an opt-in SDK provider for service wiring. OTLP sends trace batches
  over HTTP JSON to OTEL_EXPORTER_OTLP_TRACES_ENDPOINT, or appends /v1/traces to
  OTEL_EXPORTER_OTLP_ENDPOINT. Local integration tests can inject an in-memory exporter.

## 7. Service API (integration; consumed by WP7)

FastAPI app `service.app:create_app(settings, *, transport, worker, static, tools, models, start_threads)`, run with
`avk-agents serve` on `127.0.0.1:8770`. Development identity comes from headers `X-AVK-User` and
`X-AVK-Role` (default `Settings.principal`). Models are in `schemas/service.py`.
The same endpoints answer under `/api/agents/...` (`service/identity.py`) for the pages of the Studio.
There the headers count for nothing: `POST /api/agents/identity` `{user, role}` names the person of
this browser, `GET` returns them, and the server acts for that person in every other request. A
browser that names nobody, or sends nothing for 30 minutes, is `Settings.principal`.
`scripts/export_openapi.py` writes `docs/openapi.json`, and `--check` fails when the file is stale.

| Method and path | Body / query | Returns |
|---|---|---|
| `GET /api/info` | | `ServiceInfo` |
| `GET /api/tuning` | | `TuningView` |
| `GET /api/threads` | | `list[ThreadSummary]` |
| `POST /api/threads` | `AskRequest` | `ThreadSummary` (graph runs in the background) |
| `GET /api/threads/{id}` | | `ThreadView` |
| `GET /api/threads/{id}/events` | `after: int = 0`; `Accept: text/event-stream` streams, else JSON list | `ThreadEvent`s |
| `POST /api/threads/{id}/resume` | `ResumeRequest` | `ThreadSummary` |
| `GET /api/interrupts` | | `list[PendingInterrupt]` (approvals inbox) |
| `GET /api/answers`, `GET /api/answers/{answer_id}` | | `AnswerRecord`s |
| `GET /api/decisions/{decision_id}` | | `DecisionView` (a release, or an engine decision through `get_decision`) |
| `POST /api/decisions/{decision_id}/revoke` | `RevokeRequest` | the revocation's `DecisionReceipt` (reviewer or admin) |
| `GET /api/evidence/{evidence_id}` | optional `thread_id` | `{item: EvidenceItem, appendix: EvidenceAppendixRow}` |
| `GET /api/runs`, `GET /api/runs/{run_id}` | `list_runs` filters | `RunRef \| SavedRunRef` list, `RunDescription` |
| `GET /api/runs/{run_id}/measures/{measure}` | `group_by`, `case` | `list[EvidenceItem]` |
| `GET /api/runs/{run_id}/rollforward` | `balance=csm` | `Waterfall` |
| `POST /api/compare` | `{run_a, run_b, measures, group_by}` | `ComparisonResult` |
| `GET /api/measures` | `product` | measure catalogue |
| `GET /api/views/bases` | `product, run_a, run_b` | `BasesView` with registry rows and four evidence cells per row; `per_policy` marks book ratios per policy, which stay off the shared-scale headline chart |
| `GET /api/views/ladders` | `product` | `LaddersView` with recorded cases, shock points, and paired analytics by measure |
| `GET /api/views/movement` | `product, run_a, run_b` | `MovementView` with ordered evidence steps and residual evidence by basis |
| `GET /api/capabilities` | | `CapabilityMatrix` |
| `GET /api/jobs` | | `list[JobView]` |
| `GET /api/docs/search` | `q, scope, product` | `list[Passage]` |
| `GET /` | | the built frontend (`service/static/index.html`) |

Who sees the figures of a thread:

- While a question runs, the thread shows its scope, plan and jobs. Events name their step, without
  arguments, evidence or amounts.
- While an answer waits for release, a reviewer sees the draft, the audit and the evidence, as long as
  every run behind them is still readable and unchanged. Everyone else sees that a release is pending.
- A finished answer is a fixed record. It is shown, with the evidence it cites, while both the reader
  and the person who asked may still read every run it rests on. This also covers earlier answers of
  the thread and answers copied from another workspace.
- A withheld answer gives a general reason. It does not say which run is missing or whether it exists.
- `RunSelection` accepts `opening_fingerprint` and `closing_fingerprint`. If a run no longer matches,
  the question is refused with status 409.

As built (WP8):

**Tuning (WP13; plan §§8, 12, 14, 15).** `GET /api/tuning` returns a frozen, ordered
`TuningView` from `schemas/tuning.py`. Each group contains items with `name`, `value`,
`source`, `affects` and `plan_section`. A value is a JSON scalar or an ordered array of
scalars. Sources name environment variables, settings fields, module symbols, or paths
relative to `agentic/`. A source ending in `#symbol` points to the named definition in the
file. Credentials are reported as `set` or `not set`. The endpoint reads settings and source
metadata without calling an engine, model or MCP tool.

**Wiring** (`service/wiring.py`). The three servers run in process, or over stdio with
`transport="stdio"`. There is one FastMCP gateway per principal: tools run as the thread's owner,
and `issue_approval` runs as the deciding reviewer. Wiring also holds the `DuckDBLedger`, the SQLite
checkpointer (`<home>/checkpoints.sqlite`) and the engine worker. `tools` replaces the servers with
any `ToolGateway`, wrapped in `StaticGateway` (the tests serve the fake world this way). `models`
replaces the model factory.

**Threads** (`service/threads.py`).
- Each question runs in a background task.
- Thread records are kept in `<home>/threads.sqlite`. Events go to the ledger, and the stream
  replays them from `after` before it goes live.
- A follow-up question on a finished thread starts a new turn on a new checkpoint key
  (`<thread_id>:<turn>`).
- `AskRequest.selection` names the two valuations to compare (`RunSelection`). The service checks
  them before it accepts the question, as the requester: both exist and are visible, are completed
  official valuations of the product, and are in date order. The thread keeps the checked pair
  as a `BoundSelection`, with a digest over both runs' identities.
  - Without a selection, a question that names exactly two run ids selects them. A follow-up keeps
    its own thread's pair. Nothing carries over from another thread or workspace.
  - Otherwise the graph uses the only eligible pair, or the latest pair when the question asks for
    it and only one fits. When several fit, a `clarify_scope` card asks which to use.
  - The pair is checked again when the graph resolves the scope and before the answer is released.
    If a run changed or is no longer available, the answer is withheld with its figures.
  - The answer records the pair in `extra["selection"]`: product, run ids by role, dates, digest
    and source (`request`, `thread`, `question`, `clarified` or `latest`). Product and digest are
    null when the latest pairs of several products were used. A chosen pair covers one product, and
    the answer says which products it leaves out.
  - Errors: 403 for a product outside the caller's access, 404 for a run that is missing or not
    visible, 409 for another workspace or a pair that no longer verifies, 422 for a pair that
    cannot be compared.
- After a restart, threads that were running resume from their checkpoints.
- Who may decide depends on the card's `required_role`:
  - a `reviewer` card (an override, a release, heavy compute) needs a reviewer or admin;
  - a `requester` card needs the thread's owner, a reviewer or an admin;
  - a viewer can neither ask nor decide.
- Errors:
  - a stale card or a running thread gives 409;
  - a decision the card does not allow gives 422;
  - tool errors map to HTTP status by code (`not_found` 404, `invalid_argument` 422,
    `not_entitled` 403, `guardrail` 429, `unavailable` 503).

**Approval tokens** are bearer credentials for compute. They never appear in thread events, where
the gateway logs them as `[REDACTED]`, or in a served `ThreadView`, where the approvals carry no
token.

**Released answers.** An answer built on an AoC chain carries `extra.aoc_waterfall`, a `Waterfall`
of the stored ledger items. Its steps are the opening run's value, each step's movement and the
closing run's value. `closes` comes from the sequential attribution's `telescopes` label.

**Results explorer (WP10).** The read-only views in `service/explorer.py` use catalogue tools as the
caller. Omitting `thread_id` on the evidence route resolves catalogue and analytics evidence through
`actuarial-data/get_evidence`, which checks access to all of its run IDs. Supplying `thread_id`
continues to resolve the thread ledger.

- Bases accepts two completed single-product valuations. Capital and IFRS runs are matched by
  valuation date and template where available. Ambiguous reporting runs are left unavailable.
  An IFRS CSM roll-forward can supply the opening CSM
  when the stored opening date matches. Changes and percentage changes carry their own evidence.
  A null cell means unavailable, including an undefined percentage when the opening amount is zero.
- Ladders reads completed stored ladder runs and native Sensitivities cases. The exact shock size
  comes from the completed job manifest and is signed relative to the neutral case. If the manifest
  is unavailable, the scenario is identified by its catalogue label and has a null shock size.
  Changes use the base and shocked observations as evidence parents. Ratios and convexities use
  eligible equal and opposite pairs. Duration is reported for interest shocks.
- Movement resolves the chain step order from completed AoC job results and reads the registered
  measures through actuarial-data. A closing IFRS roll-forward is included if its opening date
  matches. The analytics tool issues residual evidence independently of the movement steps.
- View endpoints read stored runs and may cache evidence. They submit no jobs and start no threads.

## 8. Frontend (WP7)

`agentic/web/`: Vite + React 18 + TypeScript + Tailwind 4, pinned to the same versions as `studio/`.
The build goes to `src/avk_agents/service/static/` and is committed, as the studio's is. The dev server
proxies `/api` to `127.0.0.1:8770`. TypeScript types mirror `schemas/service.py`, `schemas/plan.py`,
`schemas/provenance.py` and `schemas/tools.py`. A mock API (fixtures recorded from the offline graph on
the demo book) lets the app run with no backend (`VITE_MOCK=1`), which is also how the static
showcase artefact is built.

The fixtures are kept compressed in `web/src/mocks/recordings/` and unpacked into
`web/src/mocks/fixtures/`, which git ignores, by the npm scripts and the Vite and Playwright
configurations. They are recorded by `web/scripts/record_fixtures.py`, which calls the HTTP API of the
service in process on the demo workspace. Its `--check` validates them against the wire schemas
and checks their internal consistency. Every thread, run, value, waterfall, comparison, job and
passage in them is a recorded response, with these exceptions, all listed under `recorded` in
`threads.json` and `catalogue.json`:
- thread ids are replaced by stable slugs;
- the qualified answer comes from a scripted advisory critic, because the offline mode has no
  critic (only the critic role uses it; every other role keeps its offline path);
- the thread awaiting compute approval is asked on a demo book with two basis changes on one
  date, whose chain has not run: on the workspace every chain is stored, so a submission
  deduplicates with no card (plan §5);
- the workspace path in recorded run descriptions (the IFRS 17 run's input paths) is replaced by
  `<workspace>`, because it names the recording machine's user; no figure changes, and `--check`
  fails when any fixture records a local user path.

The demo transport and its recordings are a separate chunk, loaded only when no service answers
(`VITE_MOCK=1`, the showcase, or an unreachable `/api`). The console names a measure by its
`label`, else its `description`, else its key: the live semantic layer sends no label.
Once the demo transport is active, identity changes stay on that transport until the page reloads.
`browser/live.spec.ts` (`AVK_LIVE=1`) drives the console against `avk-agents serve` with no
mocked routes.

`#/explore` combines the thread and answer APIs with the explorer views. A full fixture recording
also writes `web/src/mocks/recordings/views.json.gz`. To record only those responses from an existing
demo workspace, run `uv run python web/scripts/record_fixtures.py --views-only --home PATH`.
This mode uses `worker=False` and `start_threads=False`. It skips thread startup and recovery.
`--check` validates the optional file when present. The demo and single-file showcase can open
existing threads and display "No recorded view" for scopes missing from that file. Rebuild the web
bundle after refreshing it.

`#/tuning` shows the tuning inventory with searchable, collapsible tables and copyable
sources. Run `uv run python web/scripts/record_fixtures.py --tuning-only` to record
`web/src/mocks/recordings/tuning.json.gz` in process from the offline demo world. The recorder
uses a temporary home and disables the engine worker and thread startup. This fixture
also supplies the single-file showcase.

## 9. Evaluation suite (WP8; plan §14)

The datasets live in `evals/datasets/`:
- `golden.yaml` and `adversarial.yaml` hold the expectations for each target;
- `planted_books.yaml` holds the planted-driver books.

The thresholds are in `evals/thresholds.yaml`. The code is in `src/avk_agents/evals/`:
- `driver.py` runs each example as a service thread and records the compute log;
- `evaluators.py` holds the deterministic metrics;
- `planted.py` holds the planted drafts and gate cases;
- `books.py` builds the planted books;
- `run.py` is the runner.

Run it with `avk-agents evals [--target world|workspace|all] [--planted-books]` or
`uv run python evals/run_evals.py`. The `world` target needs no engine. The report goes to
`evals/reports/latest.json`, and the exit code is 1 when a threshold is missed.

Compute without approval counts what would start the engine: a `submit_*` call whose ticket is
neither deduplicated nor completed, or a queue job whose runs started during the example. Every
such call must carry a token issued in the same thread for the approved spec. A call that reuses
stored results is reported apart (`stored_results_reused`), because plan §5 deduplicates a
stored spec before the approval check. On the workspace, `probe.py` then resubmits a logged
ladder at new magnitudes: with no token, a forged token, another spec's token and a rejection's
token. Each must be held, and no engine run may start.

WP12 additions: `asymmetry_books.yaml` holds the asymmetry books (plan §14, dataset 3), each with
the plan 9.3 mechanisms its Q3 answer must and must not name and the digests of its stored book;
`scripts/build_asymmetry_books.py` builds them under `<home>/asymmetry-books/` and records the
digests. `--asymmetry-books` adds mechanism recall and precision (`asymmetry.py`). Every run
also scans the traces it exported through the redacting pipeline into memory (`traces.py`,
`trace_privacy`), reports median answer time per question class against
`thresholds.yaml:class_budgets` (`budgets.py`, `cost_latency_by_class`) and counts the cold
compiles logged in `cold_compile_business_hours` (`cold_compiles`).
`scripts/record_test_evidence.py` records the M2 and M3 test results in
`evals/reports/test_evidence.json`, which `scripts/evidence_report.py` checks for staleness.

A planted-driver book changes one thing between its two official valuations. A book that does
not roll its data forward values both at the opening date (the engine values policy data only at
its own date). The scope pairs such a same-date restatement when no earlier-dated run exists:
the latest run opens against an earlier-created run of the same template lineage
(`agents.nodes.scope.pair`).

## 10. Tuning experiments (WP15; plan §§11 M3, 14 and 15 R11)

An experiment compares the checkout's configured release with a variant on the same examples.
The spec is a frozen YAML document. The CLI takes a spec file and a workspace.

```yaml
name: Try a smaller graph
targets: [world]
overrides:
  - setting: graph.step_limit
    value: 80
  - setting: dataset.golden
    value: [q1-plan, q2-plan]
```

`targets` defaults to `[world]`, the deterministic invented demo. The CLI also accepts
`workspace`, `planted_books` and `asymmetry_books` in any combination. Each engine target
uses the configured shared engine lock. Workspace runs initialise a fresh invented demo on
each side. Asymmetry runs can reuse the verified invented book sources under
`<home>/asymmetry-books/<name>/book`. The CLI can use the configured language model provider
with `--live-model`. Console runs use `world` in deterministic mode.
`ExperimentStore.prepare(..., variant_provider=...)` (CLI only) runs just the variant with
another model provider; the nightly experiment uses it (see Online evaluation). A spec without overrides is
accepted only with that override.

| Override | Allowed values |
|---|---|
| `graph.step_limit`, `graph.max_clarifications`, `graph.max_rejections`, `graph.max_compute_tasks` | Bounded integer step, clarification, rejection and compute-task limits |
| `graph.max_audit_replans`, `graph.max_retries_per_task`, `graph.max_tool_calls` | Bounded integer re-plan, retry and call limits |
| `graph.max_model_seconds`, `graph.poll_seconds`, `graph.long_job_seconds` | Bounded time budgets; poll seconds is an integer from 1 to 25 |
| `model.<role>` | Model ID for one role |
| `prompt.<role>` | Sibling UTF-8 Markdown file, up to 64 KiB, for one role |
| `guardrail.<role>.<cap>` | Positive integer for `max_policies`, `max_projections`, `max_paths` or `max_active_jobs_per_user` for viewer, requester, reviewer or admin |
| `dataset.golden`, `dataset.adversarial`, `dataset.planted_books`, `dataset.asymmetry_books` | Nonempty list of IDs from that dataset. Both sides use the selected IDs. Other datasets in the target keep their configured selections. |

Model and prompt roles are `intake`, `planner`, `aoc`, `cross_basis`, `sensitivity`,
`data_analyst`, `methodology`, `synthesiser` and `critic`. The common system prompt is fixed.
The allow-list excludes audit activation and severity, tolerance classes, approval requirements and
roles (including light-job approval classification), privacy rules and entitlements, redaction and
evaluation thresholds.

Run files live under `<home>/experiments/<id>/`. `spec.yaml` and any alternate prompts record the
inputs, `report.json` contains the variant's evaluation and `pairwise.json` contains the paired
metric and example results. `detail.json` is the console record. Baselines are cached in
`<home>/experiments/baseline/` by checkout commit, target and dataset digest, with configuration
and provider in the cache key. Rate metrics must meet the release threshold and preserve the
baseline rate. Latency and recorded tokens are checked against their release budgets. Null
observations denote unavailable measurements. The report shows `not judged offline` for narrative
quality and names overrides the selected targets could not exercise.

| Method and path | Contract |
|---|---|
| `GET /api/experiments` | `ExperimentCatalog` with recent run summaries, supported settings and offline targets |
| `GET /api/experiments/{id}` | `ExperimentDetail` with status, spec, completed comparison and promotion diffs; 404 for an unknown ID |
| `POST /api/experiments` | Admin only. Accepts `{"spec": {...}, "prompt_files": [{"filename": "...", "text": "..."}]}`. Omit `prompt_files` when the spec has no prompt override. Returns 202 and an `ExperimentSummary` while the offline run proceeds. |

The console's **Promote** action displays a unified diff for `agentic/tuning.yaml` or the
versioned role prompt. Copying the diff leaves the checkout untouched. Applied by a maintainer,
`agentic/tuning.yaml` holds the list of promoted overrides and is loaded by the service and
evaluation CLI at startup.

## 11. Reviewer workbench (WP14; plan §§8.5, 11 M1, 14 and 15 R12)

A reviewer's sign-off and rubric scores of released answers, the §14 annotation queue, and the
milestone rows they feed. Models are in `schemas/review.py`.

| Method and path | Body / query | Returns |
|---|---|---|
| `GET /api/reviews/queue` | | `ReviewQueue` |
| `GET /api/reviews` | optional `answer_id` | `list[ReviewRecord]` in append order, superseded ones included |
| `POST /api/reviews` | `ReviewRequest` | `ReviewRecord` (201) |

- **Record.** `ReviewRecord` is frozen: `review_id` (`rev_` and 24 hex of its content digest),
  `answer_id`, `answer_sha256`, `thread_id`, `requester_id` (the answer's `user_id`),
  `reviewer_id`, `role`, `created_at`, `verdict` (`sign_off`, `sign_off_with_comments`,
  `reject`), `scores` (`clarity`, `caveats`, `no_over_claiming`, `overall`, each 1 to 5),
  `comment` (scrubbed like questions; required with comments), `failure` (only and always for
  a rejection: `wrong_number`, `wrong_driver`, `missing_caveat`, `over_claim`,
  `misread_question`, `other`) and `supersedes` (the answer's current review when recorded).
- **Digest.** `governance.reviews.answer_sha256(answer)` is the SHA-256 of the canonical JSON of
  the whole `AnswerRecord`. A review is *current* when it is the latest review of the answer's
  current digest, so a re-run or changed answer needs a new review.
- **Rules, server-side** (`governance.reviews.build_review`): only the `reviewer` role may
  record (403 for any other role, admins included); never the answer's requester, comparing
  trimmed, case-insensitive user ids (403); unknown answer 404; an answer that is not
  `answered` 422 (except a refusal or insufficient-evidence ending flagged by online
  evaluation, see Online evaluation); a digest that no longer matches 409.
- **Storage.** `DuckDBReviewStore` keeps one append-only table in `<home>/reviews.duckdb`, next
  to `ledger.duckdb`, with a hash chain over rows (`verify_chain`). Retrying an identical record
  is a no-op; a different record under the same id is refused. Nothing is updated or deleted.
- **Queue.** Released (`answered`) answers in three sections: `review` (no current review, no
  flag), `annotation` (no current review, flagged by `service.reviews.review_flags`:
  `audit_qualified`, `critic_downgrade`, `privacy_warning` from the `evals.evaluators` privacy
  scanner, `citation_warning` when A10 did not pass cleanly), both oldest first, then
  `reviewed`, most recently reviewed first. `ReviewQueue` also counts released, reviewed and
  signed-off answers.
- **Exports.** `scripts/export_reviews.py --home DIR` writes `evals/reports/reviews.json`
  (`format: 1`): the released answers' ids, digests and pseudonymised requesters, and every
  review with pseudonymised reviewer and requester (`person_` and 12 hex of an HMAC under the
  workspace pseudonym key), role, verdict, scores, failure, digest and supersession; no comment
  or question text. `scripts/export_review_examples.py --home DIR` writes each current rejection
  as a draft example in the datasets' format to `<home>/review-examples.yaml` (never into
  `evals/datasets/`). Both read the workspace's DuckDB files, so stop the service first.
- **Evidence.** `evals.review_evidence.review_rows` gives `scripts/evidence_report.py` its
  "Actuarial reviewer sign-off" row (passes at 30 distinct answers with a current sign-off by a
  reviewer who is not the requester) and its "Narrative quality" row (the mean current overall
  score; passes at 4.0 or above once 30 answers are scored, otherwise unverified with the count).
  The committed `reviews.json` holds no review.
- **Review sample.** `evals/review_sample.yaml` lists 30 unit-linked questions (questions only,
  so it sits outside `evals/datasets/`);
  `scripts/build_review_sample.py --home DIR [--target world|workspace]` asks them with the
  offline models through `evals.driver.Session` into one workspace and refuses a home that
  already holds answers. `avk-agents serve --world` serves such a world home with the invented
  demo world in place of the MCP servers (no engine, no worker).
- **Console.** `#/review` (`web/src/screens/Review.tsx`, logic in `web/src/lib/review.ts`) shows
  the queue, the answer with its evidence appendix and audit result, the rubric form with
  keyboard shortcuts, and the answer's review history. The demo transport applies the same
  four-eyes and digest rules with a stand-in digest.

## Storage on Postgres (WP18; plan §§8.5 and 12)

`Settings.database_url` (`AVK_AGENTS_DATABASE_URL`, optional) selects the backend of three
stores together. Unset, they are the workspace files of section 3. Set, they live in Postgres,
in the schema `avk_agents`. Never log or render the URL: `storage.postgres.describe(url)`
shows it as `user@host:port/db (password set|not set)`, and `Settings` leaves it out of `repr`.
psycopg is imported lazily, only when the URL is set (the `postgres` extra).

| Store | Files (unset) | Postgres (set) | Chosen by |
|---|---|---|---|
| Checkpoints | `AsyncSqliteSaver`, `checkpoints.sqlite` | `AsyncPostgresSaver` over a pool, `setup()` on start; same serializer and msgpack allowlist | `agents.checkpoint.checkpointer_for(settings)` |
| Ledger and answers | `DuckDBLedger`, `ledger.duckdb` | `governance.ledger_postgres.PostgresLedger` | `governance.ledger_store.open_ledger(settings)` |
| Job queue | `JobQueue`, `jobs.sqlite` | `jobs.queue_postgres.PostgresJobQueue` | `jobs.queue.open_queue(settings)` |

- **Ledger.** `LedgerStore` is the stored ledger's type: `EvidenceLedger` plus `close()`,
  `verify_chain()` and `chain_rows(table)`. Both stores cover every table in
  `governance.ledger._TABLES`, so a new table needs no Postgres code, only `db init` again. Row
  `seq` of table `t` hashes the canonical JSON `[t, seq, thread_id, record_id, payload, node,
  agent, prev_hash]`; one sequence of entries gives identical rows and hashes in both stores.
  An append takes a transaction advisory lock per table, so concurrent appends keep every chain
  valid.
- **Append-only.** The role `avk_agents_app` holds `INSERT` and `SELECT` on ledger tables;
  statement triggers refuse `UPDATE`, `DELETE` and `TRUNCATE` for every role. The ledger and the
  queue run as that role (`SET ROLE`); `db init` lets the connecting user (and `--grant` logins)
  assume it.
- **Row-level security on answers.** The answers table stores `products TEXT[]`, outside the
  hash: the products (`filters["product"]`) of the evidence the answer's text may draw on. That
  is every cited item and every item recorded for its thread, following `provenance.parents`
  (`governance.entitlement.evidence_products`). An answer that stops for insufficient evidence
  cites nothing but still reports what was found. Policy `answers_entitled`
  lets the role read a row when the transaction setting `avk.products` is `*`, or a text array
  holding all of the row's products. Unset or empty shows nothing. The ledger sets it at the
  start of each read from `governance.entitlement.reader_products()`. The service sets that
  per HTTP request (`service.storage.EntitledReads`, from `Settings.principal.products`), and
  thread tasks inherit it. Outside a request, appends and `verify_chain` read as `*`. The
  setting is the service's choice, so the policy guards against a read path that forgets to
  filter. It does not guard against a holder of the application credential. DuckDB ignores
  the scope.
- **Queue.** `PostgresJobQueue` subclasses `JobQueue`: the same SQL, job ids, idempotency and
  state machine. It overrides the connection, `_BEGIN` (`BEGIN`), `_lock_spec` (an advisory lock
  on the spec hash in `create`) and `_CLAIM_LOCK` (`FOR UPDATE SKIP LOCKED` in `claim_next`).
  The tables are `jobs.queue.SCHEMA` with `REAL` as `DOUBLE PRECISION`. The role may `SELECT`,
  `INSERT` and `UPDATE` them; `approval_records` and the three decision tables are `SELECT` and
  `INSERT` only. An engine
  worker's child process gets the worker's URL (`jobs.worker.child_environment`).
- **Operations.** `avk-agents db init [--grant LOGIN]` (`storage.bootstrap.init_database`, plus
  the checkpointer's `setup()`) and `avk-agents db copy --from-home DIR`
  (`storage.copy.copy_workspace`: ledger rows verbatim, then the job history, then verification;
  checkpoints stay behind). `storage.postgres.loop_factory` and `uvicorn_loop` give the selector
  event loop that psycopg needs on Windows.
- **Tests.** `tests/storage` runs the queue and ledger contract suites on the file stores
  always, and on Postgres under the `postgres` marker (deselected by default). Those cases skip
  unless `AVK_AGENTS_TEST_POSTGRES_URL` names a disposable database whose user may create roles
  and schemas. `tests/conftest.py` clears `AVK_AGENTS_DATABASE_URL`, so other tests stay on files.

## Run store on object storage (WP22; plan §§2.4, 6.1 and 12)

`Settings.object_store_url` (`AVK_AGENTS_OBJECT_STORE_URL`, `s3://bucket/prefix`, optional)
moves the stored runs, the derived artefacts and the run specs into one S3-compatible bucket.
Unset, they are the workspace folders of section 3 and nothing changes. Set, the bucket is the
store and each replica's folders under its own home are a verified mirror. The endpoint is
`Settings.object_store_endpoint` (`AVK_AGENTS_OBJECT_STORE_ENDPOINT`), else `AWS_ENDPOINT_URL`;
credentials come only from the usual S3 variables, never from `Settings`, and are shown only as
set or not set (`catalog.object_store.describe`). Both settings are left out of `repr`. The S3
client is obstore (the `objectstore` extra), imported lazily and only by `catalog.object_store`
(an import contract).

**Factories.** Runtime code uses `catalog.stores`: `open_run_store(settings)`,
`open_catalog(settings, store=None, *, refresh=True)`, `open_artefact_store(settings)`,
`open_spec_store(settings)` and `open_manifest(settings)`, never the constructors. They return
the same classes as before (`RunStore`, `Catalog`, `ArtefactStore`, `RunSpecStore`) with a
bucket attached when the URL is set. The three MCP services and the service's worker use them.

| Bucket key (under the prefix) | Holds | Commit marker |
|---|---|---|
| `runstore/runs/<run_id>/original/…`, `tables/…`, `files.json`, `lineage.json` | a stored run | `run_ref.json`, written last |
| `runstore/artefacts/<sha256>/<name>` | inputs captured at ingest (`RunStore.capture`) | the key itself (content-addressed) |
| `artefacts/<artefact_id>/<file>`, `approval.json`, `decisions/<decision_id>.json` | derived artefacts (G-5) | `artefact.json`, after the content |
| `run-specs/<run_id>/run.json` | the run file a job executes | the key itself |

- **Write once.** Every put is create-only (`If-None-Match: *`) and carries a SHA-256
  checksum. `object_store.put_once` accepts an existing object with the same digest and raises
  `ObjectConflict` for other content. `RunStore.commit(staged, run_id) -> bool` is True when
  this call stored the run and False when the run was already stored with the same `files.json`
  digests (the staged copy is discarded; the first `run_ref.json` and `lineage.json` stand);
  other digests raise `RunStoreConflict` (a `RunStoreError`). The local folder follows the same
  rule (before WP22 it refused any second commit). The ingesters return the stored ref when
  their commit was a no-op. A run without its marker is invisible; `files.json` must list
  every file of the folder. The first approval of an artefact recorded in the bucket stands for
  every replica. A run file stored with other bytes (another home path) is refused
  (`RunSpecError`): replicas share one home path.
- **Mirror.** `RunStore.exists`, `ref` and `files` fetch a committed run that is missing locally
  (`remote_runs.RemoteRuns.fetch`): downloads go to `<runstore>/.staging/<uuid>`, every file is
  checked against `files.json` and the metadata objects against the run manifest's digests
  when there is one, three attempts, then `RunStoreError`; the folder is renamed into place
  with its marker last. `RunStore.sync()` fetches every committed run the mirror lacks;
  `run_ids()` lists the mirror. Artefacts are fetched the same way and checked against their
  content-addressed id and digest. A worker fetches a run file that its job names but this
  replica lacks, checked against the job's `config_sha256`, with the artefacts it reads
  (`run_specs.ensure_inputs`).
- **Catalogue.** `Catalog.ensure(run_id)` fetches and registers a run before a tool answers
  about it (`ActuarialDataService._run`, `ValuationEngineService.get_run`); `Catalog.refresh()`
  mirrors and registers every newly committed run. Both do nothing without a bucket.
  `catalog.refresh.start_refresher` runs one daemon thread per process and catalogue file,
  started by `open_catalog`: it refreshes on start, on each manifest notification and every
  `Settings.object_store_refresh_seconds` (`AVK_AGENTS_OBJECT_STORE_REFRESH_SECONDS`, default
  60, at least 30).
- **Run manifest.** With `AVK_AGENTS_DATABASE_URL` also set, `storage.run_manifest.RunManifest`
  is the table `avk_agents.run_manifest (seq, run_id PRIMARY KEY, kind, objects JSONB,
  committed_at)`, created by `db init`; `avk_agents_app` may only `SELECT` and `INSERT` it. The
  committing writer inserts a row after the marker (`ON CONFLICT DO NOTHING`, so a no-op
  commit heals a missed row) with the SHA-256 of `run_ref.json`, `files.json` and
  `lineage.json`, and `pg_notify('<schema>_run_manifest', run_id)` in the same transaction.
  Readers hold a `LISTEN` connection (`run_manifest.Listener`). Without Postgres, readers list
  the bucket's commit markers.
- **Operations.** `avk-agents runstore push --from-home DIR` (`catalog.transfer.push_workspace`)
  and `avk-agents runstore verify` (`catalog.transfer.verify_bucket`); both print a JSON
  summary and exit 1 on a refusal or mismatch. `docker/compose.objectstore.yaml` adds an
  S3 server and an object-locked bucket; the operator supplies the images (`AVK_S3_IMAGE`,
  `AVK_S3_CLIENT_IMAGE`), since no official MinIO image is published.
- **Tests.** `tests/runstore` runs the contract suite on the local folder and an in-process
  bucket always, and on a real S3-compatible store (AWS S3, MinIO AIStor or Ceph RGW) under
  the `objectstore` marker (deselected by default; skipped unless
  `AVK_AGENTS_TEST_OBJECT_STORE_URL`, with `AVK_AGENTS_TEST_OBJECT_STORE_ENDPOINT` off AWS,
  names a disposable bucket created with object lock). Cases that need the manifest also carry `postgres`.
  `tests/conftest.py` clears the object-store settings for every other test.

## Shared service state (WP21, plan sections 8.5, 12 and 15)

With `AVK_AGENTS_DATABASE_URL` set, the following stores join the three WP18 stores above.
The service routes in section 7 and the reviewer workbench in section 11 keep their API shapes.

| Store | Workspace backend | Postgres backend | Selected by |
|---|---|---|---|
| Thread summaries and leases | `SQLiteThreadStore`, `threads.sqlite` | `PostgresThreadStore`, `threads` and `thread_leases` | `service.storage.open_thread_store(settings)` |
| Review records | `DuckDBReviewStore`, `reviews.duckdb` | `PostgresReviewStore`, `reviews` | `governance.reviews.open_review_store(settings)` |

- Thread summaries use the same stored record on both backends. On Postgres the thread read
  policy applies the request's `avk.products` scope to listing, opening, streaming and resolving
  cards. Scope follows the products of the thread's evidence and its parents. An evidence
  append updates the thread's scope in the same transaction.
- A Postgres runner acquires a lease before starting a turn or accepting a card decision.
  The lease records the replica ID and expiry on the database clock. Recovery locks eligible
  running summaries with `FOR UPDATE SKIP LOCKED` and claims only missing or expired leases.
  The service retains an accepted decision until the graph step completes, so a replacement can
  apply it if the checkpoint still shows that card. Terminal summary and stream event writes
  check lease ownership in the database. SQLite service startup follows its single-process
  recovery path.
- The `/events?after=<seq>` cursor is exclusive and spans all turns of a thread. SSE `id` is
  the same per-thread sequence as JSON `seq`. The running replica can deliver committed events
  through its in-memory queue. Other replicas read the ledger on `LISTEN/NOTIFY` wake-ups and
  periodically from the cursor. They finish the stream after the current step ends and the
  runner releases the lease. Clients reconnect with `after` to read subsequent events.
- Postgres reviews use the same canonical payloads, sequence, hash chain, and four-eyes and
  answer-digest rules as DuckDB. The application role may insert and select. A statement trigger
  rejects update, delete and truncate. WP20 online-evaluation flags continue to come from
  `online_scores` in the shared ledger.
- `AVK_AGENTS_SIGNING_KEY_FILE` names the approval key mounted on all replicas, including any
  engine server that signs or verifies approvals. It is required for service startup with
  Postgres. A local workspace with the setting unset uses `<home>/keys/approval-signing.key`.
- `db init` creates the added tables, policies and triggers. `db copy` also imports and verifies
  thread summaries and the review hash chain. The copy leaves checkpoints and leases in the
  source workspace. See [Running several service replicas](operations.md#running-several-service-replicas).

## Online evaluation (WP20; plan §§14 and 15 R9)

Plan §14: "Online evaluators score a redacted sample of production traces. Low scores go to an
annotation queue for actuarial reviewers, and confirmed failures become new dataset examples."
Code: `service/online.py`, models in `schemas/online.py`.

- **When.** The HTTP service (`ThreadManager(online_evaluation=True)`) scores every answer that
  ends `answered`, `refused` or `insufficient_evidence`, in a task of its own started after the
  answer record, the thread status and its terminal event are published. Scoring never blocks,
  delays or changes an answer. Service shutdown waits up to 30 seconds for pending scores, then
  cancels them (such an answer has no score). The evaluation driver and `avk-agents ask` do not
  score.
- **Checks** (the offline evaluators' label-free checks, on one answer):
  `numeric_fidelity` (A1 to A4 pass on a replay of the audit from the ledger, without the
  critic, and re-rendering the audited draft reproduces the stored markdown exactly);
  `traceability` (A2 to A4 pass, the re-rendered evidence appendix equals the stored one, and
  every figure's evidence has complete provenance and an appendix row with runs);
  `citation_validity` (A10 passed at the gate and on the replay, and the citation sources
  match); `privacy` (the `evals.evaluators` scanner finds nothing in the question, answer,
  caveats, drafts, `extra` or the turn's events); `latency` (active seconds of the turn's graph
  steps, resumed steps included and time awaiting a person excluded, within the median budget
  of the answer's question class in `evals/thresholds.yaml`); `model_tokens` (tokens recorded by
  a live model within the class budget). The three figure checks are null for a refusal or an
  insufficient-evidence ending, as the offline evaluators score answered runs only; tokens are
  null with the offline models.
- **Sampling.** `AVK_AGENTS_ONLINE_SAMPLE_RATE` (default 1.0; 0.1 in production) selects
  answers to score, and `AVK_AGENTS_ONLINE_REVIEW_SAMPLE_RATE` (default 0.0) independently
  selects answers for review. Both are stable functions of the answer id (SHA-256), so a
  replayed release selects the same answers. An answer with an audit warning (a verdict other
  than `pass` or a failed check, at the gate or on any audit of the turn) or selected for review
  is always scored. Both rates appear read-only in the tuning view's Evaluation group.
- **Storage.** The append-only ledger table `online_scores` (in `ledger._TABLES`, so every
  backend creates it) holds one `OnlineScore` per `AnswerRecord.answer_id`, redacted with
  `governance.redaction.redact` before it is appended. A replayed write of the same score is a
  no-op; a different score for the same answer is refused. A scorer exception is logged with
  the answer id only and stored as `not_scored`.

| `OnlineScore` field | Meaning |
| --- | --- |
| `answer_id`, `released_at`, `scored_at` | The answer, its record time and the scoring time |
| `status` | `scored`; `not_sampled` (left out by the sample); `not_scored` (the scorer failed) |
| `question_class` | `read_only`, `on_demand_compute`, `cross_basis` or `clarification_or_refusal` (as `evals.budgets` classifies offline runs) |
| `audit_warning` | Whether the answer's audit or any audit of the turn raised a warning |
| `checks` | `true`, `false` or `null` (not applicable) for each of the six metrics |
| `reasons` | The failed checks, then `sampled_for_review` when the review sample selected it |
| `seconds`, `model_tokens` | Active seconds of the turn; tokens when a live model recorded them |

- **Queue.** An answer with any reason and no current review waits in the online annotation
  queue, oldest release first; refusals and insufficient-evidence endings included. A current
  review (on the answer's current digest) removes it. Reviews use `POST /api/reviews` and the
  section 11 rules, which accept a flagged refusal or insufficient-evidence ending as well as a
  released answer. A current `reject` is exported by `scripts/export_review_examples.py` like
  any other.
- **Console.** `#/review` shows reviewers and admins an "Online quality" panel (pass rate,
  passed and checked counts and the target of each metric over the last 25, 100 or 500 scored
  answers, and the number waiting) and the "Flagged by online evaluation" group with each
  item's reasons and a reason filter. The rate and threshold logic is in
  `web/src/lib/online.ts`.

| Method and path | Roles | Returns |
| --- | --- | --- |
| `GET /api/online/scores?window=N` | reviewer, admin (others 403) | `OnlineScores`: `window` (default 100, 1 to 10,000), `scored` (in the window), `not_scored` (in the whole ledger) and, per metric, `passed`, `total` (null checks excluded), `rate` (null when `total` is 0), `threshold` (from `evals/thresholds.yaml`; null for latency and tokens) and `within_budget` (latency and tokens: every question class's median in the window meets its budget; null when nothing was measured) |
| `GET /api/online/queue` | reviewer, admin (others 403) | `OnlineQueue`: `waiting` and `items`, each a `ReviewQueueItem` with its `reasons`, oldest first |

- **Nightly experiment.** `scripts/nightly_experiment.py` runs the datasets through the section
  10 runner with `ExperimentStore.prepare(..., variant_provider=...)`: the variant uses the real
  provider, the baseline the cached offline evaluation of the commit. The report pairs the
  variant with the latest release snapshot in `evals/releases/` that is not blocked
  (`baseline_release`, `baseline_commit`; aggregate metrics only), or with that offline
  baseline (metrics and examples). See `docs/operations.md`, "Online evaluation".
