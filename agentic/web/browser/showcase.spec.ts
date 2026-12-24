import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

const showcase = new URL("../dist-showcase/index.html", import.meta.url);

test.beforeEach(async ({ context }) => {
  await context.route(/^https?:\/\//, (route) => route.abort());
  await context.routeWebSocket(/^wss?:\/\//, (socket) => socket.close());
});

function monitor(page: Page) {
  const requests: string[] = [];
  const errors: string[] = [];
  const downloads: string[] = [];
  let loadedEntry = false;
  page.on("request", (request) => {
    if (!loadedEntry && request.url() === showcase.href && request.isNavigationRequest()
      && request.frame() === page.mainFrame()) {
      loadedEntry = true;
    } else if (!request.url().startsWith("data:")) requests.push(request.url());
  });
  page.on("websocket", (socket) => requests.push(socket.url()));
  page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("dialog", (dialog) => { errors.push(dialog.type()); void dialog.dismiss(); });
  page.on("download", (download) => downloads.push(download.suggestedFilename()));
  page.on("popup", (popup) => { errors.push("Unexpected popup"); void popup.close(); });
  return () => {
    expect(requests, "requests after excluding the entry file and inline assets").toEqual([]);
    expect(errors).toEqual([]);
    expect(downloads).toEqual([]);
  };
}

async function ask(page: Page, question: RegExp) {
  await page.getByRole("link", { name: "New thread" }).click();
  await page.getByRole("button", { name: question }).click();
  await page.getByRole("button", { name: "Ask", exact: true }).click();
}

test("the file replays Q1–Q3 without network requests or browser errors", async ({ page }) => {
  const assertQuiet = monitor(page);
  const html = readFileSync(showcase, "utf8");
  expect(Buffer.byteLength(html)).toBeLessThan(16 * 1024 * 1024);
  const inlineAssets = /\bdata:(?:[a-z][a-z0-9.+-]*\/[a-z0-9.+-]+)?(?:;[a-z0-9=.+%-]+)*,[^\s"'<>)]*/gi;
  expect(new Set(html.match(inlineAssets)).size).toBeLessThan(300);
  const description = /<\/title>\s*<meta name="claude:search" content="([^"]+)"/.exec(html)?.[1] ?? "";
  expect(description).toMatch(/Agent Console.*Actuary Valuation Kit/);
  expect(description.length).toBeLessThan(600);
  expect(description.match(/[.!?](?:\s|$)/g)?.length).toBeGreaterThanOrEqual(2);
  expect(description.match(/[.!?](?:\s|$)/g)?.length).toBeLessThanOrEqual(4);

  await page.goto(showcase.href);
  await expect(page.getByText("Sample data", { exact: true })).toBeVisible();

  // Q1: 1,031,299,785.20 − 1,000,711,799.89 = 30,587,985.31, with a closed AoC.
  await ask(page, /primary driver behind the increased reserves/);
  await page.getByRole("button", { name: /30,587,985\.31, open evidence/ }).click();
  await expect(page.getByRole("dialog")).toContainText("Engine build");
  await expect(page.getByRole("button", { name: "Copy evidence JSON" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("heading", { name: "Analysis of change" })).toBeVisible();
  await expect(page.getByText("Closes", { exact: true }).first()).toBeVisible();

  // Q2: the CSM difference is 68,404,362.47 − 73,177,495.48 = −4,773,133.01; after "fell by"
  // the answer prints the magnitude 4,773,133.01.
  await ask(page, /capital decreasing under IFRS 17/);
  await page.getByRole("button", { name: /, 4,773,133\.01, open evidence/ }).click();
  await expect(page.getByRole("dialog")).toContainText("IFRS 17 CSM roll-forward");
  await page.keyboard.press("Escape");

  // Q3: 583,647.22 / 848,326.80 rounds to 0.69, with the recorded override trace.
  await ask(page, /sensitivities less sensitive on a downward shock/);
  await expect(page.getByRole("paragraph").filter({ hasText: "On equal and opposite" })
    .getByRole("button", { name: /0\.69×, open evidence/ })).toBeVisible();
  await page.getByRole("link", { name: "Approvals" }).click();
  await expect(page.getByText("Approve an override for task t4", { exact: true }).first()).toBeVisible();
  assertQuiet();
});

test("the results explorer runs inside the single file without network requests", async ({ page }) => {
  const assertQuiet = monitor(page);
  await page.goto(showcase.href);
  await page.getByRole("link", { name: "Results explorer" }).click();
  await page.getByRole("button", { name: /primary driver behind the increased reserves/ }).click();
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByLabel("Orchestration")).toContainText("Pass");
  await page.getByRole("button", { name: "Movement", exact: true }).click();
  await expect(page.getByLabel("Aligned movement charts")).toBeVisible();
  await page.locator(".explorer-conversation button.evidence-chip").first().click();
  await expect(page.getByRole("dialog")).toContainText("Engine build");
  assertQuiet();
});

for (const theme of ["light", "dark"] as const) {
  test(`${theme} is readable in a sandbox and the host theme takes priority`, async ({ page }) => {
    const assertQuiet = monitor(page);
    // Check the OS fallback on disk, then invert the OS preference inside an opaque frame.
    await page.emulateMedia({ colorScheme: theme });
    await page.goto(showcase.href);
    await expect(page.getByRole("main")).toHaveCSS("color-scheme", theme);
    await page.emulateMedia({ colorScheme: theme === "dark" ? "light" : "dark" });
    const html = readFileSync(showcase, "utf8").replace("<html ", `<html data-theme="${theme}" `);
    await page.setContent('<iframe title="Showcase" sandbox="allow-scripts" width="1280" height="820"></iframe>');
    await page.locator("iframe").evaluate((frame: HTMLIFrameElement, source) => { frame.srcdoc = source; }, html);
    const frame = page.frameLocator("iframe");
    await expect(frame.getByText("Sample data", { exact: true })).toBeVisible();
    await expect(frame.getByRole("main")).toHaveCSS("color-scheme", theme);
    // The recorded palette uses near-white on deep green or near-black on off-white.
    await expect(frame.locator("body")).toHaveCSS("color", theme === "dark" ? "rgb(233, 239, 237)" : "rgb(28, 27, 24)");
    await expect(frame.locator("body")).toHaveCSS("background-color",
      theme === "dark" ? "rgb(14, 21, 20)" : "rgb(245, 243, 238)");
    await frame.getByRole("link", { name: "Evidence records" }).click();
    await expect.poll(() => page.mainFrame().childFrames()[0]?.url()).toBe("about:srcdoc#/records");
    await frame.getByRole("button", { name: "Copy JSON", exact: true }).click();
    await expect(frame.getByRole("status").filter({ hasText: "Select and copy" })).toBeVisible();
    const json = frame.getByRole("textbox", { name: "JSON to copy" });
    await expect(json).toBeFocused();
    await expect(json).toHaveValue(/30,587,985\.31/);
    assertQuiet();
  });
}

test("shows recorded tuning and offers a selectable path in a sandbox", async ({ page }) => {
  const assertQuiet = monitor(page);
  await page.goto(showcase.href);
  await expect(page.getByText("Sample data", { exact: true })).toBeVisible();
  const html = readFileSync(showcase, "utf8");
  await page.setContent('<iframe title="Showcase" sandbox="allow-scripts" width="1280" height="820"></iframe>');
  await page.locator("iframe").evaluate((frame: HTMLIFrameElement, source) => { frame.srcdoc = source; }, html);
  const frame = page.frameLocator("iframe");
  await frame.getByRole("link", { name: "Tuning", exact: true }).click();
  await expect(frame.getByRole("heading", { name: "Tuning", exact: true })).toBeVisible();
  await frame.getByRole("searchbox", { name: "Search tuning settings" }).fill("critic.md");
  await expect(frame.getByRole("rowheader", { name: "critic.md" })).toBeVisible();
  await frame.getByRole("button", { name: "Copy path for critic.md" }).click();
  const path = frame.getByRole("textbox", { name: "Path for critic.md" });
  await expect(path).toBeFocused();
  await expect(path).toHaveValue("src/avk_agents/agents/prompts/critic.md");
  assertQuiet();
});
