// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";
import type { PendingInterrupt } from "@/agents/types";
import { card, mount, service, summary } from "@/agents/testing";
import { Approvals } from "./Approvals";

let screen: Awaited<ReturnType<typeof mount>>;
afterEach(() => screen.close());
const inbox = (items: PendingInterrupt[]) => ({ interrupts: async () => items, threads: async () => [summary("one")] });

it("accepts one decision per card", async () => {
  const resume = vi.fn(async () => summary("one", { status: "running" }));
  screen = await mount(<Approvals />, service({ ...inbox([card("d1")]), resume }));
  await screen.click("Approve");
  // The card is still in the list the service last sent.
  expect(screen.text()).toContain("Decision d1");
  expect(screen.text()).toContain("Decision recorded");
  expect(screen.button("Approve")).toBeUndefined();
  expect(screen.button("Reject")).toBeUndefined();
  expect(resume).toHaveBeenCalledTimes(1);
});

it("shows a reviewer whether the runs behind an answer are official", async () => {
  screen = await mount(<Approvals />, service(inbox([card("d1", {
    kind: "release_answer", allowed_decisions: ["release", "return_for_rework"], required_role: "reviewer",
    payload: { answer: "The reserve rose.", audit: { verdict: "pass", attempt: 1, checks: [], caveats: [] }, run_standing: { run_aaaaaaaa11111111: "official", run_bbbbbbbb22222222: "research" } },
  })])));
  expect(screen.text()).toContain("Runs behind this answer");
  expect(screen.text()).toContain("Official");
  expect(screen.text()).toContain("Research only");
});

it("closes a card that somebody else decided", async () => {
  const resume = vi.fn(async () => { throw new ApiError("This decision is no longer pending.", 409); });
  screen = await mount(<Approvals />, service({ ...inbox([card("d1")]), resume }));
  await screen.click("Approve");
  expect(screen.text()).toContain("This decision is no longer pending.");
  expect(screen.button("Approve")).toBeUndefined();
  expect(screen.button("Reject")).toBeUndefined();
});

it("keeps a refused decision open to try again", async () => {
  const resume = vi.fn(async () => { throw new ApiError("The edited spec is not valid.", 422); });
  screen = await mount(<Approvals />, service({ ...inbox([card("d1")]), resume }));
  await screen.click("Approve");
  expect(screen.text()).toContain("The edited spec is not valid.");
  expect(screen.button("Approve")?.disabled).toBe(false);
});

it("says when the linked decision is no longer pending", async () => {
  screen = await mount(<Approvals id="gone" />, service(inbox([card("d1")])));
  expect(screen.text()).toContain("That decision is no longer waiting");
  await screen.show(<Approvals id="d1" />);
  expect(screen.text()).not.toContain("That decision is no longer waiting");
});

it("cannot approve the original spec while an edited one is open", async () => {
  const resume = vi.fn(async () => summary("one", { status: "running" }));
  screen = await mount(<Approvals />, service({ ...inbox([card("d1")]), resume }));
  await screen.click("Change the run");
  expect(screen.button("Approve")).toBeUndefined();
  await screen.click("Submit the changed run");
  expect(resume).toHaveBeenCalledWith("one", { interrupt_id: "d1", decision: "edit", value: { spec: { a: 1 } }, note: null });
});

it("offers no form when a card has nothing to decide", async () => {
  screen = await mount(<Approvals />, service(inbox([card("d1", { kind: "job_running", allowed_decisions: [] })])));
  expect(screen.text()).toContain("A run under way");
  expect(screen.host.querySelector("form")).toBeNull();
});

it("leaves another person's scope and compute decisions to them or a reviewer", async () => {
  const api = service({ interrupts: async () => [card("d1")], threads: async () => [summary("one", { user_id: "someone-else" })] });
  screen = await mount(<Approvals />, api);
  expect(screen.button("Approve")).toBeUndefined();
  expect(screen.text()).toContain("The person who asked, a reviewer or an administrator can decide.");
});

it("opens the card again when the service asks the same question again", async () => {
  let items = [card("d1")];
  screen = await mount(<Approvals />, service({ interrupts: async () => items, threads: async () => [summary("one")],
    resume: async () => summary("one", { status: "running" }) }));
  await screen.click("Approve");
  items = [card("d1", { created_at: "2026-01-02T00:00:00Z" })];
  await screen.refetch("interrupts");
  expect(screen.button("Approve")?.disabled).toBe(false);
});
