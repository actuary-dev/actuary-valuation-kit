import { expect, test, type Page } from "@playwright/test";

async function switchIdentity(page: Page, user: string, role: string) {
  await page.getByRole("button", { name: /Switch role/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("User").fill(user);
  await dialog.getByRole("combobox", { name: "Role", exact: true }).selectOption(role);
  await page.getByRole("button", { name: "Switch identity", exact: true }).click();
  await expect(dialog).toHaveCount(0);
}

test("a reviewer signs off with the keyboard and rejects into the annotation record", async ({ page }) => {
  await page.route((url) => url.pathname.startsWith("/api/"), (route) => route.abort());
  await page.goto("/");
  await expect(page.getByText("Sample data", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Review", exact: true }).click();
  await expect(page).toHaveURL(/#\/review$/);
  await expect(page.getByRole("heading", { name: "Review", exact: true })).toBeVisible();

  // The recorded answers: two unflagged ones to review, the critic-qualified one to annotate.
  const toReview = page.getByRole("region", { name: "To review" });
  const annotation = page.getByRole("region", { name: "Annotation queue" });
  await expect(toReview.getByRole("link")).toHaveCount(2);
  await expect(annotation.getByRole("link")).toHaveCount(1);
  await expect(annotation.getByText("Critic downgrade")).toBeVisible();
  const record = page.getByRole("button", { name: "Record review" });

  // Four eyes: a requester, and the reviewer who asked the questions, cannot review them.
  await expect(page.getByText("Switch to the reviewer role to review answers.")).toBeVisible();
  await expect(record).toBeDisabled();
  await switchIdentity(page, "demo-analyst", "reviewer");
  await expect(page.getByText(/You asked this question/)).toBeVisible();
  await expect(record).toBeDisabled();

  await switchIdentity(page, "second-reviewer", "reviewer");
  await expect(page.getByText(/You asked this question/)).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Evidence appendix" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Audit result" }).getByText("Citations")).toBeVisible();
  // 1–5 scores the active criterion and moves on; S picks the verdict; Ctrl+Enter records.
  for (const key of ["4", "3", "5", "4"]) await page.keyboard.press(key);
  await expect(page.getByRole("radiogroup", { name: "Clarity" }).getByRole("radio", { name: "4" }))
    .toHaveAttribute("aria-checked", "true");
  await expect(page.getByRole("radiogroup", { name: "Caveats" }).getByRole("radio", { name: "3" }))
    .toHaveAttribute("aria-checked", "true");
  await page.keyboard.press("s");
  await expect(page.getByRole("radiogroup", { name: "Verdict" }).getByRole("radio", { name: "Sign off", exact: true }))
    .toHaveAttribute("aria-checked", "true");
  await expect(record).toBeEnabled();
  await page.keyboard.press("Control+Enter");
  await expect(page.getByRole("status").filter({ hasText: "Review recorded: Sign off" })).toBeVisible();
  const history = page.getByRole("list", { name: "Review history" });
  await expect(history.getByText("Current")).toBeVisible();
  await expect(history.getByText("second-reviewer")).toBeVisible();
  await expect(history).toContainText("clarity 4 · caveats 3 · no over-claiming 5 · overall 4");
  await expect(page.getByRole("region", { name: "Reviewed" }).getByRole("link")).toHaveCount(1);
  await expect(page.getByLabel("Review progress")).toContainText("1 signed off");

  // A rejection names its failure category; the answer leaves the annotation queue.
  await annotation.getByRole("link").click();
  for (const [criterion, score] of [["Clarity", "4"], ["Caveats", "2"], ["No over-claiming", "2"], ["Overall", "2"]]) {
    await page.getByRole("radiogroup", { name: criterion }).getByRole("radio", { name: score }).click();
  }
  await page.getByRole("radio", { name: "Reject", exact: true }).click();
  await expect(page.getByText("Name the failure category.")).toBeVisible();
  await expect(record).toBeDisabled();
  await page.getByLabel("Failure category").selectOption("over_claim");
  await page.getByLabel("Comments").fill("The capital explanation ranks a driver the evidence leaves tied.");
  await record.click();
  await expect(page.getByRole("status").filter({ hasText: "Review recorded: Reject" })).toBeVisible();
  await expect(history.getByText("Over-claim", { exact: true })).toBeVisible();
  await expect(history).toContainText("ranks a driver the evidence leaves tied");
  await expect(annotation.getByRole("link")).toHaveCount(0);
  await expect(page.getByLabel("Review progress")).toContainText("2 of 3 released answers reviewed");
});
