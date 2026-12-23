import { expect, it } from "vitest";
import { nextActivity, noActivity } from "./activity";
import { HttpError, Unreachable, type AgentApi } from "./client";
import { nextConnection, type Connection } from "./connection";
import type { ThreadEvent } from "./types";

const api = {} as AgentApi;
const connected: Connection = { status: "connected", api, workspace: "one", contact: 1, changed: false };
const error = new Unreachable("The AVK service could not be reached.");

it("moves between the connection states", () => {
  const first = nextConnection({ status: "connecting" }, { type: "failed", error, retryAt: 5 });
  expect(first).toEqual({ status: "unreachable", error, retryAt: 5 });
  expect(nextConnection(first, { type: "checking" })).toEqual({ status: "unreachable", error, retryAt: undefined });
  const lost = nextConnection(connected, { type: "failed", error, retryAt: 9 });
  expect(lost).toMatchObject({ status: "reconnecting", api, contact: 1, retryAt: 9 });
  expect(nextConnection(lost, { type: "answered", api, workspace: "one", at: 10 }))
    .toEqual({ status: "connected", api, workspace: "one", contact: 10, changed: false });
});

it("drops the session when the service refuses the identity", () => {
  const refused = nextConnection(connected, { type: "failed", error: new HttpError(403, "No access."), retryAt: 9 });
  expect(refused.status).toBe("refused");
  expect(refused).not.toHaveProperty("api");
  expect(nextConnection(connected, { type: "failed", error: new HttpError(500, "Fault"), retryAt: 9 }).status).toBe("reconnecting");
});

it("keeps the workspace notice until it is dismissed", () => {
  const changed = nextConnection(connected, { type: "answered", api, workspace: "two", changed: true });
  const later = nextConnection(changed, { type: "answered", api, workspace: "two" });
  expect(later).toMatchObject({ changed: true });
  expect(nextConnection(later, { type: "dismissed" })).toMatchObject({ status: "connected", changed: false });
});

it("orders activity, drops repeats and other threads, and starts empty for another thread", () => {
  const event = (seq: number, thread_id = "a") => ({ seq, thread_id }) as ThreadEvent;
  const open = nextActivity(noActivity, { type: "opened", thread: "a", active: true });
  expect(open.stream.status).toBe("connecting");
  const state = nextActivity(open, { type: "received", events: [event(2), event(1), event(2), event(3, "b")] });
  expect(state.events.map(({ seq }) => seq)).toEqual([1, 2]);
  expect(nextActivity(state, { type: "opened", thread: "a", active: false }).events).toHaveLength(2);
  expect(nextActivity(state, { type: "opened", thread: "b", active: false }).events).toHaveLength(0);
});
