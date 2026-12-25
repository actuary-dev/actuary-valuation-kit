// A person asks for a product in the chat, approves it, watches it being built, uses it, runs it
// from the home page, runs the product it started from in the chat, and compares the two.
// Usage: node ask_build_use.mjs <link that opens the app> <folder that has Playwright>
import { createRequire } from "node:module";
import { join } from "node:path";

const [link, web] = process.argv.slice(2);
const { chromium, expect } = createRequire(join(web, "package.json"))("@playwright/test");
const browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || undefined });
const page = await browser.newPage({ viewport: { width: 1500, height: 950 } });
const problems = [];
page.on("pageerror", (error) => problems.push(String(error)));
const long = { timeout: 400_000 }; // the first compilation of a product takes minutes

try {
  await page.goto(link);
  await page.getByRole("button", { name: /^Ask/ }).first().click();
  const chat = page.locator("[data-assistant]");
  const say = async (text) => {
    await chat.getByLabel("Ask the assistant").fill(text);
    await chat.getByRole("button", { name: "Send" }).click();
  };

  await say("Build a term product whose cover falls each year");
  await expect(chat.getByRole("region", { name: "Proposal: Build a new product" })).toBeVisible();
  await expect(chat.getByText("Building the product")).toHaveCount(0);
  await chat.getByRole("button", { name: "Build it" }).click();
  await expect(chat.getByText("Building the product")).toBeVisible();
  await expect(chat.getByText("every check passes").first()).toBeVisible(long);

  await chat.getByRole("button", { name: /Follow/ }).click();
  const main = page.locator("main");
  await main.getByText("Decreasing term").first().click();
  await main.getByRole("button", { name: "Use this product" }).click();
  await expect(main.getByText("You can choose this product in Run setup")).toBeVisible(long);

  await page.goto(`${new URL(link).origin}/#/`);
  await page.reload();
  await page.getByRole("combobox", { name: "Book" }).selectOption({ label: "Decreasing term example" });
  await main.getByRole("button", { name: /What are the liabilities of this book/ }).click();
  await expect(main.getByText(/^Decreasing term on /i).first()).toBeVisible(long);
  await expect(main.getByText("Completed").first()).toBeVisible(long);

  if (!(await chat.isVisible())) await page.getByRole("button", { name: /^Ask/ }).first().click();
  await say("Value the usual term product on the same policies, then compare the two");
  await chat.getByRole("button", { name: "Run it" }).click();
  await expect(chat.getByText(/and Decreasing term, same book/).first()).toBeVisible(long);
  await expect(chat.getByText("The falling cover costs less.").first()).toBeVisible();
  if (problems.length) throw new Error(problems.join("\n"));
  console.log("done");
} catch (error) {
  console.error(String(error).slice(0, 1500));
  console.error("--- page\n" + (await page.locator("body").innerText()).slice(0, 3000));
  await page.screenshot({ path: "ask-build-use.png" });
  process.exitCode = 1;
} finally {
  await browser.close();
}
