// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import type { ExperimentDetail, JobView } from "@/api/types";
import { mount, service, settle } from "@/testing/harness";
import { jobPollMs, Jobs } from "./Reference";
import { ExperimentResult } from "./TryChange";

let screen: Awaited<ReturnType<typeof mount>>;
afterEach(() => screen.close());
const job = (state: string, stage: string | null = null): JobView =>
  ({ job_id: `job_${state}`, task_id: null, state, stage, run_ids: [], elapsed_seconds: 0 });

it("polls quickly only while a job can still change", async () => {
  expect(jobPollMs([job("completed"), job("failed"), job("cancelled"), job("timed_out")])).toBeGreaterThan(10_000);
  expect(jobPollMs([job("completed"), job("projecting")])).toBeLessThan(5_000);
  const jobs = vi.fn(async () => [job("timed_out")]);
  screen = await mount(<Jobs />, service({ jobs }));
  expect(screen.text()).toContain("Timed out");
});

it("shows a failed or empty experiment", async () => {
  const detail = (status: string, extra: object = {}) =>
    ({ summary: { id: "x", name: "Trial", status, error: null }, pairwise: null, promotion: [], ...extra }) as unknown as ExperimentDetail;
  screen = await mount(<ExperimentResult detail={detail("failed")} />, service({}));
  expect(screen.text()).toContain("The experiment failed");
  await screen.show(<ExperimentResult detail={detail("completed")} />);
  await settle();
  expect(screen.text()).toContain("No comparison was recorded");
});
