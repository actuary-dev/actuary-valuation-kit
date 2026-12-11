import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "browser",
  testIgnore: "**/showcase.spec.ts",
  workers: 1,
  // PLAYWRIGHT_CHANNEL=chrome (or msedge) uses an installed browser instead of a downloaded one.
  use: { ...devices["Desktop Chrome"], baseURL: "http://127.0.0.1:5174", trace: "retain-on-failure",
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined },
  webServer: {
    command: "node node_modules/vite/bin/vite.js --host 127.0.0.1",
    url: "http://127.0.0.1:5174",
    reuseExistingServer: !process.env.CI,
    env: { VITE_MOCK: "0" },
  },
});
