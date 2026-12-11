import { expect, test, type Page } from "@playwright/test";

// The live service (WP8): no route mocking. Start the service on the demo workspace first:
//   avk-agents serve            (127.0.0.1:8770, AVK_AGENTS_HOME set to the demo workspace)
//   AVK_LIVE=1 npx playwright test browser/live.spec.ts
// The offline graph answers in about half a minute. The workspace's chains are stored, so a
// submission deduplicates to them with no compute card (plan section 5); the tests allow several
// minutes each.
test.skip(!process.env.AVK_LIVE, "Set AVK_LIVE=1 with `avk-agents serve` running on 127.0.0.1:8770.");
test.setTimeout(240_000);

async function ask(page: Page, suggestion: RegExp) {
  await page.goto("/#/ask/new");
  await expect(page.getByText("Live service", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: suggestion }).click();
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByLabel("Thread activity")).toContainText("Question received");
}

async function decide(page: Page, title: RegExp, button: string) {
  await page.getByRole("link", { name: "Review decision" }).click({ timeout: 120_000 });
  // The link opens this thread's card, highlighted among any others still waiting.
  const card = page.locator(".approval-card.selected-card");
  await expect(card).toContainText(title);
  await card.getByRole("button", { name: button, exact: true }).click();
  await expect(card).toHaveCount(0);
  await page.goBack();
}

test("the live service answers Q2 after the scope is confirmed", async ({ page }) => {
  await ask(page, /Why is capital decreasing/);
  await decide(page, /scope|reading|interpretation/i, "Confirm scope");
  await expect(page.getByText("Audit verdict", { exact: true })).toBeVisible({ timeout: 180_000 });
  const answer = page.getByLabel("Answer", { exact: true });
  await expect(answer.getByRole("heading", { name: "Answer", exact: true })).toBeVisible();
  await expect(answer).toContainText("cross-basis bridge");
  await page.screenshot({ path: "screenshots/live-01-q2.png", fullPage: true });
  await answer.locator("button.evidence-chip").first().click();
  await expect(page.getByRole("dialog")).toContainText("run_");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Audit", exact: true }).click();
  await expect(page.getByLabel("Audit", { exact: true })).toContainText("A10");
});

test("the live service answers Q1 from the stored chain and draws its waterfall", async ({ page }) => {
  await ask(page, /primary driver behind the increased reserves/);
  await expect(page.getByText("Audit verdict", { exact: true })).toBeVisible({ timeout: 180_000 });
  const answer = page.getByLabel("Answer", { exact: true });
  await expect(answer).toContainText("primary driver is the");
  await expect(answer.getByText("Analysis of change").first()).toBeVisible();
  await page.screenshot({ path: "screenshots/live-02-q1.png", fullPage: true });
});

test("runs, measures, jobs, methodology and service information load live", async ({ page }) => {
  await page.goto("/#/runs");
  await expect(page.getByText("Live service", { exact: true })).toBeVisible();
  await expect(page.getByRole("main")).toContainText("Valuation");
  await page.getByRole("link", { name: "Measures", exact: true }).click();
  await expect(page.getByRole("link", { name: "UL total reserve, reserving basis" })).toBeVisible();
  await page.getByRole("link", { name: "Jobs", exact: true }).click();
  await expect(page.getByRole("region", { name: "Jobs" })).toContainText("completed");
  await page.getByRole("link", { name: "Methodology", exact: true }).click();
  await page.getByRole("textbox", { name: "Search methodology" }).fill("stress capital");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByRole("main")).toContainText("docs/products/");
  await page.getByRole("link", { name: "About", exact: true }).click();
  await expect(page.getByText("methodology-docs", { exact: true })).toBeVisible();
  await page.screenshot({ path: "screenshots/live-03-about.png", fullPage: true });
});
