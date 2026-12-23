import { expect, it } from "vitest";
import type { ThreadEvent } from "@/api/types";
import catalogue from "@/mocks/fixtures/catalogue.json";
import recordings from "@/mocks/fixtures/threads.json";
import { activityRows, figureName, purposeName, signName, stepName, toolName } from "./names";
import { statusMeta, threadStatus } from "./status";

const events = Object.values(recordings.events) as unknown as ThreadEvent[][];

it("names every tool the service publishes", () => {
  for (const { name, tools } of catalogue.info.servers) {
    for (const tool of [name, ...tools]) expect(toolName(`${name}/${tool}`)).not.toMatch(/_|\//);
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

it("names a figure and its sign convention without code", () => {
  expect(figureName("attribution.delta (IFRS 17 CSM roll-forward: opening, all groups)"))
    .toBe("Change in IFRS 17 CSM roll-forward: opening, all groups");
  expect(figureName("identities.check_sum.component_sum")).toBe("Component sum");
  expect(figureName("Change in UL total reserve (UNIT_LINKED, Base), step 1")).toBe("Change in UL total reserve (UNIT_LINKED, Base), step 1");
  expect(signName("ri_csm_balance")).toBe("RI CSM balance");
  expect(signName("capital_requirement")).toBe("Capital requirement");
});
