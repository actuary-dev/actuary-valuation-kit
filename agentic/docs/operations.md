# Operate the AVK agent layer

This guide follows [plan §8](../../AGENTIC_ECOSYSTEM_PLAN.md#8-langgraph-multi-agent-orchestration)
for approvals and restart recovery, [§12](../../AGENTIC_ECOSYSTEM_PLAN.md#12-dependencies-and-infrastructure)
for local deployment, and [§14](../../AGENTIC_ECOSYSTEM_PLAN.md#14-evaluation-suite) for upgrade checks.
Use an invented demo book and a dedicated workspace for each environment.

## Choose a workspace

Set `AVK_AGENTS_HOME` to an absolute path on a local disk before running the service or CLI.
The default is `./.avk-agents` relative to the current directory. Use the same absolute path
on restart. Run specs, artefacts and catalogue views can refer to workspace files by absolute
path. Set `AVK_AGENTS_REPO` to the matching engine checkout if the commands cannot discover it.

| Path under `AVK_AGENTS_HOME` | Contents |
|---|---|
| `runstore/` | Immutable run references, output files, Parquet tables and the DuckDB catalogue |
| `artefacts/`, `templates/` | Captured artefacts, input digests and run templates |
| `engine-jobs/`, `jobs.sqlite` | Engine job records, agent queue and run status |
| `approvals/`, `governance/` | Engine assumption-set approvals and methodology governance records |
| `ledger.duckdb`, `checkpoints.sqlite` | Hash-chained audit and evidence records, thread events, and resumable graph state |
| `docs-index.duckdb` | Methodology passages keyed by repository commit |
| `keys/` | Workspace approval signing and policy pseudonym keys |
| `workspace.json` | A random workspace id, so a selection made in one workspace is refused in another |

With Postgres the workspace id follows from the database address instead of `workspace.json`, so
every replica agrees on it. Set `AVK_AGENTS_WORKSPACE_ID` to choose it, for example when replicas
reach one database under different host names.

Set `AVK_AGENTS_GOVERNANCE_STORE` if governance records live outside the workspace, and
`AVK_AGENTS_REGULATORY_CORPUS` for licensed extracts kept outside the repository. Preserve old
editions and governance records so citations in earlier answers still resolve. Run
`uv run avk-agents index-docs --commit <revision>` from `agentic/` to index a specific revision.

## Start the local service

From `agentic/`, configure the cache and lock below, then run the following once for a new
workspace. Keep the service stopped during initialisation.

```sh
uv sync --locked
uv run avk-agents demo init
uv run avk-agents serve
```

Open the console at `http://127.0.0.1:8770/`. For a one-shot question in the same workspace,
stop the service and use `uv run avk-agents ask "<question>"`. Add `--product`, `--opening` and
`--closing` to compare two particular valuation runs. A pending decision can be reviewed
in the console after restarting the service. The service starts one engine worker and uses
in-process MCP servers by default. Pass `--transport stdio` to run the three MCP commands as
child processes.

The local HTTP service uses development identity headers. Keep it on loopback. A shared
deployment needs an authenticated gateway that sets identity and role from trusted claims.
Standalone MCP servers use the principal configured in their environment. Scope that principal
with `AVK_AGENTS_USER`, `AVK_AGENTS_ROLE` and, where needed, a comma-separated
`AVK_AGENTS_PRODUCTS` allowlist.

### Run in Compose

From the repository root, use Docker Compose with BuildKit support for service build contexts.
The worker image installs the locked engine wheel and serves the console. The MCP image shares
those layers. Both run as UID 10001. Compose persists the workspace and kernel cache in two
named volumes and binds the service port to loopback.

```sh
docker compose -f agentic/docker/compose.yaml --profile mcp config
docker compose -f agentic/docker/compose.yaml --profile mcp build
docker compose -f agentic/docker/compose.yaml run --rm worker avk-agents demo init
docker compose -f agentic/docker/compose.yaml up -d worker
```

Compose mounts the checkout read-only at `/repo` for wheel verification, saved demo tables and
commit-based methodology citations. If the build runs from a linked Git worktree, set
`AVK_AGENTS_CHECKOUT` to a full checkout with its own `.git/` directory at the same revision
and with matching engine source bytes. A linked worktree's Git pointer can refer to paths
outside the container mount.

On Windows, build from a checkout made with `git -c core.autocrlf=false clone`, and set
`core.autocrlf false` in it. With CRLF line endings, Git inside the container sees the engine
source as modified. Runs are then recorded at `<commit>+dirty`, and methodology citations
cannot resolve against the indexed commit.

For a standalone stdio session, configure the MCP client to spawn the following command after
stopping the worker. Substitute `avk-engine-mcp` for the valuation server and its worker, or
`avk-docs-mcp` for methodology. Keep one deployment per workspace so separate processes do
not contend for its DuckDB files.

```sh
docker compose -f agentic/docker/compose.yaml run --rm -T mcp avk-data-mcp
```

`avk-agents mcp <server> --transport http` serves one endpoint with the same token checks as
the server's own command; the next section describes them.

## Serving the tool servers over HTTP

In a team deployment each tool server is its own service, reached over Streamable HTTP behind
TLS. Every request carries an OAuth 2.1 access token from the organisation's issuer, and each
server checks it and takes the caller's identity, role and entitlements from it on every
request. [Interfaces §4.4](interfaces.md) is the contract: claims, scopes, errors and metadata.
Stdio and the in-process servers are unchanged and remain the default.

| Variable | Where | Purpose |
|---|---|---|
| `AVK_AGENTS_AUTH_ISSUER` | servers, agent | Exact `iss` of the access tokens |
| `AVK_AGENTS_AUTH_JWKS` | servers | The issuer's JWKS URL, or a local JWKS file (re-read at start only) |
| `AVK_AGENTS_AUTH_AUDIENCE_{DATA,ENGINE,DOCS}` | servers, agent | The `aud` of each server's tokens, preferably its public URL |
| `AVK_AGENTS_AUTH_RESOURCE_{DATA,ENGINE,DOCS}` | servers, agent | Public resource URL for the metadata and the token request, when clients reach a server by another URL than the agent does |
| `AVK_AGENTS_AUTH_{ROLE,PRODUCTS,LEGAL_ENTITIES}_CLAIM` | servers, agent | Claim names, default `role`, `products`, `legal_entities` |
| `AVK_AGENTS_MCP_{DATA,ENGINE,DOCS}_URL` | agent | Streamable HTTP endpoints; a server without one stays in process or on stdio |
| `AVK_AGENTS_MCP_TOKEN_ENDPOINT` | agent | Token endpoint for the client-credentials grant (HTTP Basic, a `resource` per server) |
| `AVK_AGENTS_MCP_CLIENT_CREDENTIALS_FILE` | agent | Secret file: `{"<subject>": {"client_id": ..., "client_secret": ...}}` |
| `AVK_AGENTS_MCP_TOKEN_FILE` | agent | Development only, instead of the two above: `{"<subject>": {"data": token, "engine": token, "docs": token}}` |

Provision one OAuth client per person who may ask questions or decide approval cards, and have
the issuer bind each client to that person's subject, role and entitlements. Each token must
carry `role`, `products` and `legal_entities`: an array of allowed values, or JSON `null` for
all of them; a token without them is refused. Grant scopes by role as the table in interfaces
§4.4 says: `avk:read` to everyone, `avk:compute` to requesters, reviewers and admins, and
`avk:approve` to reviewers and admins. The agent asks for exactly those scopes, refuses to
forward a token that names another person or grants wider entitlements, and never logs one.
Keep the credentials file outside the checkout, readable only by the service account.

The engine deployment runs the job worker, so give it the machine's engine lock
(`AVK_AGENTS_ENGINE_LOCK`) and the shared kernel cache; the agent service then starts no worker
of its own. The documentation deployment indexes its checkout when it starts. Over HTTP a
caller whose token restricts legal entities gets no run-based result and cannot start runs,
because runs carry no legal-entity coverage yet; documentation still applies legal entities.

When something is refused:

- 401 at a server: the token's issuer, audience, expiry or signature does not match its
  settings. The agent reports `unavailable` (retryable) and fetches a fresh token next time.
- 403 `insufficient_scope`: the token lacks the scope named in the `WWW-Authenticate` header.
  The agent reports `not_entitled`; the connection stays open.
- "no credential is configured for this principal": the person is missing from the
  credentials or token file.
- A server restarted: the call in flight reports `unavailable` and the next one reconnects.

### Run the HTTP servers on one machine (development)

The development issuer stands in for the organisation's issuer. It refuses to start unless
`AVK_AGENTS_ENV` is unset or `dev`, keeps its key and one client per demo user under
`AVK_AGENTS_HOME/dev-issuer/`, and prints paths, never secrets. With a demo workspace built,
set these in every terminal:

```sh
export AVK_AGENTS_HOME=$HOME/avk-demo
export AVK_AGENTS_ENGINE_LOCK=$HOME/avk-work/engine.lock
export AVK_AGENTS_AUTH_ISSUER=http://127.0.0.1:8774
export AVK_AGENTS_AUTH_JWKS=http://127.0.0.1:8774/jwks.json
export AVK_AGENTS_AUTH_AUDIENCE_DATA=http://127.0.0.1:8771/mcp
export AVK_AGENTS_AUTH_AUDIENCE_ENGINE=http://127.0.0.1:8772/mcp
export AVK_AGENTS_AUTH_AUDIENCE_DOCS=http://127.0.0.1:8773/mcp
```

Then start the issuer and the three servers, each in its own terminal:

```sh
avk-agents dev-issuer --serve
avk-data-mcp --transport http
avk-engine-mcp --transport http
avk-docs-mcp --transport http
```

Point the agent at them and ask, or run `avk-agents serve` for the console:

```sh
export AVK_AGENTS_MCP_DATA_URL=http://127.0.0.1:8771/mcp
export AVK_AGENTS_MCP_ENGINE_URL=http://127.0.0.1:8772/mcp
export AVK_AGENTS_MCP_DOCS_URL=http://127.0.0.1:8773/mcp
export AVK_AGENTS_MCP_TOKEN_ENDPOINT=http://127.0.0.1:8774/token
export AVK_AGENTS_MCP_CLIENT_CREDENTIALS_FILE=$AVK_AGENTS_HOME/dev-issuer/clients.json
avk-agents ask --yes "Why did the unit-linked reserves increase between the last two valuations?"
```

`avk-agents dev-issuer` without `--serve` writes `tokens.json` with five-minute tokens instead,
for `AVK_AGENTS_MCP_TOKEN_FILE`.

### Local HTTP stack in Compose

From the repository root, with the single-container worker stopped, build the shared image,
initialise the demo workspace and start the remote agent. Compose starts the development issuer
and the three tool servers first, each with a health check.

```sh
docker compose -f agentic/docker/compose.yaml build worker
docker compose -f agentic/docker/compose.yaml run --rm worker avk-agents demo init
docker compose -f agentic/docker/compose.yaml --profile remote up -d worker-remote
```

Open `http://127.0.0.1:8770/` and ask a question. Inside the Compose network each server listens
on port 8771 of its own service (`mcp-data`, `mcp-engine`, `mcp-docs`). The issuer's signing
key and client credentials live in their own named volumes, and the agent mounts the
credentials read-only. The plain `docker compose up` path is unchanged.

## Keys and model access

The runtime creates `keys/approval-signing.key` on first use to sign compute approvals and
`keys/policy-pseudonyms.key` to keep pseudonyms stable within the workspace. Restrict both
files and the workspace to the service account. Preserve the keys in an encrypted backup.
Replacing the signing key invalidates outstanding tokens. Replacing the pseudonym key changes
the identifiers produced by subsequent redaction.

The runtime defaults to offline when `ANTHROPIC_API_KEY` is absent. Set
`AVK_AGENTS_MODEL_PROVIDER=offline` for deterministic demo and evaluation work, including
when the environment already has a provider key. For an authorised live run, set the provider
to `anthropic` and inject `ANTHROPIC_API_KEY` into the process at runtime. Keep the key in a
secret store or a restricted environment file outside the checkout. The Docker images and base
Compose services default to offline.

## Serialise engine work and keep kernels warm

Point every host process and worktree that can run the engine at the same lock file and cache.
For example, on a POSIX host with `flock`:

```sh
export AVK_CACHE_DIR="$HOME/avk-work/kernel-cache"
export NUMBA_CACHE_DIR="$AVK_CACHE_DIR/numba"
export AVK_AGENTS_ENGINE_LOCK="$HOME/avk-work/engine.lock"
mkdir -p "$NUMBA_CACHE_DIR"
uv run avk-agents warmup --product UNIT_LINKED --product TERM
flock "$AVK_AGENTS_ENGINE_LOCK" uv run pytest -q -m 'engine and not live_model'
```

On the shared Windows build host, use the `engine_lock.py` wrapper provisioned alongside the
lock file. From `agentic/` in PowerShell:

```powershell
$avkEngineWork = Join-Path $env:USERPROFILE 'avk-work'
$env:AVK_CACHE_DIR = Join-Path $avkEngineWork 'kernel-cache'
$env:NUMBA_CACHE_DIR = Join-Path $env:AVK_CACHE_DIR 'numba'
$env:AVK_AGENTS_ENGINE_LOCK = Join-Path $avkEngineWork 'engine.lock'
$env:AVK_ENGINE_LOCK = $env:AVK_AGENTS_ENGINE_LOCK
$avkPython = (Resolve-Path '.venv/Scripts/python.exe').Path
& $avkPython (Join-Path $avkEngineWork 'engine_lock.py') --label ops -- $avkPython -m pytest -q -m 'engine and not live_model'
```

Use the wrapper for direct engine invocations too. It locks byte 0 with `msvcrt.locking`.
The in-process lock uses the same byte on Windows and `flock` on POSIX. Locks release when
the process exits. Leave the lock file in place.

`demo init`, `warmup`, and the service worker take `AVK_AGENTS_ENGINE_LOCK` internally around
engine work. Invoke them directly with the environment set so they can acquire the lock themselves.
For the reproduction script, pass the same path via `--lock`. Compose processes share their lock
under `/var/cache/avk`. Schedule host-native and Docker Desktop engine work separately, since
the host and Linux VM use distinct locking systems.

Warm the Valuation kernels for the products in use. StressCapital, IFRS 17 and TechnicalProvisions
have separate kernel identities and may compile on their first run. When a job waits, inspect its
stage and use the engine lock and warm status to distinguish contention from compilation.

## Review and resume work

Review the job's resolved scope, inputs, purpose and estimate at the compute approval card.
A requester may approve their own standard job. A reviewer handles heavy jobs and parameter
overrides. Editing the request produces a new estimate and decision. The engine verifies that
the signed token still matches the resolved job, requester, approver role and expiry when
submitted. The engine's assumption-set register records a separate decision about input
governance.

Approving compute does not approve the basis, and neither releases an answer. Each decision leaves
a signed receipt that names the person, the requester, the time and the exact subject. An answer's
`approvals` hold the receipts, and `GET /api/decisions/{decision_id}` shows one with its
revocations. To withdraw a decision, a reviewer sends `POST /api/decisions/{decision_id}/revoke`
with an optional note:

- a withdrawn compute or basis decision stops a queued job before the engine starts;
- a withdrawn designation takes the official label from the run;
- a withdrawn decision about a cited run, or a withdrawn release, stops an answer that is not yet
  recorded. An answer already recorded stays as it is, and its receipt shows the withdrawal.

A run an agent made is a research run until a reviewer designates it with
`issue_approval(..., designate_official=True)`. This does not run the engine again. Approving
changed parameters lets that run compute and does not make it official.

Use the thread's pending decision to clarify scope, approve compute or release the answer.
Review the audit checks and evidence before releasing a qualified or external answer. For an
interrupted session, reopen the same thread and decision after restart and inspect its events
and job status before deciding again. Keep the thread ID, run IDs and job ID with an investigation.

## Reviewing answers

Plan §11 (M1) needs 30 answers signed off by an actuarial reviewer, and plan §14 a mean
narrative score of at least 4 of 5. The console's **Review** screen (`#/review`) records both.
From `agentic/`:

1. Build a review workspace of 30 released answers with the offline models. The default
   target is the invented demo world and never starts the engine. `--target workspace` asks
   the same questions on a demo workspace (`avk-agents demo init`) under the engine lock.

   ```sh
   uv run python scripts/build_review_sample.py --home PATH
   ```

2. Serve it with `AVK_AGENTS_HOME=PATH uv run avk-agents serve --world` (drop `--world` for a
   demo workspace) and open `#/review`.
3. Switch identity to the reviewer role, as a user who did not ask the questions. The sample
   asks as `demo-analyst`. The service refuses any other role and the answer's requester
   (four-eyes rule), and refuses a review of an answer that changed since it was opened.
4. Work the queue: unreviewed answers first, then the annotation queue (answers the
   deterministic evaluators flag), then reviewed answers. Score clarity, caveats, no
   over-claiming and overall from 1 to 5 (keys `1`–`5`, `↑`/`↓` to change criterion), choose
   a verdict (`S` sign off, `C` with comments, `R` reject with a failure category) and record
   it (`Ctrl+Enter`). A later review supersedes an earlier one; nothing is deleted.
5. Stop the service, then export the pseudonymised reviews and refresh the evidence:

   ```sh
   uv run python scripts/export_reviews.py --home PATH
   uv run python scripts/evidence_report.py
   ```

   `evals/reports/reviews.json` holds pseudonymous ids, verdicts, scores and answer digests,
   never comment text. Review it before committing it.
6. Turn confirmed failures (current rejections) into draft evaluation examples with
   `uv run python scripts/export_review_examples.py --home PATH`. It writes
   `<home>/review-examples.yaml`; complete each example and copy it into a dataset by hand.

Reviews live in `<home>/reviews.duckdb`, append-only and hash-chained beside the answer
ledger. Back them up with the ledger.

## Back up and recover

1. Stop the service, standalone MCP processes and any commands writing to the workspace. Let
   active jobs finish or cancel them through their normal job controls first.
2. Take one consistent snapshot of the workspace. Include `ledger.duckdb`, `checkpoints.sqlite`,
   any database sidecar files, the run store, queue, approvals, templates, artefacts and keys.
   Back up externally configured governance and regulatory sources with their version or revision.
3. Restore to the same absolute workspace path with the original account permissions, or test the
   restore on a separate machine at that path. Keep the prior snapshot until validation passes.
4. Verify the ledger chain with `DuckDBLedger.verify_chain()` on the restored ledger. Reopen a
   thread in the console, resolve its evidence, and confirm a pending decision can be recovered
   from the restored checkpoint.

Keep backups encrypted and access-controlled. The compiler cache is rebuildable and can be
managed separately from the audit and restart records.

## Running on Postgres

A team deployment keeps checkpoints, the evidence ledger with its released answers, the job
queue, thread summaries and leases, and review records in Postgres (plan section 12). Set
`AVK_AGENTS_DATABASE_URL` to a `postgresql://` URL to share these stores. With the URL unset,
the service uses its workspace files.

1. Install the extra: `uv sync --locked --extra postgres` (the Compose override below builds
   it into the worker image).
2. Create the schema once per database, and again after an upgrade. The command is idempotent.

   ```sh
   export AVK_AGENTS_DATABASE_URL=postgresql://<owner>@<host>:5432/<database>
   uv run avk-agents db init [--grant <service-login>]
   ```

   It creates the schema `avk_agents`, the role `avk_agents_app`, and the tables listed above,
   and prints what it did. Run it as a user that may create roles
   and schemas. `--grant` lets another login role act as `avk_agents_app`.
3. Start the service with the same URL and a mounted `AVK_AGENTS_SIGNING_KEY_FILE`. On start it
   checks the role and the tables and refuses with "run `avk-agents db init`" if either is
   missing. See [Running several service replicas](#running-several-service-replicas) for the key.

The URL's password never appears in logs or command output; commands show the database as
`user@host:port/database (password set)`. Keep it in the secret store, not in files.

In the database, the service runs ledger, review, thread and queue statements as `avk_agents_app`.
That role may only `INSERT` and `SELECT` on the ledger and review tables. Statement triggers refuse
`UPDATE`, `DELETE` and `TRUNCATE` on them for every role, the owner included. Answers carry row-level security by
entitlement: the service names the caller's products for each request, and a caller sees an
answer only when it may see every product of the evidence recorded for the answer's thread. In production,
connect the service with a login that is a member of `avk_agents_app` and owns nothing: the
owner can disable a trigger. The checkpointer connects as the login itself, because it creates
or migrates its tables on start.

On Windows, psycopg needs the selector event loop. `serve`, `ask` and `db` select it when the
URL is set; the `stdio` transport needs the default loop, so serve the in-process transport.

### Move a workspace into Postgres

Finish any running or paused threads and stop the source service. Initialise the target with
`avk-agents db init`, then copy the workspace:

```sh
uv run avk-agents db copy --from-home /path/to/workspace
```

The ledger and review records move row for row with their sequence numbers and hashes unchanged.
The command verifies the chains end to end, compares the copied summaries to the source, and
checks that every source job is present. Exit 1 means a verification failed or the target already
holds a different chain. A repeated or interrupted copy can continue from a matching prefix.
The report lists active jobs and unfinished threads. Checkpoints and leases stay in the source,
so unfinished threads cannot pick up their work from Postgres. Completed threads retain their
summaries, released answers and events, and can accept a new question.

### Run in Compose with Postgres

The override `agentic/docker/compose.postgres.yaml` adds a pinned `postgres:17.12` service
with a health check, builds the worker image with the `postgres` extra, runs `db init` before
`serve`, and mounts the approval signing key on the service and the MCP image. Supply the
database password and the path to a key file from the environment.

```sh
export AVK_POSTGRES_PASSWORD=<a generated secret>
export AVK_AGENTS_SIGNING_KEY_FILE=/absolute/path/to/approval-signing.key
docker compose -f agentic/docker/compose.yaml -f agentic/docker/compose.postgres.yaml up -d worker
```

### Back up Postgres

Take the workspace snapshot described above and a `pg_dump` of the database at the same time,
with the service stopped. After a restore, check the chains with
`PostgresLedger(url).verify_chain()` and `PostgresReviewStore(url).verify_chain()`, then reopen a
thread. Back up the approval key through the secret store.

## Running several service replicas

Point all replicas to the same Postgres database and schema. Give each live service process a
unique `AVK_AGENTS_REPLICA_ID`, such as a pod name for a one-process pod, or let the service
generate one. The service logs the replica ID when it starts the lease keeper. Clients can list
and reopen threads, stream events, decide cards, and submit follow-up questions through any
replica. The load balancer can route each request independently. Preserve `text/event-stream`
responses and disable proxy buffering for the event endpoint.

While a graph runs, its replica renews the lease every third of its TTL. The default TTL is 30
seconds (`AVK_AGENTS_THREAD_LEASE_SECONDS`). After a crash, the lease expires and a live replica
claims it on its next lease sweep, then continues from the shared checkpoint. A graceful stop
cancels local graph tasks before releasing their leases. An old owner that loses its lease
cancels its graph task and cannot append more stream events under that lease. A waiting card
releases the lease, so the replica receiving the decision takes it. SSE readers reconnect with
the last event ID as `after`. Notifications wake readers on other replicas, and cursor reads
recover events missed during a dropped connection.

Provision one random 32-byte approval signing key for the deployment. With Vault Agent, render
the secret as hex or base64 text into a read-only volume for the service account. With
Kubernetes, mount the same Secret as a file in each pod, for example
`/run/secrets/avk/approval-signing.key`, and set `AVK_AGENTS_SIGNING_KEY_FILE` to that path. Mount
the same key on any separate valuation-engine MCP server that signs or verifies approvals.
The file accepts 32 raw bytes, 64 hex digits, or base64 encoding of 32 bytes. Every service
process requires a readable valid file when the database URL is set. Coordinate rotation across
replicas because outstanding tokens depend on the old key. Keep the file readable only by the
workload that uses it.

Postgres shares reviews and the ledger's online-evaluation scores, so sign-offs and queue flags
are visible across the deployment. The following still use replica-local state or configured
workspace paths:

- Tool-client connections and their caches are process-local. Kernel caches are deployment
  infrastructure and can use a volume keyed by engine build.
- The methodology docs index is built from the replica's checkout. Deploy the same commit and
  index on each docs replica so graph requests resolve the same corpus.
- Tuning experiments retain their workspace store and execution slot. Run and inspect an
  experiment against the same workspace.
- The development issuer keeps its keys and generated client files in its own workspace.
  Production replicas use the organisation's issuer.
- Review exports use the workspace pseudonym key. Export from the same workspace when
  comparing pseudonymised reviewer IDs across reports.
- Templates and governance inputs are deployed configuration. Use the same versions everywhere.
  The run store, catalogue and artefacts are configured independently of shared service state.

## Storing runs in object storage

Stored results are the audit trail: once a run is stored it never changes. A team deployment
keeps them in an S3-compatible bucket, written once, so that one engine worker can ingest a
run and every data-server and engine-server replica can read it (plan section 12). The bucket
holds the stored runs (Parquet, the original CSV files and `run_record.json`, with their
digests), the run inputs captured at ingest, the derived artefacts and their approvals, and the
run specs (the run files the engine executed), so any replica can reproduce and audit a run.
Templates, keys, approvals, the documentation index and the governance records stay in the
workspace.

One setting selects it: `AVK_AGENTS_OBJECT_STORE_URL=s3://<bucket>/<prefix>`. Unset, everything
stays in the workspace folders and nothing changes.

Use a store that supports object lock and conditional writes (`If-None-Match: *`). Suitable
production choices are AWS S3 with object lock, MinIO AIStor, and Ceph RGW (Reef or later, with
object lock enabled on the bucket). The official community `minio/minio` image is no longer
published, so no MinIO image is pinned in this repository.

1. Install the extra: `uv sync --locked --extra objectstore` (the Compose override below builds
   it into the worker image).
2. Create the bucket with **object lock**, which also turns on versioning; object lock can only
   be enabled when the bucket is created. Give it a default retention: **compliance** mode if no
   one, not even an administrator, may remove a stored result before the retention period ends;
   **governance** mode if administrators holding the bypass permission may. For example, on AWS:

   ```sh
   aws s3api create-bucket --bucket <bucket> --object-lock-enabled-for-bucket
   aws s3api put-object-lock-configuration --bucket <bucket> --object-lock-configuration \
     '{"ObjectLockEnabled":"Enabled","Rule":{"DefaultRetention":{"Mode":"COMPLIANCE","Years":7}}}'
   ```

   With MinIO: `mc mb --with-lock <alias>/<bucket>` and
   `mc retention set --default COMPLIANCE 7y <alias>/<bucket>`. Choose the retention period your
   record-keeping policy requires.
3. Grant the service's credentials `s3:GetObject`, `s3:PutObject` and `s3:ListBucket` on the
   bucket and nothing else: the agent layer never deletes, and every write it makes is a
   create-only put.
4. Set the endpoint and credentials with the usual S3 variables: `AWS_ACCESS_KEY_ID`,
   `AWS_SECRET_ACCESS_KEY` (or the platform's workload identity), `AWS_REGION`, and for a
   non-AWS endpoint `AVK_AGENTS_OBJECT_STORE_ENDPOINT` or `AWS_ENDPOINT_URL`. Commands show the
   bucket as `s3://<bucket>/<prefix> at <endpoint> (credentials set)`; the credentials never
   appear in logs, traces or command output. Keep them in the secret store.
5. With Postgres (`AVK_AGENTS_DATABASE_URL`), run `avk-agents db init` again: it adds the run
   manifest table that tells replicas about new runs.

**Write once.** A run is uploaded under its content-addressed id, every object with
`If-None-Match: *`, and its `run_ref.json` last: a run without that commit marker does not exist
to readers. Ingesting a run that is already stored with the same digests changes nothing; the
same run id with other content is refused with an error that says so. Every upload also carries
its SHA-256, which the server checks. If an upload stops before the marker (a worker killed
mid-upload), retrying the same ingest completes it. If the refused content is an abandoned upload
of *other* files for the same run id, the run cannot be stored until those objects are
removed, which governance mode lets an administrator do with the bypass permission.

**Each replica reads a mirror.** The catalogue stays DuckDB over local Parquet. Each replica
keeps a mirror of the runs it has used under its own `AVK_AGENTS_HOME` (`runstore/`,
`artefacts/`, `run-specs/`). A run is fetched the first time a tool names it, and every file is
checked against the run's `files.json` (and the metadata against the run manifest) before the
run becomes visible; a corrupted download is retried and finally refused. Mirrors are caches:
deleting one is always safe, and the next use fetches the runs again and rebuilds the
catalogue. The evidence caches (`evidence-cache.duckdb` and `engine-evidence.sqlite`, with
`evidence-tables/`) also stay per replica. They are derived data: a tool call recomputes an
item from the mirror under the same content-addressed evidence id. An evidence id is cached only
on the replica that computed it, so route one thread's tool calls to one data-server replica
(sticky sessions) or expect it to be recomputed. Replicas use one home path, as the container
images do, because a run file names its inputs by path.

**Refreshed on ingest.** With `AVK_AGENTS_DATABASE_URL` set, the writer adds the run to the run
manifest after its marker, and every replica's catalogue listens for that notification and
fetches and registers the run within a second or two. Without Postgres, replicas list the
bucket's commit markers every `AVK_AGENTS_OBJECT_STORE_REFRESH_SECONDS` (default 60, at least
30). Either way, a tool that names a run this replica has not seen fetches it first.

### Move a workspace into object storage

```sh
uv run avk-agents runstore push --from-home /path/to/workspace
```

The command uploads the workspace's stored runs with their captured inputs, its derived
artefacts with their approvals, and its run specs, with the write-once rules above. A run whose
local copy fails its own verification is not pushed. It then re-hashes everything it pushed in
the bucket and prints a summary as JSON. A repeated or interrupted push continues where it
stopped. It exits 1 on any refusal or mismatch. With Postgres configured, each pushed run is
also recorded in the run manifest. The source workspace is only read.

### Check the bucket

```sh
uv run avk-agents runstore verify
```

Re-hashes every committed run in the bucket against its `files.json` (and the run manifest,
when Postgres is configured), every captured input against its recorded digest, and every
derived artefact against its id. It exits 1 on any mismatch. Run it after a restore and on a
schedule.

### Run in Compose with object storage

The override `agentic/docker/compose.objectstore.yaml` adds an S3 server, a one-shot container
that creates the bucket with object lock, versioning and a 30-day default retention in governance
mode, and the settings for the service, the worker and the MCP servers. The override pins no
server image: set `AVK_S3_IMAGE` to a MinIO-compatible server image and `AVK_S3_CLIENT_IMAGE` to
an image with the MinIO client `mc`, both from your registry and pinned by digest, for example
MinIO AIStor. Supply the password from the environment. Compose refuses to start until all three
are set.

```sh
export AVK_S3_IMAGE=<registry>/<server image>@sha256:<digest>
export AVK_S3_CLIENT_IMAGE=<registry>/<mc image>@sha256:<digest>
export AVK_S3_PASSWORD=<a generated secret>
docker compose -f agentic/docker/compose.yaml -f agentic/docker/compose.objectstore.yaml up -d worker
```

To keep the run manifest in Postgres as well, add `-f agentic/docker/compose.postgres.yaml` before
the object-store override, set `AVK_POSTGRES_PASSWORD`, and build both extras with
`export AVK_EXTRAS="postgres objectstore"`. Against AWS S3 or Ceph RGW, skip the override and set
the variables of its `x-objectstore` block on each service instead.

### Test against a bucket

The contract suite (`tests/runstore`) always runs on the local folder and an in-process bucket.
The `objectstore` marker runs it against a real S3-compatible store: AWS S3, MinIO AIStor or
Ceph RGW. Use a disposable bucket created with object lock. Tests write under a fresh prefix and
never delete, so throw the bucket away afterwards.

```sh
export AVK_AGENTS_TEST_OBJECT_STORE_URL=s3://<test bucket>
export AVK_AGENTS_TEST_OBJECT_STORE_ENDPOINT=<endpoint, unless AWS>
export AWS_ACCESS_KEY_ID=<key> AWS_SECRET_ACCESS_KEY=<secret>
uv run pytest -m objectstore           # add AVK_AGENTS_TEST_POSTGRES_URL and -m "objectstore or postgres"
```

## Inspect traces

Start with the console's thread events, audit checks and evidence drawer. Follow a figure's
provenance to its run and stored output, then inspect job progress when the engine worker is
involved. Keep policy rows, signing keys and approval tokens out of incident reports.

The tracing helper supports `AVK_AGENTS_TRACING=console` and `AVK_AGENTS_TRACING=otlp` in
services that call `configure_tracing`. It redacts spans before export. Check that a demo
question emits redacted spans locally before switching on export. For OTLP/HTTP, point
`OTEL_EXPORTER_OTLP_ENDPOINT` at the collector base URL or set
`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` to the complete traces endpoint.

## Upgrade and rebaseline

Before upgrading from a version without decision receipts, let the queue finish or cancel its jobs.
A job that needed an approval and was still queued has no receipt, so the worker cancels it; submit
it again. The new tables are created on first use. Runs stored earlier keep filling their roles as
`unrecorded` runs. Run `avk-agents demo init` again to designate the runs of an older demo workspace;
runs that are already stored are not repeated. Every replica and engine server needs the same
signing key (`AVK_AGENTS_SIGNING_KEY_FILE`). A receipt signed with another key does not verify.

Take a workspace snapshot before changing the engine or agent layer. Rehearse the upgrade in a
separate workspace, keep the prior engine wheel and repository revision, and check that historic
run references and citations still resolve. From `agentic/`, refresh the non-editable engine
dependency and inspect the baseline:

```sh
uv sync --locked --reinstall-package actuary-valuation-kit
uv run python scripts/rebaseline.py --check
```

The check lists every difference and exits 1 on hard drift in the saved tables, their manifest,
the tolerance policy, or kernel identities recorded for the current machine. Soft drift only
exits 0 with a notice. Use `--strict` for a read-only check that exits 1 on any drift. Wheel
bytes depend on checkout line endings, and kernel identities are recorded per machine.
Review any source or build drift. Changes to saved results or the tolerance policy need
maintainer review before rebaselining. For an accepted baseline change, run
`uv run python scripts/rebaseline.py` and keep the generated diff with the reproduction evidence.
From `agentic/` on POSIX, with an external scratch directory and the shared settings above:

```sh
uv run python scripts/reproduce_demo.py run "$AVK_REPRO_DIR" --lock "$AVK_AGENTS_ENGINE_LOCK"
uv run python scripts/reproduce_demo.py verify "$AVK_REPRO_DIR"
uv run python scripts/reproduce_demo.py report "$AVK_REPRO_DIR" --evidence docs/m0-evidence.md
```

Use the same cache and `--lock` setting when running these phases on Windows. The verify phase
compares with the saved demo under the engine parity policy. Run the agent checks and
`uv run avk-agents evals --target all --out <report.json>` against the invented demo workspace.
Use `--planted-books` when running the engine-backed driver evaluation and keep the shared lock
configured. Retain the report with the release evidence. Index the upgraded revision and warm
the kernels before switching the service to the new build.

### Refresh the milestone evidence

After reviewing an evaluation report for inclusion in the repository, save it as
`evals/reports/latest.json`. From `agentic/`, regenerate and check the Markdown together with
the report. The check compares the generated text against the saved JSON and runs in agent CI.

```sh
uv run python scripts/evidence_report.py
uv run python scripts/model_card.py
uv run python scripts/evidence_report.py
uv run python scripts/evidence_report.py --check
uv run python scripts/model_card.py --check
uv run python scripts/cut_release.py --check
```

The [M1–M3 evidence](m1-m3-evidence.md) records the report revision, collection time, measured
results and outstanding criteria. The second evidence generation checks approvals against
the refreshed card. Keep reviewer sign-offs, governance decisions and results from
successive releases with the release records.

## Cutting a release

Start with a clean, committed candidate under `agentic/`. Generate a full evaluation report
at that revision using the invented demo workspace and the shared engine lock settings.
Write it under the ignored `evals/reports/local/` directory to keep the checkout clean.
Once evaluation finishes, the release operator can record the attempt from `agentic/`.

```sh
uv run python evals/run_evals.py --target all --planted-books --asymmetry-books --out evals/reports/local/candidate.json
uv run python scripts/cut_release.py --version 1.0.0 --report evals/reports/local/candidate.json
```

Use a new dotted decimal version that sorts after the latest attempt. The cut command checks the
report commit against HEAD and records the committed dataset digests and recomputed threshold
verdicts in `evals/releases/<version>.json`. It exits 1 for unmet or unverified thresholds.
A missed or unverified 100% metric also marks the snapshot blocked. Keep that snapshot as
evidence and use a later version for the next attempt. Retain the source report with the
release evidence. The [§14 narrative reviews](m1-m3-evidence.md#14--evaluation-thresholds)
still require a calibrated judge and pairwise comparison.

Run `scripts/cut_release.py --check` to verify every snapshot against the policy and datasets at
its evaluated commit. An accurate blocked snapshot passes this record check. M3 requires
the two latest attempts to meet every configured release threshold. Refresh the milestone
evidence and model card after recording a snapshot. The card's change log lists the
agent-layer commits from the previous snapshot to the latest one, so it changes only when a
snapshot is recorded. Release and approval records and generated evidence documents are
excluded from it.

## Recording model approval

The model governance approver reviews the [model card](model-card.md) and supporting evidence,
registers the agent layer in the model inventory, and records the decision in
[`model-approvals.yaml`](model-approvals.yaml). Start with a current card committed at the
reviewed revision. From `agentic/`, run the following to verify the card and obtain the
full commit and the card's SHA-256 digest.

```sh
uv run python scripts/model_card.py --check
git rev-parse HEAD
uv run python -c "from pathlib import Path; from avk_agents.evals.release_evidence import CARD, text_digest; print(text_digest(Path(CARD)))"
```

Replace the empty YAML list with the first entry or append an entry to the existing list.
Use these fields with the inventory decision's actual values.

```yaml
- approver_role: "<role>"
  date: YYYY-MM-DD
  inventory_id: "<inventory ID>"
  commit: "<full approved commit>"
  model_card_sha256: "<64 lowercase hexadecimal characters>"
```

Run `uv run python scripts/evidence_report.py` and confirm that **Model governance** shows
**Pass** before committing the approval and refreshed evidence. The row checks the approved
commit against HEAD history and the digest against the current card. A changed card needs
a matching approval. The digest treats checkout line endings as LF.

## Tuning the agent layer

In Agent Console, open **Workspace → Tuning** (`#/tuning`) to inspect the active settings.
Search by setting, value or source, and use **Copy path** to locate the definition. The same
read-only inventory is available at `GET /api/tuning`. It shows which prompts, model settings,
limits, registries and evaluation thresholds are in effect. Credential rows show presence only.

From `agentic/`, refresh the showcase snapshot with
`uv run python web/scripts/record_fixtures.py --tuning-only`. This records the offline demo
world in process without running the engine. Then rebuild the console and showcase.

## Prepare the single-file showcase

From `agentic/web/`, build and test the HTML on the installed Chrome. In PowerShell, set
`$env:PLAYWRIGHT_CHANNEL = 'chrome'` before running `npm run test:showcase`.

```sh
npm ci
npm run build:showcase
PLAYWRIGHT_CHANNEL=chrome npm run test:showcase
```

Open `dist-showcase/index.html` from disk or use it as the claude.ai showcase page. Keep the
HTML as a single build artifact. It bundles the recorded invented demo threads, fonts, styles
and scripts, and runs fully inside the frame. The host can set `data-theme="light"` or
`data-theme="dark"` on `<html>`. Otherwise the page follows the visitor's colour preference.
The JSON controls offer a Copy button and show selectable text when clipboard access is blocked.
The browser spec checks both themes, zero network requests, and the artifact limits of under
16 MiB and fewer than 300 distinct `data:` URIs. Leave `dist-showcase/` out of version control.

## Trying a change

Open **Tuning → Try a change** on the live console as an admin. Select a setting, enter its
trial value, choose **World (offline)** and start the experiment. Open the completed comparison
to see the baseline and variant next to each other. Expand **Example comparison** for changes
to expectation verdicts, audit verdicts, latency and recorded tokens. **Promote** displays
the exact patch to copy into a normal review.

From `agentic/`, run the same comparison from a YAML spec:

```sh
uv run avk-agents experiment run /path/to/spec.yaml --home /path/to/workspace
```

The command prints the experiment directory. It returns 0 for no regression, 1 for a
regression and 2 for a rejected or failed run. Keep alternate prompt files beside the spec.
Offline runs exercise the deterministic graph; use `--live-model` on an invented demo to
exercise prompt and model overrides, and check the narrative with a reviewer. To try compute
resource caps, select a CLI engine target and set `AVK_AGENTS_ENGINE_LOCK` to the shared lock
file. Keep the kernel cache outside the checkout as for other engine runs.

See [Tuning experiments](interfaces.md#10-tuning-experiments-wp15-plan-11-m3-14-and-15-r11) for the YAML schema, supported
overrides and report fields.

## Online evaluation

The service scores each answer after it is released or refused, with the evaluation suite's
label-free checks: numeric fidelity and traceability (A1 to A4 replayed from the ledger and the
answer re-rendered), privacy, citation validity (A10), and latency and model tokens against the
question class's budget in `evals/thresholds.yaml`. Scoring runs after the answer is published
and never delays or changes it. Each answer gets one record in the ledger table
`online_scores`; the [interfaces](interfaces.md#online-evaluation-wp20-plan-14-and-15-r9)
describe the fields.

Set the sample rates in the service environment before starting it. Both take a decimal from 0
to 1 and show, read-only, under **Tuning → Evaluation**.

| Variable | Local default | Production |
| --- | --- | --- |
| `AVK_AGENTS_ONLINE_SAMPLE_RATE` | `1.0` (score every answer) | `0.1` (score one answer in ten) |
| `AVK_AGENTS_ONLINE_REVIEW_SAMPLE_RATE` | `0.0` | The share of answers reviewers can take on beyond the flagged ones |

An answer with an audit warning, or selected for review, is scored whatever the sample rate.

**Working the queue.** As a reviewer or admin, open **Review**. The **Online quality** panel
shows each check's pass rate over the last 25, 100 or 500 scored answers against its release
threshold, and how many answers wait. Latency and model tokens are met when each question
class's median is within its budget, so one slow answer fails its own check but not
necessarily the class. **Flagged by online evaluation** lists the answers that failed a check
or were sampled for review, oldest first, with their reasons and a reason filter. Review them
with the usual rubric. A `reject` is a confirmed failure: stop the service and run
`uv run python scripts/export_review_examples.py --home <workspace>` to write it as a draft
example to `<workspace>/review-examples.yaml`, then complete the draft by hand before copying
it into a dataset.

**Failures.** A scorer error is logged with the answer id only and recorded as `not_scored`;
the panel counts them. A failure to store a score is logged. On shutdown the service waits up
to 30 seconds for pending scores; an answer whose scoring was cut short has no record.

### Nightly experiment on a self-hosted runner

`scripts/nightly_experiment.py` runs the evaluation datasets against the real model provider
through the experiment runner (see [Tuning the agent layer](#tuning-the-agent-layer)). The
live model runs only the variant; the baseline is the runner's cached offline evaluation of the
same commit. The report pairs the variant with the latest release snapshot in
`evals/releases/` that was not blocked (aggregate metrics), or with the offline baseline
(metrics and every example) when there is none.

Give the runner a dedicated workspace with invented demo data only, the provider credential,
the shared engine lock and the kernel cache in its environment, for example in
`/srv/avk-nightly/env`:

```sh
ANTHROPIC_API_KEY=...            # from the runner's secret store, never the checkout
AVK_AGENTS_ENGINE_LOCK=/srv/avk-work/engine.lock
AVK_CACHE_DIR=/srv/avk-work/kernel-cache
NUMBA_CACHE_DIR=/srv/avk-work/kernel-cache/numba
```

Then add a cron line (02:00 runner time):

```cron
0 2 * * * cd /srv/avk/agentic && set -a && . /srv/avk-nightly/env && set +a && uv run --locked python scripts/nightly_experiment.py --home /srv/avk-nightly/home >> /srv/avk-nightly/nightly.log 2>&1
```

By default the run covers the `world`, `workspace`, `planted_books` and `asymmetry_books`
targets; repeat `--target` to choose fewer. The engine targets take the shared engine lock for
each engine run. `--model-provider` overrides the configured provider; `offline` runs the
deterministic fake models, which checks the runner without a credential or model cost:

```sh
uv run python scripts/nightly_experiment.py --model-provider offline --target world --home <dir>
```

The script writes `report.json` and `pairwise.json` under `<home>/experiments/<id>/` and prints
their location. It exits 0 when nothing regressed, 1 on a regression and 2 when the experiment
failed. Without the provider's credential it prints `skipped: model provider credentials not
set` and exits 0. It never prints a credential: credential values in its own and the runner's
output are replaced with `[credential]`. No scheduled or pull-request workflow runs it.
