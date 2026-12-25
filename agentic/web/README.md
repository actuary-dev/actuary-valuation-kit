# AVK Agent Console

From `agentic/web`, run `npm ci`, then `npm run dev`. Vite uses port 5174 and
proxies `/api` to the local AVK service at `127.0.0.1:8770`. Start the service
with `avk-agents serve` from `agentic`. The live console checks `/api/info` and
retries automatically with capped backoff, on window focus, and when the
browser comes online. During a disconnect the current screen stays readable
and shows when it last verified contact. Sending resumes after reconnection.
[State machines](STATES.md) lists every state and what the reader sees in it.

Set `VITE_MOCK=1` before starting Vite to use the recorded sample. Showcase builds
always use the sample. Both display a permanent Sample data banner and send
no requests to the service. Live builds exclude the recording.

The role switcher sets the service's development identity headers. The service
authorises each action. Unsent questions and run choices are stored by user,
workspace and thread in this browser tab. The browser removes idle drafts and
identity after 30 minutes. Switching identity or selecting **Sign out of this
browser** clears the drafts and cached results. The theme is saved separately.
If the service changes workspaces, the console retains draft question text and
clears earlier selections and cached results.

In **Results explorer**, select an opening and closing valuation for one
product. The composer previews the selection included with the question, and
**Remove** omits it from the request. A follow-up without a selection retains
the service's bound pair. Answer turns display the valuations recorded on the answer.

## Checks and builds

- `npm run typecheck` and `npm test` check the client, renderer links and demo records.
- `npm run test:browser` exercises the demo in a browser. Set `PLAYWRIGHT_CHANNEL=chrome`
  to use installed Chrome. The browser suite saves screenshots under `screenshots/`.
- `npm run build` writes the package assets to `../src/avk_agents/service/static/`.
  Run `npm run check:bundle -- <live-build-directory>` to check for recorded sample content.
- `npm run build:showcase` writes `dist-showcase/index.html` with bundled fonts,
  styles, scripts and forced demo mode. Open it directly from disk. Run `npm run test:showcase`
  with installed Chrome after building it to check the walkthroughs, sandbox and themes.

The fixtures are recordings of the live service, kept compressed in `src/mocks/recordings`.
The npm scripts, Vite and Playwright unpack them into `src/mocks/fixtures`, which git ignores;
`npm run unpack` does it alone. `web/scripts/record_fixtures.py`
runs the service in process on the demo workspace that `avk-agents demo init`
builds, asks the walkthroughs and the other threads through the HTTP API, and
records the catalogue the same way (see the script for the labelled edits:
stable thread slugs, a scripted advisory critic for the qualified answer, a
planted book for the compute card, and `<workspace>` for the workspace path in
run settings, which names the recording machine's user).
From `agentic/`, `uv run python web/scripts/record_fixtures.py --check`
validates them against the wire schemas and checks their consistency; without
`--check` it records them again (this runs the engine for approved compute).

With the service running on the demo workspace (`avk-agents serve`),
`AVK_LIVE=1 npx playwright test browser/live.spec.ts` drives the console against
it with no mocked routes. The other specs need no service. Playwright starts one
console with the recorded sample and one in live mode, whose specs answer the API
calls themselves. They use ports 5174 and 5175, or `PLAYWRIGHT_PORT` and the one
after it. `PLAYWRIGHT_CHANNEL=chrome` (or `msedge`)
uses an installed browser.

## WP8 integration

The client follows `docs/interfaces.md` §§7–8. It uses fetch for the event stream
so reconnects send both the selected identity and the `after` sequence cursor.
HTTP and stream errors stay visible when the service has already been selected.

- The approval envelope allows open payload fields. The demo uses
  `interpretations` and `default` for scope, `spec`, `spec_diff`,
  `cost_estimate` and `artefact_digests` for compute, `assumption_diff` for
  overrides, and `answer` and `audit` for release. Resume sends `value.choice`
  or `value.spec` when applicable.
- For AoC, the console reads a stored `Waterfall` from
  `AnswerRecord.extra.aoc_waterfall`. Store total steps and closure with empty
  `group_by` and `groups` for this record. The governance redactor removes
  nested `name` fields from answer extras. The CSM view uses the roll-forward
  endpoint and supports full group details. Both use server-supplied values,
  residuals and closure verdicts.
- Citations use the docs search endpoint and open only a result whose path,
  anchor and revision match the recorded citation. A direct passage lookup
  would allow opening citations that fall outside the search results.
- Full answer records use the retained draft and appendix to associate
  renderer-formatted amounts with their evidence IDs. Keep the retained draft
  in the answer response for unambiguous links, including when distinct
  evidence items render to the same value.
