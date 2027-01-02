# AVK agent layer

The agent layer answers actuarial questions over Actuary Valuation Kit runs. The Studio
shows the question, task plan, decisions, audit checks and evidence behind the answer. The layer
is a separate uv project that uses the engine through its public API.

- The language model does no actuarial arithmetic. The valuation engine and deterministic
  analytics produce the numbers, and the renderer fills in figures from the evidence ledger.
- Each figure traces to its source runs, output digests and the query or analytic that produced it.
  Select a figure in the Studio to inspect that provenance.
- New agent-requested valuations require a signed approval tied to the resolved job. The agent can
  reuse matching stored results. Reviewers decide on heavy jobs and assumption overrides.
- The audit gate verifies figures, provenance, comparisons and citations before release. It blocks
  drafts on critical failures and can require reviewer release of a qualified or external answer.

## Start locally

Use Python 3.13 or newer in the range pinned by [pyproject.toml](pyproject.toml). From `agentic/`,
install, initialise the invented demo workspace and start the service.

```sh
uv sync --locked
uv run avk-agents demo init
uv run avk-agents serve
```

Open the link it prints. The screens of the agents are in the Studio under **All screens**, in the
group **Agents**: see [Ask with evidence](../docs/studio.md#ask-with-evidence). The graph defaults to
deterministic offline mode when no API key is set. Set `AVK_AGENTS_MODEL_PROVIDER=offline` to force that
mode when a provider key is present. See the operations guide for workspace, engine cache and
locking settings. Demo initialisation writes to the workspace and can run the valuation engine.

Stop the local service before using the CLI in the same workspace. `ask` prints the answer and
its audit. `evals` defaults to an invented offline world that needs no engine runs. The workspace
evaluation additionally exercises the local service and its worker.

```sh
uv run avk-agents --help
uv run avk-agents ask "What is the primary driver behind the increased reserves in the Unit-Linked (UL) block?"
uv run avk-agents evals --no-write
```

## Walk through the demo

Use the suggested questions in a new thread to follow the analysis and audit.

1. What is the primary driver behind the increased reserves in the Unit-Linked (UL) block?
2. Why is capital decreasing under IFRS 17 while increasing under Solvency II?
3. Why are sensitivities less sensitive on a downward shock compared to an upward shock?

## Settings and reference

- Runtime paths, identity, model tiers and environment settings live in
  [config.py](src/avk_agents/config.py). Prompt templates are in [agents/prompts](src/avk_agents/agents/prompts/).
- Agent budgets live in [agents/runtime.py](src/avk_agents/agents/runtime.py). Job limits and the
  warm-kernel policy live in [jobs/limits.py](src/avk_agents/jobs/limits.py) and
  [jobs/warmup.py](src/avk_agents/jobs/warmup.py).
- Measures, sign rules, cross-basis mappings and product capabilities live in
  [semantic/](src/avk_agents/semantic/). Evaluation thresholds live in
  [evals/thresholds.yaml](evals/thresholds.yaml).
- See the [interface contracts](docs/interfaces.md), the [operations guide](docs/operations.md),
  the [engine baseline evidence](docs/m0-evidence.md) and the generated
  [M1–M3 evidence](docs/m1-m3-evidence.md).
