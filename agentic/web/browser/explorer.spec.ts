import { existsSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

const recordedViews = existsSync(new URL("../src/mocks/fixtures/views.json", import.meta.url));
const checks = (page: Page) => page.getByLabel("Orchestration").last();
const board = (page: Page) => page.getByRole("region", { name: "Results board" });

async function ask(page: Page, question: RegExp, external = false) {
  await page.getByRole("link", { name: "New thread" }).click();
  await page.getByRole("button", { name: question }).click();
  if (!question.source.includes("primary driver")) {
    const remove = page.getByRole("button", { name: "Remove", exact: true });
    if (await remove.isVisible()) await remove.click();
  }
  if (external) await page.getByRole("checkbox", { name: "External release review" }).check();
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(checks(page)).toBeVisible();
}

async function reviewAndVerify(page: Page, question: RegExp) {
  await ask(page, question, true);
  // Q1's stored chain can deduplicate. External review supplies a real release decision.
  await expect(page.getByText("A reviewer or admin can decide.", { exact: true })).toBeVisible({ timeout: 120_000 });
  await page.getByRole("button", { name: /switch role/i }).click();
  await page.getByRole("dialog").getByLabel("Role").selectOption("reviewer");
  await page.getByRole("button", { name: "Switch identity", exact: true }).click();
  await expect(page.getByRole("button", { name: "Release answer", exact: true })).toBeVisible({ timeout: 120_000 });
  await page.getByRole("button", { name: "Release answer", exact: true }).click();
  await expect(page.getByRole("button", { name: "Release answer", exact: true })).toHaveCount(0);
  await expect(checks(page)).toContainText("Pass", { timeout: 120_000 });
  await checks(page).getByText("Audit A1–A10", { exact: true }).click();
  await expect(checks(page).getByText("A10", { exact: true })).toBeVisible();
}

async function openFigureAndPin(page: Page) {
  const figure = page.locator(".explorer-conversation button.evidence-chip").first();
  await figure.click();
  const provenance = page.getByRole("dialog");
  await expect(provenance).toContainText("Engine build");
  await expect(provenance).toContainText("Input digests");
  await provenance.getByRole("button", { name: "Ask about this" }).click();
  await expect(page.getByRole("textbox", { name: "Continue this thread" })).toHaveValue(/Explain ul\.total_reserve/);
  await expect(page.locator(".explorer-composer")).toContainText("Opening");
  await expect(page.locator(".explorer-composer")).toContainText("Closing");
  await figure.click();
  await provenance.getByRole("button", { name: "Pin figure" }).click();
  await expect(board(page).getByLabel("First answer")).toHaveValue(/.+/);
}

test("mock explorer reviews Q1, opens provenance and compares pinned answers", async ({ page }) => {
  const extraRequests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/")) extraRequests.push(request.url());
  });
  await page.route((url) => url.pathname.startsWith("/api/"), (route) => route.abort());
  await page.goto("/#/explore");
  await expect(page.getByText("Sample data", { exact: true })).toBeVisible();
  await reviewAndVerify(page, /primary driver behind the increased reserves/);
  await board(page).getByRole("button", { name: "Movement", exact: true }).click();
  await expect(board(page).getByLabel("Aligned movement charts")).toBeVisible();
  await expect(board(page).getByText("Residual", { exact: true }).first()).toBeVisible();
  await openFigureAndPin(page);
  await expect(board(page).getByLabel("Second answer")).toHaveValue(/.+/);
  await page.getByRole("button", { name: "Pin answer chart", exact: true }).click();
  await expect(board(page).getByLabel("Aligned movement charts")).toBeVisible();
  await board(page).getByRole("button", { name: "Sensitivities", exact: true }).click();
  if (recordedViews) {
    await expect(board(page).getByLabel("Mirrored shock ladder")).toBeVisible();
    await board(page).getByLabel("All recorded shock results").locator("button").first().click();
    await expect(page.getByRole("dialog")).toContainText("Engine build");
    await page.keyboard.press("Escape");
  } else {
    await expect(board(page).getByText("No recorded view", { exact: true })).toBeVisible();
  }
  await board(page).getByRole("button", { name: "Bases", exact: true }).click();
  await expect(recordedViews ? board(page).getByLabel("Basis balances and movements") :
    board(page).getByText("No recorded view", { exact: true })).toBeVisible();
  expect(extraRequests).toEqual([]);
});

test("the explorer replays the bridge and asymmetry walkthroughs on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.route((url) => url.pathname.startsWith("/api/"), (route) => route.abort());
  await page.goto("/#/explore");
  await ask(page, /capital decreasing under IFRS 17/);
  await expect(checks(page)).toContainText("Qualified");
  await expect(board(page).getByLabel("Cross-basis bridge from the answer")).toBeVisible();
  await ask(page, /sensitivities less sensitive on a downward shock/);
  await expect(checks(page)).toContainText("Pass");
  await board(page).getByRole("button", { name: "Sensitivities", exact: true }).click();
  await expect(board(page).getByLabel("Sensitivity evidence from the answer")).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
  const chat = await page.getByRole("heading", { name: "Conversation" }).boundingBox();
  const results = await board(page).getByRole("heading", { name: "Results board" }).boundingBox();
  expect(results!.y).toBeGreaterThan(chat!.y);
  await page.setViewportSize({ width: 720, height: 800 });
  const chatAt720 = await page.getByRole("heading", { name: "Conversation" }).boundingBox();
  const resultsAt720 = await board(page).getByRole("heading", { name: "Results board" }).boundingBox();
  expect(resultsAt720!.y).toBeGreaterThan(chatAt720!.y);
});

test("live explorer reviews and pins a walkthrough", async ({ page }) => {
  test.skip(!process.env.AVK_LIVE, "Requires an already running demo service.");
  test.setTimeout(240_000);
  await page.goto("/#/explore");
  await expect(page.getByText("Live service", { exact: true })).toBeVisible();
  await reviewAndVerify(page, /primary driver behind the increased reserves/);
  await board(page).getByRole("button", { name: "Movement", exact: true }).click();
  await expect(board(page).getByLabel("Aligned movement charts")).toBeVisible();
  await openFigureAndPin(page);
});
