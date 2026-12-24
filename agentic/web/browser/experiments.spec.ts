import { expect, test } from "@playwright/test";
import catalogue from "../src/mocks/fixtures/catalogue.json" with { type: "json" };
import tuning from "../src/mocks/fixtures/tuning.json" with { type: "json" };
import type { ExperimentDetail, ExperimentRequest, ExperimentSummary } from "../src/api/types";

test("runs a graph experiment, marks a regression and copies its promotion diff", async ({ page, context }) => {
  const spec: ExperimentRequest["spec"] = {
    name: "One graph step", targets: ["world"], overrides: [{ setting: "graph.step_limit", value: 1 }],
  };
  const summary: ExperimentSummary = { id: "graph-trial", name: spec.name, status: "running", targets: ["world"], error: null };
  const patch = "--- /dev/null\n+++ b/agentic/tuning.yaml\n@@ -0,0 +1,2 @@\n+- setting: graph.step_limit\n+  value: 1\n";
  const running: ExperimentDetail = { summary, spec, pairwise: null, promotion: [] };
  const completed: ExperimentDetail = {
    ...running, summary: { ...summary, status: "completed" },
    promotion: [{ file: "agentic/tuning.yaml", diff: patch }],
    pairwise: {
      commit: "release", dataset_digest: "dataset", targets: ["world"], no_regression: false,
      narrative_quality: "not judged offline", inactive_settings: [],
      metrics: [{ name: "expectations", unit: "rate", baseline: 1, variant: 0,
        threshold: 1, rule: ">=", no_regression: false }],
      examples: [{ id: "q1-plan", target: "world",
        baseline: { status: "answered", expectation_met: true, audit_verdict: "pass", seconds: 0.8, tokens: null, problems: [] },
        variant: { status: "failed", expectation_met: false, audit_verdict: null, seconds: 0.2, tokens: null, problems: ["No answer"] },
      }],
    },
  };
  let started = false;
  let polls = 0;
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const request = route.request();
    switch (new URL(request.url()).pathname) {
      case "/api/info": return route.fulfill({ json: catalogue.info });
      case "/api/tuning": return route.fulfill({ json: tuning });
      case "/api/experiments":
        if (request.method() === "POST") {
          expect(request.headers()["x-avk-role"]).toBe("admin");
          expect(request.postDataJSON()).toEqual({ spec, prompt_files: [] });
          started = true;
          return route.fulfill({ status: 202, json: summary });
        }
        return route.fulfill({ json: {
          experiments: started ? [summary] : [],
          targets: ["world"],
          settings: [{ setting: "graph.step_limit", label: "Graph step limit",
            kind: "integer", minimum: 1, maximum: 10000, choices: [] }],
        } });
      case "/api/experiments/graph-trial": return route.fulfill({ json: polls++ ? completed : running });
      default: return route.fulfill({ status: 404 });
    }
  });

  await page.goto("/#/tuning");
  await expect(page.getByText("An admin can start a tuning experiment.")).toBeVisible();
  await page.getByRole("button", { name: "Switch role, current role requester" }).click();
  await page.getByRole("dialog").getByRole("combobox", { name: "Role" }).selectOption("admin");
  await page.getByRole("button", { name: "Switch identity", exact: true }).click();
  await page.getByLabel("Tunable setting").selectOption("graph.step_limit");
  await page.getByLabel("New value").fill("1");
  await page.getByLabel("Experiment name").fill(spec.name);
  await expect(page.getByRole("checkbox", { name: "World (offline)" })).toBeChecked();
  await page.getByRole("button", { name: "Start experiment" }).click();
  await expect(page.getByText("Evaluation running…")).toBeVisible();
  const comparison = page.getByRole("region", { name: "Metric comparison" });
  const cells = comparison.getByRole("row").last().getByRole("cell");
  await expect(cells).toHaveText(["100%", "0%", ">= 100%", "Regression"]);
  await expect(page.getByText("Narrative quality · not judged offline")).toBeVisible();
  await page.getByText("Example comparison", { exact: true }).click();
  await expect(page.getByRole("region", { name: "Example comparison" })).toContainText("Pass → Fail");
  await page.getByRole("button", { name: "Promote", exact: true }).click();
  await expect(page.getByLabel("agentic/tuning.yaml")).toHaveValue(patch);
  await page.getByRole("button", { name: "Copy diff", exact: true }).click();
  await expect(page.getByText("Diff copied.")).toBeVisible();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(copied.replaceAll("\r\n", "\n")).toBe(patch);
});
