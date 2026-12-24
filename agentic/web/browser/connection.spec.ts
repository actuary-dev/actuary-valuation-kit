import { expect, test } from "@playwright/test";
import catalogue from "../src/mocks/fixtures/catalogue.json" with { type: "json" };

const runs = catalogue.runs.filter((run) =>
  "purpose" in run && /^Official (opening|closing) valuation of the UNIT_LINKED/.test(run.purpose ?? ""));
const [opening, closing] = [...runs].sort((a, b) =>
  ("valuation_date" in a ? a.valuation_date ?? "" : "").localeCompare(
    "valuation_date" in b ? b.valuation_date ?? "" : ""));

test("live reconnect keeps the composer and drops the selection when the workspace changes", async ({ page }) => {
  let workspace = "first";
  let down = true;
  await page.route((url) => url.pathname.startsWith("/api/"), (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/info") return down ? route.fulfill({ status: 503 }) :
      route.fulfill({ json: { workspace_id: workspace } });
    return route.fulfill({ json: path === "/api/runs" ? [...runs, { ...closing, run_id: "run_1111111111111111" }] :
      path.startsWith("/api/views/") ? null : [] });
  });
  await page.goto("/#/explore/new");
  await expect(page.getByText("Service not reachable yet.")).toBeVisible();
  await expect(page.getByText("Sample data", { exact: true })).toHaveCount(0);
  down = false;
  await page.getByRole("button", { name: "Retry connection" }).click();
  const question = page.getByRole("textbox", { name: "Ask a valuation question" });
  await page.getByLabel("Opening valuation").selectOption(opening.run_id);
  await page.getByLabel("Closing valuation").selectOption(closing.run_id);
  await question.fill("Explain the selected reserve movement");
  await page.reload();
  await expect(question).toHaveValue("Explain the selected reserve movement");
  await expect(page.getByLabel("Opening valuation")).toHaveValue(opening.run_id);
  await question.focus();
  down = true;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.getByText("Reconnecting. Results may be out of date.")).toBeVisible();
  await expect(question).toBeFocused();
  await expect(page.getByRole("button", { name: "Ask", exact: true })).toBeDisabled();
  workspace = "second";
  down = false;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.getByText(/service switched workspaces/)).toBeVisible();
  await expect(question).toHaveValue("Explain the selected reserve movement");
  await expect(page.getByLabel("Opening valuation")).toHaveValue("");
});

test("submits the visible pair and leaves a new thread draft alone while the request completes", async ({ page }) => {
  const summary = { thread_id: "existing", question: "Prior answer", status: "answered",
    created_at: "2026-01-01", updated_at: "2026-01-01", user_id: "demo-actuary" };
  let release: () => void = () => {};
  const pending = new Promise<void>((resolve) => { release = resolve; });
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === "POST") {
      await pending;
      await route.fulfill({ json: summary });
      return;
    }
    const json = path === "/api/info" ? { workspace_id: "scope" } :
      path === "/api/runs" ? runs : path === "/api/threads" ? [summary] :
        path === "/api/threads/existing" ? { summary } : path.startsWith("/api/views/") ? null : [];
    await route.fulfill({ json });
  });
  await page.goto("/#/explore/existing");
  const composer = page.locator(".explorer-composer");
  await expect(composer.getByTitle(opening.run_id)).toBeVisible();
  await expect(composer.getByTitle(closing.run_id)).toBeVisible();
  await composer.getByRole("textbox").fill("Explain this pair");
  const submitted = page.waitForRequest((request) => request.method() === "POST");
  await composer.getByRole("button", { name: "Ask", exact: true }).click();
  expect((await submitted).postDataJSON()).toMatchObject({
    question: "Explain this pair", thread_id: "existing", selection: {
      kind: "run_pair", workspace_id: "scope", product: "UNIT_LINKED",
      opening_run_id: opening.run_id, closing_run_id: closing.run_id,
    },
  });
  await page.getByRole("link", { name: "New thread" }).click();
  await expect(composer.getByText("Ask a valuation question")).toBeVisible(); // the new thread's own box
  await composer.getByRole("textbox").fill("A different question");
  const response = page.waitForResponse((value) => value.request().method() === "POST");
  release();
  await response;
  await expect(page).toHaveURL(/#\/explore\/new$/);
  await expect(composer.getByRole("textbox")).toHaveValue("A different question");
});
