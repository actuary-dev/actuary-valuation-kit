import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import type { ThreadEvent } from "@/api/types";
import catalogue from "@/mocks/fixtures/catalogue.json";
import recordings from "@/mocks/fixtures/threads.json";
import { activityRows, fieldName, fieldText, figureName, methodName, purposeName, signName, stepName, tableName, toolName } from "./names";
import { nodePhase } from "./explorer";
import { titleCase } from "./format";
import { statusMeta, threadStatus } from "./status";

const events = Object.values(recordings.events) as unknown as ThreadEvent[][];

it("names every tool the service publishes", () => {
  for (const { name, tools } of catalogue.info.servers) {
    for (const tool of [name, ...tools]) expect(toolName(`${name}/${tool}`)).not.toMatch(/_|\//);
  }
});

it("names every step of the service's graph and places it in a phase", () => {
  const graph = readFileSync("../src/avk_agents/agents/graph.py", "utf8");
  const nodes = [...graph.matchAll(/add_node\(\s*"(\w+)"/g)].map(([, node]) => node);
  expect(nodes).toContain("release");
  for (const node of nodes) {
    expect(nodePhase[node], node).toBeDefined();
    if (node.includes("_")) expect(stepName(node), node).not.toBe(titleCase(node));
  }
});

it("shows recorded activity in plain words and keeps the identifier", () => {
  const rows = events.flatMap(activityRows);
  for (const { title } of rows) {
    expect(title).toMatch(/^[A-Z]/);
    expect(title).not.toMatch(/_|\/|\bt\d+:|run_|job_/);
  }
  expect(rows.find((row) => row.id === "actuarial-data/list_runs")).toMatchObject({ title: "List valuation runs", note: "Scope" });
});

it("folds a tool result into its call and leaves an unanswered call open", () => {
  const event = (seq: number, kind: ThreadEvent["kind"], message: string) =>
    ({ seq, kind, message, node: "aoc", thread_id: "one", at: "2026-01-01T00:00:00Z" }) as ThreadEvent;
  const rows = activityRows([event(1, "tool_call", "x/list_runs"), event(2, "tool_call", "x/get_measure"),
    event(3, "tool_result", "x/list_runs"), event(4, "tool_result", "x/other")]);
  expect(rows.map(({ key, open }) => [key, open])).toEqual([[1, false], [2, true], [4, false]]);
});

it("uses one word and colour for equivalent states", () => {
  expect(statusMeta("done")).toEqual(statusMeta("completed"));
  expect(statusMeta("pending_approval")).toEqual(statusMeta("awaiting_approval"));
  expect(threadStatus({ status: "answered", verdict: "qualified" })).toBe("qualified");
  expect(threadStatus({ status: "running", verdict: "qualified" })).toBe("running");
  expect(statusMeta("some_new_state")).toMatchObject({ label: "Some new state", tone: "neutral" });
  expect(stepName("aoc")).toBe("Analysis of change");
});

it("names a run by its purpose, without the job that made it", () => {
  expect(purposeName("Interest shock ladder for UNIT_LINKED: directional [shock_ladder job_ecb0d36fbb217866: interest up 0.02]"))
    .toBe("Interest shock ladder for Unit Linked: directional · Interest up 0.02");
  expect(purposeName("Official closing valuation (IFRS 17)")).toBe("Official closing valuation (IFRS 17)");
});

it("names a result table by what it holds", () => {
  expect(tableName("UNIT_LINKED_Base_aggregate_output")).toBe("Unit Linked: totals by step · Base");
  expect(tableName("TERM_StressCapital_aggregate_output")).toBe("Term: totals by step · Stress capital");
  expect(tableName("Prior assumptions/UNIT_LINKED_IFRS17_group_output")).toBe("Unit Linked: IFRS 17 groups · Prior assumptions");
  expect(tableName("mortality increase/TERM_mortality increase_aggregate_output")).toBe("Term: totals by step · Mortality increase");
  expect(tableName("cases_impact")).toBe("Case impacts");
  expect(tableName("{product}_{case}_aggregate_output")).toBe("Totals by step");
});

it("names how a figure was made, and the fields of a recorded request", () => {
  expect(methodName('SELECT "TOTAL_CAPITAL" FROM "r_1"')).toBe("Read from the run's results");
  expect(methodName('avk_agents.analytics.attribution.delta {"evidence_ids":["ev_1"]}')).toBe("Difference between two figures");
  expect(methodName("avk_agents.analytics.newmodule.some_step {}")).toBe("Some step");
  expect(fieldName("opening_template_id")).toBe("Opening template ID");
  expect(fieldName("include_expected_rollforward")).toBe("Include expected roll-forward");
  expect(fieldText("product", "UNIT_LINKED")).toBe("Unit Linked");
  expect(fieldText("tool", "submit_aoc")).toBe("Start an analysis of change");
  expect(fieldText("key", "ULIP_CLASSIC")).toBe("ULIP_CLASSIC");
});

it("describes the asymmetry ratio the way it is computed: |down| / |up|", () => {
  expect(methodName("avk_agents.analytics.sensitivity.asymmetry_ratio")).toBe("Downward change against upward change");
});

it("names a figure and its sign convention without code", () => {
  expect(figureName("attribution.delta (IFRS 17 CSM roll-forward: opening, all groups)"))
    .toBe("Change in IFRS 17 CSM roll-forward: opening, all groups");
  expect(figureName("identities.check_sum.component_sum")).toBe("Component sum");
  expect(figureName("Change in UL total reserve (UNIT_LINKED, Base), step 1")).toBe("Change in UL total reserve (Unit Linked, Base), step 1");
  expect(signName("ri_csm_balance")).toBe("RI CSM balance");
  expect(signName("capital_requirement")).toBe("Capital requirement");
});
