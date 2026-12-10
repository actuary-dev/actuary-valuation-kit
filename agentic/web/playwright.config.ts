import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "browser",
  workers: 1,
  use: { ...devices["Desktop Chrome"], baseURL: "http://127.0.0.1:5174", trace: "retain-on-failure" },
  webServer: {
    command: "node node_modules/vite/bin/vite.js --host 127.0.0.1",
    url: "http://127.0.0.1:5174",
    reuseExistingServer: !process.env.CI,
    env: { VITE_MOCK: "0" },
  },
});
