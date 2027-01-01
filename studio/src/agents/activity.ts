/** The events of one thread: a stream while the agents work, else what was recorded. */
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useReducer } from "react";
import { useApi } from "@/agents/provider";
import type { ThreadEvent, ThreadSummary } from "@/agents/types";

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
  const { api, canSend } = useApi();
  const cache = useQueryClient();
  const [activity, dispatch] = useReducer(nextActivity, noActivity);
  // The service ends the stream once a question waits for a decision, so only running ones stream.
  const active = status === "running";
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
    // Events arrive in bursts: what they changed is read again once per burst.
    const due = new Set<string>();
    let flush: ReturnType<typeof setTimeout> | undefined;
    const refresh = (keys: string[]) => {
      for (const key of keys) due.add(key);
      flush ??= setTimeout(() => {
        flush = undefined;
        for (const key of due) void cache.invalidateQueries({ queryKey: key === "thread" ? ["agents", key, thread] : ["agents", key] });
        due.clear();
      }, 150);
    };
    send({ type: "opened", thread, active });
    const task = active ? api.stream(thread, {
      signal: abort.signal, after: last,
      onState: (state) => send({ type: "stream", status: state === "connected" ? "live" : state }),
      onEvent(event) {
        if (abort.signal.aborted || event.thread_id !== thread) return;
        send({ type: "received", events: [event] });
        if (detail.includes(event.kind)) refresh(["thread"]);
        if (lists.includes(event.kind)) refresh(["threads", "interrupts", "answers"]);
        if (results.includes(event.kind)) refresh(["runs", "explorer", "review-queue"]);
      },
    }) : api.events(thread, last).then((events) => {
      send({ type: "received", events });
      send({ type: "stream", status: "recorded" });
    });
    task.catch((error: unknown) => send({ type: "stopped", error }));
    return () => abort.abort();
    // `last` is only the cursor to start from: a new event must not restart the stream.
  }, [api, cache, canSend, active, ready, thread]);
  return activity.thread === thread ? activity : { ...noActivity, stream: canSend ? noActivity.stream : { status: "paused" } };
}
