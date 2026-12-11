import { expect, test, type Page } from "@playwright/test";
import catalog from "../src/mocks/fixtures/catalogue.json" with { type: "json" };
import recordings from "../src/mocks/fixtures/threads.json" with { type: "json" };

// The fixtures are recordings of the live service on the demo workspace (scripts/record_fixtures.py).
type RecordedRun = { run_id: string; purpose?: string | null; valuation_date?: string | null; engine_build?: string };
const runs = catalog.runs as RecordedRun[];
const official = (which: string) => runs.find((run) => run.purpose?.startsWith(`Official ${which} valuation of the UNIT_LINKED`))!;
const released = /The primary driver is the/;
// The released sentence, not the activity payloads that also quote it.
const answer = (page: Page) => page.locator("p").filter({ hasText: released });
// Q1: closing 1,031,299,785.20 - opening 1,000,711,799.89 = 30,587,985.31.
const movement = /Change in UL total reserve, reserving basis.*30,587,985\.31/;

test.beforeEach(async ({ page }) => {
  await page.route((url) => url.pathname.startsWith("/api/"), (route) => route.abort());
});

test("inspect released figures, sources, plan and audit by keyboard", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Demo data", { exact: true })).toBeVisible();
  await expect(answer(page)).toBeVisible();
  await page.screenshot({ path: "screenshots/01-workspace-light.png", fullPage: true });
  const evidence = page.getByRole("button", { name: movement });
  await evidence.focus();
  await expect(page.getByRole("tooltip")).toContainText("ul.total_reserve");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toContainText("Engine build");
  await expect(page.getByRole("dialog")).toContainText("Arguments");
  await page.screenshot({ path: "screenshots/02-evidence-light.png" });
  await page.keyboard.press("Escape");
  await expect(evidence).toBeFocused();
  await page.getByRole("button", { name: "Open citation 1" }).first().click();
  await expect(page.getByRole("dialog")).toContainText("Reserves and floors");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Task plan" }).click();
  await expect(page.getByLabel("Task dependency graph")).toContainText("Depends on t1, t2");
  await page.screenshot({ path: "screenshots/03-task-plan-light.png" });
  await page.getByRole("button", { name: "Audit", exact: true }).click();
  await expect(page.getByText("Reasoning review")).toBeVisible();
});

test("role-gated approvals and demo SSE replay", async ({ page }) => {
  await page.goto("/#/approvals");
  const override = page.locator(".approval-card").filter({ hasText: "Approve an override for t4" });
  await expect(override.getByText("Switch to the reviewer role to make this decision.")).toBeVisible();
  await page.getByRole("button", { name: /Switch role/ }).click();
  await page.getByRole("combobox", { name: "Role", exact: true }).selectOption("reviewer");
  await page.getByRole("button", { name: "Switch identity" }).click();
  await expect(override.getByRole("button", { name: "Approve", exact: true })).toBeEnabled();
  await page.screenshot({ path: "screenshots/04-approvals-light.png", fullPage: true });
  await override.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(override).toHaveCount(0);
  await page.getByRole("link", { name: "Ask & threads" }).click();
  await page.getByRole("link", { name: "New thread" }).click();
  await page.getByRole("button", { name: /primary driver behind the increased reserves/ }).click();
  await expect(page.getByRole("textbox", { name: "Ask a valuation question" })).toBeFocused();
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByLabel("Thread activity")).toContainText("Question received");
  await expect(answer(page)).toBeVisible();
});

test("recorded delta and waterfall closure are shown in the catalogue", async ({ page }) => {
  await page.goto("/#/runs");
  await page.getByRole("link", { name: "Official IFRS 17 roll-forward of the demo book (UNIT_LINKED)" }).click();
  await expect(page.getByRole("heading", { name: "CSM roll-forward" })).toBeVisible();
  await expect(page.getByText("Largest group residual").first()).toContainText("0");
  await page.screenshot({ path: "screenshots/05-csm-light.png", fullPage: true });
  await page.getByRole("button", { name: "Compare runs" }).click();
  const a = page.getByRole("combobox", { name: "Run A", exact: true });
  const b = page.getByRole("combobox", { name: "Run B", exact: true });
  await a.selectOption(official("opening").run_id);
  await b.selectOption(official("closing").run_id);
  await page.getByRole("button", { name: "Compare", exact: true }).click();
  // 1,031,299,785.20 − 1,000,711,799.89 = 30,587,985.31 from the recorded comparison.
  await expect(page.getByRole("region", { name: "Run comparison" })).toContainText("30,587,985.31");
  await expect(page.getByRole("region", { name: "Run comparison" })).toContainText("Different");
  await page.getByRole("button", { name: "AoC waterfall" }).click();
  await expect(page.getByRole("heading", { name: "AoC waterfall" })).toBeVisible();
});

test("browse evidence exports and inspect an insufficient-evidence audit", async ({ page }) => {
  await page.goto("/#/records");
  await page.getByRole("button", { name: "Evidence", exact: true }).click();
  await page.getByRole("textbox", { name: "Search records" }).fill("data roll-forward");
  await expect(page.getByRole("region", { name: "Evidence records" })).toContainText("31,025,860.90");
  const downloaded = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export JSON" }).click();
  expect((await downloaded).suggestedFilename()).toBe("avk-evidence.json");
  await page.getByRole("link", { name: "Audit reports" }).click();
  await page.getByRole("combobox", { name: "Thread", exact: true }).selectOption("missing-term-measure");
  await expect(page.getByText("Audit pending")).toBeVisible();
  await page.getByRole("link", { name: "Open thread" }).click();
  await expect(page.locator("p").filter({ hasText: /no reserving-basis reserve measure for TERM/ })).toBeVisible();
});

test("mobile dark layout keeps the thread and activity within the viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "Use dark theme" }).click();
  await expect(answer(page)).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  const chart = page.locator(".waterfall-scroll").first();
  expect(await chart.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
  await page.screenshot({ path: "screenshots/06-workspace-mobile-dark.png", fullPage: true });
});

test("desktop and icon rails cover the full page and stay pinned on scroll", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/");
  await expect(answer(page)).toBeVisible();
  const sidebar = page.locator(".sidebar");
  const rail = sidebar.locator("..");
  for (const [width, railWidth] of [[1280, 213], [1000, 58]]) {
    await page.setViewportSize({ width, height: 720 });
    if (width === 1000) await page.getByRole("button", { name: "Use dark theme" }).click();
    const background = await sidebar.evaluate((element) => getComputedStyle(element).backgroundColor);
    await expect(rail).toHaveCSS("background-color", background);
    expect((await rail.boundingBox())?.height).toBe((await page.locator(".app-shell").boundingBox())?.height);
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
    const bounds = await sidebar.boundingBox();
    expect(bounds).toMatchObject({ width: railWidth, height: 720 });
    expect(Math.abs(bounds!.y)).toBeLessThanOrEqual(1);
  }
});

test("methodology, measures, jobs, capabilities and service information load", async ({ page }) => {
  await page.goto("/#/methodology");
  await page.getByRole("textbox", { name: "Search methodology" }).fill("reserves and floors");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.getByRole("button", { name: "Reserves and floors" }).first().click();
  await expect(page.getByRole("dialog")).toContainText("Unit reserve");
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "Measures", exact: true }).click();
  await page.getByRole("link", { name: "UL total reserve, reserving basis" }).click();
  await page.getByRole("combobox", { name: "Run to inspect" }).selectOption(official("opening").run_id);
  await expect(page.getByRole("button", { name: /UL total reserve, reserving basis.*1,000,711,799\.89/ })).toBeVisible();
  await page.getByRole("link", { name: "Jobs", exact: true }).click();
  await expect(page.getByRole("region", { name: "Jobs" })).toContainText(catalog.jobs[0].job_id);
  await page.getByRole("link", { name: "Capabilities", exact: true }).click();
  await expect(page.getByRole("region", { name: "Product capabilities" })).toContainText("Unit Linked");
  await page.getByRole("link", { name: "About", exact: true }).click();
  await expect(page.getByText("methodology-docs", { exact: true })).toBeVisible();
});

test("external questions await reviewer release before the answer is visible", async ({ page }) => {
  await page.goto("/#/ask/new");
  await page.getByRole("button", { name: /Why is capital decreasing/ }).click();
  await page.getByRole("checkbox", { name: "External release review" }).check();
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("link", { name: "Review decision" })).toBeVisible();
  await expect(page.getByText(/Under IFRS 17 the CSM fell/)).toHaveCount(0);
  const threadUrl = page.url();
  await page.getByRole("link", { name: "Review decision" }).click();
  await page.getByRole("button", { name: /Switch role/ }).click();
  await page.getByRole("combobox", { name: "Role", exact: true }).selectOption("reviewer");
  await page.getByRole("button", { name: "Switch identity" }).click();
  const requestedRelease = page.locator(".approval-card").filter({ hasText: "Review external release" });
  await requestedRelease.getByRole("button", { name: "Release answer", exact: true }).click();
  await expect(requestedRelease).toHaveCount(0);
  await page.goto(threadUrl);
  await expect(page.getByText(/Under IFRS 17 the CSM fell/)).toBeVisible();
  // CSM roll-forward: 73,177,495.48 opening, 68,404,362.47 closing.
  await expect(page.getByRole("button", { name: /CSM roll-forward: opening, all groups, 73,177,495\.48/ })).toBeVisible();
});

test("unkeyed appendix metadata is never attributed to a saved run", async ({ page }) => {
  const thread = structuredClone(recordings.threads[0]);
  const answer = thread.answer!;
  const savedId = "run_1234567890abcdef";
  const engine = runs.find((run) => run.purpose && run.valuation_date)!;
  const item = thread.evidence.find((entry) => entry.evidence_id === answer.appendix[0].evidence_id)!;
  item.provenance.run_ids = [savedId, engine.run_id];
  answer.appendix[0].run_ids = item.provenance.run_ids;
  await page.unrouteAll();
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === "/api/info") return route.fulfill({ json: catalog.info });
    if (pathname === "/api/threads") return route.fulfill({ json: [thread.summary] });
    if (pathname.endsWith("/events")) return route.fulfill({ json: [] });
    if (pathname === `/api/threads/${thread.summary.thread_id}`) return route.fulfill({ json: thread });
    if (pathname === `/api/evidence/${item.evidence_id}`) {
      return route.fulfill({ json: { item, appendix: answer.appendix[0] } });
    }
    if (pathname === "/api/runs") return route.fulfill({ json: [engine] });
    if (pathname === `/api/runs/${engine.run_id}`) {
      return route.fulfill({ json: catalog.descriptions.find((entry) => entry.run_id === engine.run_id) });
    }
    if (pathname === `/api/runs/${savedId}`) return route.fulfill({
      json: { run_id: savedId, kind: "saved_reference", run_type: "Valuation",
        products: ["UNIT_LINKED"], valuation_date: null, status: "completed", tables: [], settings: {} },
    });
    return route.fulfill({ status: 404, json: { detail: "Fixture endpoint not found" } });
  });
  await page.goto("/");
  await expect(page.getByText("Live service", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: movement }).click();
  const dialog = page.getByRole("dialog");
  const saved = dialog.locator(".inset.stack").filter({ hasText: savedId });
  const producing = dialog.locator(".inset.stack").filter({ hasText: engine.run_id });
  await expect(producing).toContainText(engine.valuation_date!);
  await expect(saved).not.toContainText(engine.valuation_date!);
  await expect(saved).not.toContainText(engine.engine_build!);
  await dialog.getByText("Recorded appendix metadata").click();
  await expect(dialog.locator("details").filter({ hasText: "Recorded appendix metadata" })).toContainText(engine.valuation_date!);
});

test("a live thread updates when another caller resumes a pending decision", async ({ page }) => {
  const completed = recordings.threads[0];
  const summary = { ...completed.summary, status: "awaiting_human", verdict: null };
  const id = summary.thread_id;
  const paused = { ...completed, summary, answer: null, pending: recordings.threads[1].pending };
  let resumed = false;
  const cursors: string[] = [];
  await page.unrouteAll();
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/info") return route.fulfill({ json: catalog.info });
    if (url.pathname === "/api/threads") return route.fulfill({ json: [resumed ? completed.summary : summary] });
    if (url.pathname === `/api/threads/${id}`) return route.fulfill({ json: resumed ? completed : paused });
    if (url.pathname === `/api/threads/${id}/events`) {
      const after = url.searchParams.get("after") ?? "0";
      const entries = recordings.events["reserve-movement"];
      const first = { ...entries[0], seq: 1, kind: "interrupt", message: "Waiting for another caller" };
      const final = { ...entries.at(-1), seq: 2, kind: "answer", message: "Answer released" };
      const recorded = (resumed ? [first, final] : [first]).filter((entry) => entry.seq > Number(after));
      if (!route.request().headers().accept.includes("text/event-stream")) return route.fulfill({ json: recorded });
      cursors.push(after);
      return route.fulfill({ contentType: "text/event-stream",
        body: recorded.map((entry) => `id: ${entry.seq}\ndata: ${JSON.stringify(entry)}\n\n`).join("") });
    }
    return route.fulfill({ status: 404, json: { detail: "Fixture endpoint not found" } });
  });
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Review decision" })).toBeVisible();
  await expect(page.getByText("Waiting for another caller", { exact: true })).toBeVisible();
  resumed = true;
  await expect(answer(page)).toBeVisible();
  expect(cursors).toContain("1");
});
