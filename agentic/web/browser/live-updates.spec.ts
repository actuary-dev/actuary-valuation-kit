import { expect, test, type Page } from "@playwright/test";
import catalog from "../src/mocks/fixtures/catalogue.json" with { type: "json" };
import recordings from "../src/mocks/fixtures/threads.json" with { type: "json" };

// The live console on answers this spec gives from the recordings.
type RecordedRun = { run_id: string; purpose?: string | null; valuation_date?: string | null; engine_build?: string };
const runs = catalog.runs as RecordedRun[];
const answer = (page: Page) => page.locator("p").filter({ hasText: /The primary driver is the/ });
const readable = (date: string) => new Date(date).toLocaleDateString("en-GB",
  { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const movement = /Change in UL total reserve, reserving basis.*30,587,985\.31/;

test("unkeyed appendix metadata is never attributed to a saved run", async ({ page }) => {
  const thread = structuredClone(recordings.threads[0]);
  const answer = thread.answer!;
  const savedId = "run_1234567890abcdef";
  const engine = runs.find((run) => run.purpose && run.valuation_date)!;
  const item = thread.evidence.find((entry) => entry.evidence_id === answer.appendix[0].evidence_id)!;
  item.provenance.run_ids = [savedId, engine.run_id];
  answer.appendix[0].run_ids = item.provenance.run_ids;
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
  await expect(producing).toContainText(readable(engine.valuation_date!));
  await expect(saved).not.toContainText(readable(engine.valuation_date!));
  await expect(saved).not.toContainText(engine.engine_build!);
  await dialog.getByText("Recorded appendix metadata").click();
  await expect(dialog.locator("details").filter({ hasText: "Recorded appendix metadata" })).toContainText(readable(engine.valuation_date!));
});

test("a live thread updates when another caller resumes a pending decision", async ({ page }) => {
  const completed = recordings.threads[0];
  const summary = { ...completed.summary, status: "awaiting_human", verdict: null };
  const id = summary.thread_id;
  const paused = { ...completed, summary, answer: null, pending: recordings.threads[1].pending };
  let resumed = false;
  const cursors: string[] = [];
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
