import { expect, test } from "@playwright/test";
import catalogue from "../src/mocks/fixtures/catalogue.json" with { type: "json" };
import threads from "../src/mocks/fixtures/threads.json" with { type: "json" };
import type { OnlineQueueItem, OnlineScores, ReviewRecord } from "../src/api/types";

test("a reviewer checks online quality, filters the queue and rejects a flagged answer", async ({ page }) => {
  const olderThread = threads.threads.find((thread) => thread.summary.thread_id === "reserve-movement")!;
  const newerThread = threads.threads.find((thread) => thread.summary.thread_id === "capital-bases")!;
  const makeItem = (thread: typeof olderThread, date: string, reason: OnlineQueueItem["reasons"][number]): OnlineQueueItem => ({
    answer_id: thread.answer!.answer_id, answer_sha256: "a".repeat(64),
    thread_id: thread.summary.thread_id, question: thread.summary.question, requester_id: "demo-analyst",
    status: "answered", verdict: "pass", created_at: date, section: "annotation",
    flags: [], current: null, reviews: 0, reasons: [reason],
  });
  const older = makeItem(olderThread, "2026-12-10T00:00:00Z", "numeric_fidelity");
  const newer = makeItem(newerThread, "2026-12-11T00:00:00Z", "sampled_for_review");
  const metric = { passed: 2, total: 2, rate: 1, threshold: 1, within_budget: null };
  const metrics: OnlineScores["metrics"] = {
    numeric_fidelity: { passed: 1, total: 2, rate: 0.5, threshold: 1, within_budget: null },
    traceability: metric, privacy: metric, citation_validity: metric,
    // One answer over its own budget, but the class median within it: the budget is met.
    latency: { passed: 1, total: 2, rate: 0.5, threshold: null, within_budget: true },
    model_tokens: { passed: 0, total: 0, rate: null, threshold: null, within_budget: null },
  };
  let review: ReviewRecord | null = null;
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const selected = [olderThread, newerThread].find((thread) =>
      url.pathname === `/api/answers/${thread.answer!.answer_id}`
      || url.pathname === `/api/threads/${thread.summary.thread_id}`);
    if (selected) return route.fulfill({ json: url.pathname.startsWith("/api/answers/") ? selected.answer : selected });
    if (url.pathname.startsWith("/api/online/")) expect(request.headers()["x-avk-role"]).toBe("reviewer");
    switch (url.pathname) {
      case "/api/info": return route.fulfill({ json: catalogue.info });
      case "/api/online/scores": return route.fulfill({
        json: { window: Number(url.searchParams.get("window")), scored: 2, not_scored: 0, metrics },
      });
      case "/api/online/queue": return route.fulfill({
        json: { waiting: review ? 1 : 2, items: review ? [newer] : [older, newer] },
      });
      case "/api/reviews/queue": return route.fulfill({
        json: { items: [{ ...older, current: review, section: review ? "reviewed" : "annotation" }, newer],
          released: 2, reviewed: Number(Boolean(review)), signed_off: 0 },
      });
      case "/api/reviews":
        if (request.method() === "POST") {
          const body = request.postDataJSON();
          expect(body).toMatchObject({ answer_id: older.answer_id, verdict: "reject", failure: "wrong_number" });
          review = { ...body, review_id: "review-online", reviewer_id: "local-user",
            requester_id: older.requester_id, created_at: "2026-12-12T00:00:00Z", supersedes: null };
          return route.fulfill({ status: 201, json: review });
        }
        return route.fulfill({ json: review && url.searchParams.get("answer_id") === older.answer_id ? [review] : [] });
      default: return route.fulfill({ status: 404 });
    }
  });

  await page.goto("/#/review");
  await expect(page.getByRole("heading", { name: "Online quality" })).toHaveCount(0);
  await page.getByRole("button", { name: /Switch role/ }).click();
  await page.getByRole("dialog").getByRole("combobox", { name: "Role" }).selectOption("reviewer");
  await page.getByRole("button", { name: "Switch identity", exact: true }).click();

  const panel = page.getByRole("region", { name: "Online quality" });
  await expect(panel).toContainText("2 waiting for annotation");
  const numeric = panel.getByRole("row", { name: /Numeric fidelity/ });
  // One pass and one failure give a 50% rate against a 100% target.
  await expect(numeric).toContainText("50%");
  await expect(numeric).toContainText("100%");
  await expect(numeric).toContainText("Below target");
  const latency = panel.getByRole("row", { name: /Latency budget/ });
  await expect(latency).toContainText("Class median within budget");
  await expect(latency).toContainText("Met");
  await expect(panel.getByRole("row", { name: /Model token budget/ })).toContainText("No observations");
  const changeWindow = page.waitForRequest((request) => request.url().includes("/online/scores?window=25"));
  await panel.getByLabel("Scored answers to include").selectOption("25");
  await changeWindow;

  const flagged = page.getByRole("region", { name: "Flagged by online evaluation" });
  await expect(flagged.getByRole("link").first()).toContainText(older.question);
  await flagged.getByLabel("Filter by online reason").selectOption("numeric_fidelity");
  await expect(flagged.getByRole("link")).toHaveCount(1);
  await flagged.getByRole("link").click();
  for (const criterion of ["Clarity", "Caveats", "No over-claiming", "Overall"]) {
    await page.getByRole("radiogroup", { name: criterion }).getByRole("radio", { name: "2" }).click();
  }
  await page.getByRole("radio", { name: "Reject", exact: true }).click();
  await page.getByLabel("Failure category").selectOption("wrong_number");
  await page.getByRole("button", { name: "Record review" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Review recorded: Reject" })).toBeVisible();
  await expect(flagged).toContainText("No answers match this reason.");
  await expect(panel).toContainText("1 waiting for annotation");
});
