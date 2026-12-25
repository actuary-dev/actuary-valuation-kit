import { defineConfig, devices } from "@playwright/test";
import "./scripts/unpack_recordings.mjs"; // some specs read the recorded sample

// These specs use the live console and answer its API calls themselves, except live.spec.ts, which
// needs a running service.
const live = ["**/connection.spec.ts", "**/experiments.spec.ts", "**/live.spec.ts",
  "**/live-updates.spec.ts", "**/online-review.spec.ts"];
const port = Number(process.env.PLAYWRIGHT_PORT ?? 5174); // the live console uses the next one
const address = (port: number) => `http://127.0.0.1:${port}`;
const server = (port: number, sample: "0" | "1") => ({
  command: `node node_modules/vite/bin/vite.js --host 127.0.0.1 --port ${port}`,
  url: address(port), reuseExistingServer: false, env: { VITE_MOCK: sample },
});

export default defineConfig({
  testDir: "browser",
  testIgnore: "**/showcase.spec.ts",
  workers: 1,
  // PLAYWRIGHT_CHANNEL=chrome (or msedge) uses an installed browser instead of a downloaded one.
  use: { ...devices["Desktop Chrome"], baseURL: address(port), trace: "retain-on-failure",
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined },
  projects: [
    { name: "sample", testIgnore: ["**/showcase.spec.ts", ...live] },
    { name: "live", testMatch: live, use: { baseURL: address(port + 1) } },
  ],
  webServer: [server(port, "1"), server(port + 1, "0")],
});
