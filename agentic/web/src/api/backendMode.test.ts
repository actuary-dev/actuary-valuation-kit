import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { sampleMode } from "../../vite.config";

it("includes the sample backend only when selected at build time", () => {
  expect(sampleMode("production", undefined)).toBe(false);
  expect(sampleMode("development", "0")).toBe(false);
  expect(sampleMode("development", "1")).toBe(true);
  expect(sampleMode("showcase", undefined)).toBe(true);
  const provider = readFileSync(new URL("./provider.tsx", import.meta.url), "utf8");
  expect(provider).toMatch(/if \(__AVK_SAMPLE__\) \{[\s\S]*?import\("@\/mocks\/backend"\)/);
  expect(provider.match(/@\/mocks\/backend/g)).toHaveLength(1);
});
