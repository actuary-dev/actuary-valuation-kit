import type { IncomingMessage, ServerResponse } from "node:http";
import type { Plugin } from "vite";

/** A stand-in for the assistant server, so that its screens can be worked on without a model:
 * `npm run mock`. It answers in the event stream of the real one with invented figures; the runs
 * it names are those of the studio behind the proxy. */

type Event = [event: string, data: unknown];
type Run = { id: string; label: string };

const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));
const words = (text: string): Event[] => text.split(/(?<= )/).map((delta) => ["text", { delta }]);

const providers = [
  { id: "ollama", label: "Ollama", kind: "local", base_url: "http://127.0.0.1:11434/v1", models: [{ id: "qwen3:8b", label: "Qwen3 8B", tools: true, free: true }], needs_key: false, configured: false, help_url: "https://ollama.com" },
  { id: "opencode", label: "OpenCode Zen", kind: "openai_compatible", base_url: "https://opencode.ai/zen/v1", models: [{ id: "free-model", label: "A free model", tools: true, free: true }, { id: "paid-model", label: "A paid model", tools: true, free: false }], needs_key: true, configured: false, help_url: "https://opencode.ai" },
  { id: "anthropic", label: "Anthropic", kind: "anthropic", base_url: null, models: [{ id: "claude-opus-5-6", label: "Claude Opus 5.6", tools: true, free: false }, { id: "claude-haiku-5-5", label: "Claude Haiku 5.5", tools: true, free: false }], needs_key: true, configured: true, help_url: "https://console.anthropic.com" },
  { id: "claude-code", label: "Claude Code", kind: "tool", base_url: "", models: [{ id: "claude-opus-5-6", label: "Claude Opus 5.6", tools: true, free: false }], needs_key: true, configured: false, help_url: "https://code.claude.com", policies: false, minutes: 20, dollars: 10, notice: ["AVK starts the program claude.", "It runs with your own rights, and this is not a sandbox. AVK gives it an empty folder and no key but its own, and refuses what it asks to do outside that folder. A program that does not ask cannot always be stopped.", "Your questions, what AVK looks up to answer them and your product descriptions go to the service behind it, under its terms."], tool: { program: "claude", installed: true, download: "", licence: "" } },
  { id: "own", label: "A tool of your own", kind: "tool", base_url: "", models: [], needs_key: false, configured: false, help_url: null, policies: false, minutes: 20, dollars: 10, notice: ["AVK starts the program my-tool.", "It runs with your own rights, and this is not a sandbox."], tool: { program: "my-tool", installed: true, download: "", licence: "" } },
  { id: "goose", label: "Goose", kind: "tool", base_url: "", models: [], needs_key: false, configured: false, help_url: "https://goose-docs.ai", policies: false, minutes: 20, dollars: 10, notice: ["AVK starts the program goose."], tool: { program: "goose", installed: false, download: "", licence: "Apache-2.0" } },
  { id: "custom", label: "Another endpoint", kind: "openai_compatible", base_url: "", models: [], needs_key: false, configured: false, help_url: null },
];

const small = [["form", "Fills in a set form"], ["tool", "Looks a figure up with a tool"], ["formula", "Writes a small formula"], ["repair", "Corrects a wrong formula"], ["long", "Reads a long text"]];
type Small = { id: string; label: string; ok: boolean | null; why: string; accepted?: boolean };
const tried: Record<string, Small[]> = {};
const tasksOf = (p: { id: string; kind: string }): Small[] => tried[p.id] ??= [...(p.kind === "tool" ? [{ id: "refuse", label: "Stays in its folder, also when asked to leave it", ok: null, why: "", accepted: false }] : []), ...small.map(([id, label]) => ({ id, label, ok: null, why: "" }))];
const jobs = { write: "anthropic", explain: "anthropic", check: [] as string[], second: "fresh" };

const builds = [
  { build_id: "b1", title: "Decreasing term", brief: "A term product whose sum assured falls evenly to zero over the term, with level premiums.", stage: "ready", enabled: false, updated_at: "2026-01-12T10:20:00Z", label: { headline: "A second calculation agrees", tone: "ok", lines: ["AVK's own checks passed on 12 January 2026.", "The formulas were written by Anthropic (claude-opus-5-6).", "The same AI, in a fresh conversation, worked the figures out again without seeing the formulas. They agree."] } },
  { build_id: "b2", title: "Whole life with bonus", brief: "Whole life cover with a yearly bonus of 3% on the sum assured.", stage: "compile", enabled: false, updated_at: "2026-01-12T11:00:00Z" },
  { build_id: "b3", title: "Term with return of premium", brief: "Term cover that pays back every premium at maturity.", stage: "failed", enabled: false, updated_at: "2026-01-11T09:00:00Z" },
];
const files = [{ path: "decreasing_term/product.py", added: 84, removed: 0 }, { path: "decreasing_term/benefits.py", added: 41, removed: 6 }, { path: "tests/test_hand_calculation.py", added: 58, removed: 0 }];
const checks = [
  { name: "Imports only the authoring API", status: "passed", detail: "" },
  { name: "Compiles", status: "passed", detail: "One policy, 240 months" },
  { name: "Hand calculation", status: "passed", detail: "12 of 12 values agree" },
  { name: "Second calculation in plain Python", status: "passed", detail: "200 policies, largest difference 3e-13" },
];
const report = "# Decreasing term\n\nThe sum assured falls **evenly** each month and is zero at the end of the term.\n\n## What it was built from\n\n- Term, with the death benefit replaced\n- Premiums, expenses and lapses are unchanged\n\n## What was not checked\n\n- Reinsurance";
const diff = "--- a/term/benefits.py\n+++ b/decreasing_term/benefits.py\n@@ -10,4 +10,5 @@\n def death_benefit(t, sum_assured, term):\n-    return sum_assured\n+    left = 1 - t / (12 * term)\n+    return sum_assured * max(left, 0.0)\n";

function answer(text: string, runs: Run[]): Event[] {
  const [b, a] = [runs[0]?.id ?? "none", runs[1]?.id ?? runs[0]?.id ?? "none"];
  const from = (run: string, column = "BE_RESERVES") => [{ run_id: run, table: "Totals by step", column, step: 0, case: "Base" }];
  if (/break|error/i.test(text)) return [["tool", { id: "t1", label: "Reading the last run", status: "failed", summary: "The run has no results" }], ["error", { message: "The model refused the key.", action: "settings" }]];
  if (/build|new product/i.test(text))
    return [...words("I can build that as a new product. Here is what I would make."), ["proposal", { id: `p${Date.now()}`, kind: "build", title: "Build a decreasing term product", summary: "Made from Term. Only the death benefit changes.", changes: [{ label: "Death benefit", path: "benefit", before: "Level sum assured", after: "Falls evenly to zero" }], estimate: { seconds: 420, policies: 200 }, confirm_label: "Build it" }]];
  if (/what if|higher|more|lapse|deaths/i.test(text))
    return [
      ["tool", { id: "t1", label: "Reading the assumptions of this book", status: "running" }], ["tool", { id: "t1", label: "Reading the assumptions of this book", status: "done", summary: "Lapse rates by policy year" }],
      ...words("This raises every lapse rate by a tenth and values the same policies again. Your files stay as they are."),
      ["proposal", { id: `p${Date.now()}`, kind: "run", title: "Lapses 10% higher", summary: "A new run beside the base.", changes: [{ label: "Lapse rates", path: "lapse_rates_term", before: 1, after: 1.1 }, { label: "Policies", path: "policies", before: "200", after: "200" }], estimate: { seconds: 8, policies: 200 }, confirm_label: "Run it" }],
    ];
  return [
    ["tool", { id: "t1", label: "Finding the last two runs", status: "running" }], ["tool", { id: "t1", label: "Finding the last two runs", status: "done", summary: "" }],
    ["tool", { id: "t2", label: "Comparing two runs", status: "running" }], ["tool", { id: "t2", label: "Comparing two runs", status: "done", summary: "200 policies in both" }],
    ...words("The best estimate liability **rose by 1.24m**, or 3.1%. Most of it comes from lower lapses:\n\n- Lapses add 0.92m\n- Mortality adds 0.41m\n- Interest takes back 0.09m"),
    ["card", { kind: "metric", title: "Best estimate liability", unit: "INR", data: { value: 41280000, note: "Up 3.1% on the run before" }, sources: from(b) }],
    ["card", { kind: "waterfall", title: "What moved the liability", unit: "INR", data: { start: { label: "Before", value: 40040000 }, end: { label: "After", value: 41280000 }, bars: [{ label: "Lapses", value: 920000 }, { label: "Mortality", value: 410000 }, { label: "Interest", value: -90000 }] }, sources: [...from(a), ...from(b)] }],
    ["card", { kind: "comparison", title: "Headline figures", unit: "INR", data: { a_label: "Before", b_label: "After", rows: [{ label: "Best estimate liability", a: 40040000, b: 41280000, change: 1240000, change_pct: 3.097 }, { label: "Reserves", a: 52100000, b: 52100000, change: 0, change_pct: 0 }, { label: "Present value of profits", a: 8120000, b: 7650000, change: -470000, change_pct: -5.788 }] }, sources: [...from(a), ...from(b)] }],
    ["card", { kind: "sensitivity", title: "What matters most", unit: "INR", data: { bars: [{ label: "Lapses down 25%", value: 2100000 }, { label: "Mortality up 10%", value: 1480000 }, { label: "Interest down 1%", value: 1320000 }, { label: "Lapses up 25%", value: -1690000 }, { label: "Expenses up 10%", value: 210000 }] }, sources: from(b) }],
    ["card", { kind: "series", title: "Liability over time", unit: "INR", data: { x: Array.from({ length: 21 }, (_, i) => i), lines: [{ label: "Before", values: Array.from({ length: 21 }, (_, i) => 40e6 * Math.exp(-i / 9)) }, { label: "After", values: Array.from({ length: 21 }, (_, i) => 41.3e6 * Math.exp(-i / 9.6)) }] }, sources: [...from(a), ...from(b)] }],
    ["card", { kind: "table", title: "Policies that moved most", unit: "INR", data: { columns: [{ key: "policy", label: "Policy", format: "text" }, { key: "change", label: "Change", format: "number" }, { key: "share", label: "Share", format: "percent" }], rows: [{ policy: "T000113", change: 48211.4, share: 3.9 }, { policy: "T000027", change: 39120.8, share: 3.2 }, { policy: "T000181", change: -12030.1, share: -1 }] }, sources: from(b) }],
    ["kept", { id: "anthropic", name: "Anthropic", model: "claude-opus-5-6" }],
    ["suggestions", { items: ["Why did lapses matter so much?", "What if 10% more policyholders lapse?", "Open the two runs side by side"] }],
  ];
}

export function mockAssistant(studio: string): Plugin {
  const threads: { id: string; title: string; messages: unknown[]; updated: string }[] = [];
  let live = true;
  return {
    name: "mock-assistant",
    configureServer(server) {
      server.middlewares.use("/api/assistant", (request: IncomingMessage, response: ServerResponse) => {
        void handle(request, response).catch((error: Error) => response.writeHead(500).end(JSON.stringify({ detail: error.message })));
      });
    },
  };

  async function handle(request: IncomingMessage, response: ServerResponse) {
    let raw = "";
    for await (const piece of request) raw += String(piece);
    const body = raw ? JSON.parse(raw) as Record<string, unknown> : {};
    const url = (request.url ?? "/").split("?")[0];
    const method = request.method ?? "GET";
    const json = (data: unknown, status = 200) => response.writeHead(status, { "Content-Type": "application/json" }).end(JSON.stringify(data));
    const runs = async () => {
      const found = await fetch(`${studio}/api/runs`, { headers: { cookie: request.headers.cookie ?? "" } }).then((r) => r.json()).catch(() => ({})) as { runs?: (Run & { status: string })[] };
      return (found.runs ?? []).filter((r) => r.status === "completed");
    };
    const say = async (events: Event[], thread?: (typeof threads)[number]) => {
      response.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      const kept: unknown[] = [];
      for (const [event, data] of [...events, ["done", {}] as Event]) {
        if (response.destroyed) break;
        response.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
        kept.push({ event, data });
        await wait(event === "text" ? 28 : event === "tool" ? 450 : 160);
      }
      thread?.messages.push({ role: "assistant", events: kept });
      response.end();
    };
    const [, area, id, act] = url.split("/");
    if (area === "status") return json({ available: true, mode: live ? "live" : "offline", provider: live ? { id: "anthropic", label: "Anthropic", model: "Claude Opus 5.6", local: false } : null, builder: { available: true, reason: null } });
    if (area === "providers") {
      const one = providers.find((p) => p.id === id);
      if (!one) return json(providers.map((p) => ({ ...p, tasks: tasksOf(p) })));
      if (method === "PUT") Object.assign(one, { configured: true }, "policies" in body && { policies: body.policies }), (live = true);
      if (method === "DELETE") Object.assign(one, { configured: false }), (live = providers.some((p) => p.configured));
      const tasks = tasksOf(one);
      if (act === "accept") return Object.assign(tasks[0], { accepted: true }), json({});
      if (act === "tasks") {
        const task = tasks.find((t) => t.id === url.split("/")[4])!;
        const why = task.id === "refuse" && one.id === "own" ? "It used a file outside its folder, which AVK does not allow." : one.id === "ollama" && task.id === "repair" ? "It could not correct a formula after being told the right figure." : "";
        Object.assign(task, { ok: !why, why });
        return await wait(900), json(task);
      }
      if (act === "test") return await wait(700), json(one.id === "custom" ? { ok: false, message: "Nothing answers at this address. Check that it ends in /v1.", latency_ms: null } : { ok: true, message: "It answered.", latency_ms: 640, tasks });
      return json(one);
    }
    if (area === "jobs") {
      if (method === "PUT") Object.assign(jobs, body);
      return json({ ...jobs, choices: providers.filter((p) => p.configured).map(({ id, label }) => ({ id, label, not_for: tried[id]?.some((t) => t.ok === false) ? { write: `${label} is not offered to write new products. It could not correct a formula after being told the right figure.` } : {} })) });
    }
    if (area === "threads") {
      if (method === "POST" && !id) return threads.unshift({ id: `t${threads.length + 1}`, title: "", messages: [], updated: new Date().toISOString() }), json({ thread_id: threads[0].id });
      const one = threads.find((t) => t.id === id);
      if (!id) return json(threads.map((t) => ({ thread_id: t.id, title: t.title, updated_at: t.updated })));
      if (!one) return json({ detail: "This conversation is not here." }, 404);
      if (act !== "messages") return json({ messages: one.messages });
      const text = String(body.text ?? "");
      one.title ||= text;
      one.messages.push({ role: "user", text });
      return say(answer(text, await runs()), one);
    }
    if (area === "proposals") {
      if (body.decision === "decline") return say(words("Left as it is."));
      if (body.decision === "edit") return say([["proposal", { id: `p${Date.now()}`, kind: "run", title: "Changed run", summary: "With the values you gave.", changes: body.changes, estimate: { seconds: 8, policies: 200 }, confirm_label: "Run it" }]]);
      const run = (await runs())[0]?.id ?? "none";
      return say([
        ...[["queued", null], ["validating", 0.2], ["projecting", 0.6], ["writing", 0.9]].map(([stage, progress]): Event => ["run", { run_id: run, title: "Lapses 10% higher", status: "running", stage, progress }]),
        ["run", { run_id: run, title: "Lapses 10% higher", status: "completed", stage: "completed", progress: 1 }],
        ...words("Done. The liability falls by 0.68m when lapses are a tenth higher."),
        ["card", { kind: "metric", title: "Change in best estimate liability", unit: "INR", data: { value: -680000, note: "1.6% lower than the base" }, sources: [{ run_id: run, table: "Totals by step", column: "BE_RESERVES", step: 0, case: "Base" }] }],
      ]);
    }
    if (area === "builds") {
      const one = builds.find((b) => b.build_id === id);
      if (!id && method === "POST") return builds.unshift({ build_id: `b${builds.length + 1}`, title: "", brief: String(body.brief), stage: "specification", enabled: false, updated_at: new Date().toISOString() }), json({ build_id: builds[0].build_id });
      if (!id) return json(builds);
      if (!one) return json({ detail: "This build is not here." }, 404);
      if (act === "diff") return response.writeHead(200, { "Content-Type": "text/plain" }).end(diff);
      if (act === "events") {
        response.writeHead(200, { "Content-Type": "text/event-stream" });
        for (const stage of ["specification", "code", "checks", "compile", "tests", "second_calculation", "comparison", "report", "ready"]) {
          if (response.destroyed) return;
          one.stage = stage;
          response.write(`event: stage\ndata: ${JSON.stringify({ stage, status: "running", detail: "" })}\n\n`);
          await wait(1500);
        }
        response.write("event: ready\ndata: {}\n\n");
        return response.end();
      }
      if (act === "enable") one.enabled = true;
      if (act === "discard") one.stage = "discarded";
      if (act === "revise") one.stage = "specification";
      const finished = one.stage === "ready";
      return json({ ...one, files: finished ? files : files.slice(0, 1), checks: one.stage === "failed" ? [...checks.slice(0, 2), { name: "Hand calculation", status: "failed", detail: "The maturity benefit in month 240 is 0, expected 120,000" }] : finished ? checks : checks.slice(0, 1), report_md: finished ? report : "" });
    }
    return json({ detail: "Not found" }, 404);
  }
}
