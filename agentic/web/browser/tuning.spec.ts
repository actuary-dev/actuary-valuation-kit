import { expect, test } from "@playwright/test";
import tuning from "../src/mocks/fixtures/tuning.json" with { type: "json" };

test("opens tuning from Workspace, collapses groups, searches and copies a source", async ({ page, context }) => {
  await page.route((url) => url.pathname.startsWith("/api/"), (route) => route.abort());
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/");
  await expect(page.getByText("Sample data", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Tuning", exact: true }).click();
  await expect(page).toHaveURL(/#\/tuning$/);
  await expect(page.getByRole("heading", { name: "Tuning", exact: true })).toBeVisible();
  for (const group of tuning.groups) {
    await expect(page.locator("summary").getByText(group.name, { exact: true })).toBeVisible();
  }
  const graph = page.getByRole("region", { name: "Graph" });
  await expect(graph).toBeHidden();
  await page.locator("summary").getByText("Graph", { exact: true }).click();
  await expect(graph.getByRole("rowheader", { name: "Nodes", exact: true })).toBeVisible();
  await page.locator("summary").getByText("Graph", { exact: true }).click();
  await expect(graph).toBeHidden();

  const search = page.getByRole("searchbox", { name: "Search tuning settings" });
  await search.fill("APPROVAL_TTL_SECONDS");
  const expiry = page.getByRole("row").filter({ hasText: "Approval token lifetime (seconds)" });
  await expect(expiry).toBeVisible();
  await expect(page.getByRole("region", { name: "Models" })).toHaveCount(0);
  await expiry.getByRole("button", { name: /copy path/i }).click();
  await expect(expiry.getByRole("status")).toHaveText("Path copied.");
  const source = tuning.groups.find((group) => group.name === "Guardrails")?.items
    .find((item) => item.name === "Approval token lifetime (seconds)")?.source;
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(source);
  await search.fill("cannot find a matching tuning setting");
  await expect(page.getByText("No matching settings")).toBeVisible();
});
