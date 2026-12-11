import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "browser",
  testMatch: "showcase.spec.ts",
  workers: 1,
  use: { ...devices["Desktop Chrome"], channel: process.env.PLAYWRIGHT_CHANNEL || "chrome", trace: "retain-on-failure" },
});
