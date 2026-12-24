import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "vite";
import { expect, it, vi } from "vitest";
import { sampleMode } from "../../vite.config";

it("selects sample mode at build time", () => {
  expect(sampleMode("production", undefined)).toBe(false);
  expect(sampleMode("development", "0")).toBe(false);
  expect(sampleMode("development", "1")).toBe(true);
  expect(sampleMode("showcase", undefined)).toBe(true);
});

it("excludes the sample backend from the production bundle", async () => {
  const parent = tmpdir();
  const outDir = mkdtempSync(join(parent, "avk-live-bundle-"));
  const checker = fileURLToPath(new URL("../../scripts/check_live_bundle.mjs", import.meta.url));
  vi.stubEnv("VITE_MOCK", "0");
  try {
    await build({
      mode: "production", configLoader: "runner", logLevel: "silent",
      build: { outDir, emptyOutDir: false },
    });
    expect(execFileSync(process.execPath, [checker, outDir], { encoding: "utf8" }))
      .toContain("No recorded sample content found.");
  } finally {
    vi.unstubAllEnvs();
    if (outDir.startsWith(join(parent, "avk-live-bundle-"))) rmSync(outDir, { recursive: true, force: true });
  }
}, 60_000);
