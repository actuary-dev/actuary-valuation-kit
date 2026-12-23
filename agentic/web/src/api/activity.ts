/** The events of one thread: a recording, or a stream while the turn is active. See STATES.md. */
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useReducer } from "react";
import { isActive } from "@/lib/status";
import { useApi } from "./provider";
import type { ThreadEvent, ThreadSummary } from "./types";

export type Stream =
  | { status: "loading" | "connecting" | "live" | "reconnecting" | "paused" | "recorded" }
  | { status: "stopped"; error: unknown };
export interface Activity { thread?: string; events: ThreadEvent[]; stream: Stream }
export type ActivityEvent =
  | { type: "opened"; thread: string; active: boolean }
  | { type: "received"; events: ThreadEvent[] }
  | { type: "stream"; status: Exclude<Stream["status"], "stopped"> }
  | { type: "stopped"; error: unknown };

export const noActivity: Activity = { events: [], stream: { status: "loading" } };

export function nextActivity(state: Activity, event: ActivityEvent): Activity {
  switch (event.type) {
    case "opened":
      return { thread: event.thread, events: state.thread === event.thread ? state.events : [],
        stream: { status: event.active ? "connecting" : "loading" } };
    case "received": {
      const known = new Map(state.events.map((item) => [item.seq, item]));
      for (const item of event.events) if (item.thread_id === state.thread) known.set(item.seq, item);
      return { ...state, events: [...known.values()].sort((a, b) => a.seq - b.seq) };
    }
    case "stream": return { ...state, stream: { status: event.status } };
    case "stopped": return { ...state, stream: { status: "stopped", error: event.error } };
  }
}

// What an event can change, by query name.
const detail = ["scope", "plan", "node_finished", "job", "interrupt", "audit", "draft", "answer", "error", "status"];
const lists = ["job", "interrupt", "answer", "error", "status"];
const results = ["answer", "status"];

export function useActivity(thread?: string, status?: ThreadSummary["status"]): Activity {
  const { api, mode, identity, canSend } = useApi();
  const cache = useQueryClient();
  const [activity, dispatch] = useReducer(nextActivity, noActivity);
  const active = isActive(status);
  const ready = Boolean(status);
  const last = activity.thread === thread ? activity.events.at(-1)?.seq ?? 0 : 0;
  useEffect(() => {
    if (!thread || !ready) return;
    if (!canSend) {
      dispatch({ type: "stream", status: "paused" });
      return;
    }
    const abort = new AbortController();
    const send = (event: ActivityEvent) => { if (!abort.signal.aborted) dispatch(event); };
    const refresh = (keys: string[]) => {
      for (const key of keys) void cache.invalidateQueries({ queryKey: [mode, identity.user, identity.role, key] });
    };
    send({ type: "opened", thread, active });
    const task = active ? api.stream(thread, {
      signal: abort.signal, after: last,
      onState: (state) => send({ type: "stream", status: state === "connected" ? "live" : state }),
      onEvent(event) {
        if (abort.signal.aborted || event.thread_id !== thread) return;
        send({ type: "received", events: [event] });
        if (detail.includes(event.kind)) {
          void cache.invalidateQueries({ queryKey: [mode, identity.user, identity.role, "thread", thread] });
        }
        if (lists.includes(event.kind)) refresh(["threads", "interrupts", "answers", "jobs"]);
        if (results.includes(event.kind)) refresh(["runs", "explorer", "review-queue"]);
      },
    }) : api.events(thread, last).then((events) => {
      send({ type: "received", events });
      send({ type: "stream", status: "recorded" });
    });
    task.catch((error: unknown) => send({ type: "stopped", error }));
    return () => abort.abort();
    // `last` is only the cursor to start from: a new event must not restart the stream.
  }, [api, cache, canSend, identity.role, identity.user, mode, active, ready, thread]);
  return activity.thread === thread ? activity : { ...noActivity, stream: canSend ? noActivity.stream : { status: "paused" } };
}
