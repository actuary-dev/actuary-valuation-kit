import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { scopeKey, scopeStatus, usable, type RunScope } from "@/api/scopes";
import type { RunDetail } from "@/api/types";
import { useConnection } from "@/store/connection";
import { emptyDraft, useStudio } from "@/store/studio";
import { Comparability, CompareScreen } from "./Compare";
import { RunTab } from "./Operations";
import { currencyText, RunReview, ScopeFacts, timeText, useReview } from "./RunReview";

const scope = (workspace: string, change: Partial<RunScope> = {}): RunScope => ({
  id: `id-${workspace}`,
  state: "ready",
  stage: "",
  workspace,
  run_file: "valuation.json",
  label: "",
  created: "2026-01-01T00:00:00+00:00",
  changes: [],
  digest: workspace.repeat(40).slice(0, 64),
  scope: {
    run_type: "StressCapital",
    products: ["TERM"],
    valuation_date: "2025-12-31",
    projection_term: 30,
    currency: "GBP",
    currencies: { TERM: "GBP" },
    bases: { TERM: ["reserving", "be"] },
    policies: { TERM: 120 },
    paths: { TERM: { count: 1, measure: "deterministic", sha256: "" } },
    cases: ["Base"],
    stresses: [],
    inputs: {},
    case_inputs: {},
    outputs: { per_policy_month: false, aggregate_only: false, scenario_summary: false },
    build: { build_id: "0.1.0+abc", version: "0.1.0", source_sha256: "" },
  },
  summaries: [],
  notes: [],
  work: null,
  timing: null,
  approval: { digest: "", by: "A. Reviewer", at: "2026-01-01T00:00:00+00:00" },
  stale: [],
  error: "",
  ...change,
});

let root: Root | undefined;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("fetch", () => new Promise(() => undefined)); // only the given data is shown
});
afterEach(() => {
  act(() => root?.unmount());
  root = undefined;
  vi.unstubAllGlobals();
});

function render(node: React.ReactNode, data: [unknown[], unknown][]) {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } });
  for (const [key, value] of data) client.setQueryData(key, value);
  act(() => root?.unmount());
  const page = document.createElement("div");
  root = createRoot(page);
  act(() => root!.render(<QueryClientProvider client={client}>{node}</QueryClientProvider>));
  return page.innerHTML;
}

const books: [unknown[], unknown] = [["workspaces"], { workspaces: ["a", "b"].map((id) => ({ id, name: `Book ${id}`, folder: `C:/${id}` })) }];
const launch = (...scopes: RunScope[]) =>
  render(<RunTab places={{ store: "s", register: "r" }} onLaunched={() => undefined} />, [books, ...scopes.map((s): [unknown[], unknown] => [scopeKey(s.workspace, s.run_file), { scope: s }])]);
const launchButton = (html: string) => /<button[^>]*>(?:(?!<button).)*Launch job<\/button>/.exec(html)![0];

describe("launching the run set up here", () => {
  beforeEach(() => {
    useConnection.setState({ state: "online" });
    const saved = { revision: 1, state: "saved" as const };
    useStudio.setState({
      workspace: "a",
      runFile: "valuation.json",
      drafts: { "a::valuation.json": { ...emptyDraft(), settings: { Projection_Term: 12 } } },
      saved: { "a::valuation.json": saved, "b::valuation.json": saved },
    });
  });

  it("follows the workspace: the first one's approval never launches the second", () => {
    const first = launch(scope("a"), scope("b", { approval: null }));
    expect(first).toContain("Book a");
    expect(launchButton(first)).not.toContain('disabled=""');
    useStudio.getState().setWorkspace("b", "valuation.json");
    const second = launch(scope("a"), scope("b", { approval: null }));
    expect(second).toContain("Book b");
    expect(second).not.toContain("Book a");
    expect(second).not.toContain("C:/a");
    expect(launchButton(second)).toContain('disabled=""');
  });

  it("is closed by an edit, a stale check, or a governed approval without a name", () => {
    expect(launchButton(launch(scope("a", { stale: ["The setup was edited."] })))).toContain('disabled=""');
    const nameless = launch(scope("a", { approval: { digest: "", by: "", at: "" } }));
    expect(launchButton(nameless)).toContain('disabled=""');
    expect(nameless).toContain("needs a name");
    useStudio.getState().updateDraft((d) => ({ ...d, settings: { Projection_Term: 13 } }));
    expect(launchButton(launch(scope("a")))).toContain('disabled=""');
  });
});

describe("the review", () => {
  it("drops a refused approval once a new check passes", async () => {
    const stale = "Input files changed after this check: a.csv.";
    let changed = false; // the file is edited between the first check and its approval
    vi.stubGlobal("fetch", async (url: string) => {
      const refused = url.endsWith("/approve");
      changed = refused || (changed && url.includes("?"));
      const current = scope("a", { approval: null, stale: changed ? [stale] : [] });
      const body = refused ? { detail: `${stale} Check and approve it again.` } : url.includes("?") ? { scope: current } : current;
      return new Response(JSON.stringify(body), { status: refused ? 409 : 200 });
    });
    useConnection.setState({ state: "online" });
    useStudio.setState({ workspace: "a", runFile: "valuation.json", drafts: {}, saved: { "a::valuation.json": { revision: 1, state: "saved" } } });
    useReview.setState({ open: true });
    render(<RunReview />, [[scopeKey("a", "valuation.json"), { scope: scope("a", { approval: null }) }]]);
    const settle = () => act(() => new Promise((done) => setTimeout(done, 20)));
    const press = async (name: string) => {
      act(() => Array.from(document.querySelectorAll("button")).find((b) => b.textContent === name)!.click());
      await settle();
    };
    const alerts = () => Array.from(document.querySelectorAll("[role=alert]")).map((e) => e.textContent);
    await settle();
    await press("Approve only");
    expect(alerts()).toEqual([stale]); // said once
    await press("Check again");
    expect(alerts()).toEqual([]);
    useReview.setState({ open: false });
  });
});

describe("the review of an approved scope", () => {
  const settle = () => act(() => new Promise((done) => setTimeout(done, 20)));
  const find = (name: string) => Array.from(document.querySelectorAll("button")).find((b) => b.textContent === name);
  afterEach(() => useReview.setState({ open: false }));
  const review = async (approval: RunScope["approval"], answer: (url: string) => Promise<Response>) => {
    const asked: string[] = [];
    const current = scope("a", { approval });
    vi.stubGlobal("fetch", (url: string) => {
      asked.push(url);
      return url.includes("?") ? Promise.resolve(new Response(JSON.stringify({ scope: current }), { status: 200 })) : answer(url);
    });
    useConnection.setState({ state: "online" });
    useStudio.setState({ workspace: "a", runFile: "valuation.json", drafts: {}, saved: { "a::valuation.json": { revision: 1, state: "saved" } } });
    useReview.setState({ open: true, by: "" });
    render(<RunReview />, [[scopeKey("a", "valuation.json"), { scope: current }]]);
    await settle();
    return asked;
  };

  it("runs it without approving it a second time", async () => {
    const asked = await review({ digest: "", by: "A. Reviewer", at: "2026-01-01T00:00:00+00:00" }, () => Promise.resolve(new Response(JSON.stringify({ run: { id: "r1" }, job: {} }), { status: 200 })));
    act(() => find("Run as approved")!.click());
    await settle();
    expect(asked.some((url) => url.endsWith("/approve"))).toBe(false);
    expect(asked).toContain("/api/runs");
    expect(useStudio.getState().openRun).toBe("r1");
  });

  it("takes one action at a time", async () => {
    await review(null, () => new Promise(() => undefined));
    act(() => find("Approve and run")!.click());
    await settle();
    for (const name of ["Approve only", "Approve and run", "Check again"]) expect(find(name)!.disabled).toBe(true);
  });
});

describe("a check", () => {
  it("can be used only while it is complete and current", () => {
    expect(usable(scope("a"))).toBe(true);
    expect(usable(scope("a", { stale: ["Input files changed."] }))).toBe(false);
    expect(usable(scope("a", { state: "checking" }))).toBe(false);
    expect(usable(null)).toBe(false);
  });

  it("is named the same on every screen, and an interrupted one is not called failed", () => {
    const saved = { revision: 1, state: "saved" as const };
    expect(scopeStatus(null, saved)).toBe("unchecked");
    expect(scopeStatus(scope("a", { state: "interrupted" }), saved)).toBe("halted");
    expect(scopeStatus(scope("a", { state: "failed" }), saved)).toBe("uncheckable");
    expect(scopeStatus(scope("a", { state: "failed", stale: ["Edited"] }), saved)).toBe("changed");
    expect(scopeStatus(scope("a", { approval: null }), saved)).toBe("checked");
    expect(scopeStatus(scope("a"), saved)).toBe("approved");
    expect(scopeStatus(scope("a"), { revision: 1, state: "unsaved" })).toBe("saving");
    expect(scopeStatus(scope("a"), { revision: 1, state: "refused", problem: "" })).toBe("unsaved");
  });

  it("states the run a time is judged from, or that there is none", () => {
    expect(timeText(scope("a"))).toContain("No completed run");
    const text = timeText(scope("a", { timing: { low: 10, high: 25, run: "r", label: "Year end", seconds: 10, policy_months: 40000 } }));
    expect(text).toContain("Between 10.0 s and 25.0 s");
    expect(text).toContain("“Year end”");
    expect(text).toContain("40,000 policy-months");
  });
});

describe("a case with its own inputs", () => {
  const body = {
    ...scope("a").scope!,
    currency: null,
    case_inputs: { Rebased: { inputs: { policies_term: { sha256: "", format: null, role: "policies" } }, policies: { TERM: 7 }, currencies: { TERM: "USD" } } },
  };

  it("shows the policies and the currency it is valued with", () => {
    const html = render(<ScopeFacts body={body} digest={"a".repeat(64)} />, []);
    expect(html).toContain("7 policies of Term");
    expect(html).toContain("policies_term");
    expect(currencyText(body)).toBe("GBP (Term), USD (Term in Rebased)");
  });

  it("is not taken for a stated currency when none is known", () => {
    expect(currencyText({ ...body, currencies: { TERM: null }, case_inputs: {} })).toBe("");
  });
});

describe("comparing runs in different currencies", () => {
  const run = (id: string, reserve: number) =>
    ({
      run: { id, label: id, status: "completed", run_type: "Valuation", created: "2026-01-01T00:00:00" },
      changes: [],
      run_file: {},
      files: [],
      audits: [],
      headline: [{ product: "TERM", case: "Base", file: "f.csv", step: 1, measure: "m", statistic: "single", scenarios: 1, values: { reserve } }],
    }) as unknown as RunDetail;
  const pair = (blocked: boolean) => ({
    checks: [{ aspect: "Currency", status: blocked ? "differs" : "same", effect: blocked ? "block" : "", a: "GBP", b: blocked ? "USD" : "GBP", detail: "Amounts in different currencies cannot be subtracted." }],
    review: 0,
    blocked,
    digest: "d",
  });
  const screen = (blocked: boolean) => {
    useStudio.setState({ compare: ["a", "b"] });
    const runs = [run("a", 100), run("b", 175)];
    return render(<CompareScreen />, [[["runs"], { runs: runs.map((r) => r.run) }], [["run", "a"], runs[0]], [["run", "b"], runs[1]], [["pair", "a", "b"], pair(blocked)]]);
  };

  it("shows both amounts and no difference", () => {
    expect(screen(false)).toContain(">75<");
    const html = screen(true);
    expect(html).toContain(">100<");
    expect(html).toContain(">175<");
    expect(html).not.toContain(">75<");
    expect(html).toContain("differences are not shown");
  });

  it("shows what each run's own case does when their base is the same", () => {
    useStudio.setState({ compare: ["a", "b"] });
    const runs = [run("a", 100), run("b", 100)];
    const add = (at: number, name: string, reserve: number) => runs[at].headline.push({ ...runs[at].headline[0], case: name, file: `${name}.csv`, values: { reserve } });
    add(0, "deaths_up", 90);
    add(1, "interest_down", 130);
    const html = render(<CompareScreen />, [[["runs"], { runs: runs.map((r) => r.run) }], [["run", "a"], runs[0]], [["run", "b"], runs[1]], [["pair", "a", "b"], pair(false)]]);
    expect(html).toContain("No change");
    expect(html).toContain("Deaths up (A)");
    expect(html).toContain("(10");
    expect(html).toContain("Interest down (B)");
    expect(html).toContain("+30");
  });

  it("marks the aspect that blocks", () => {
    const html = render(<Comparability a="a" b="b" />, [[["pair", "a", "b"], pair(true)]]);
    expect(html).toContain(">blocks<");
  });
});
