import { expect, it, vi } from "vitest";
import { nextActivity, noActivity } from "./activity";
import { streamEvents } from "./events";
import type { ThreadEvent } from "./types";

const frame = (seq: number) => `id: ${seq}\r\ndata: ${JSON.stringify({
  seq, thread_id: "t", kind: "status", message: "Running",
})}\r\n\r\n`;

it("orders activity, drops repeats and other threads, and starts empty for another thread", () => {
  const event = (seq: number, thread_id = "a") => ({ seq, thread_id }) as ThreadEvent;
  const open = nextActivity(noActivity, { type: "opened", thread: "a", active: true });
  expect(open.stream.status).toBe("connecting");
  const state = nextActivity(open, { type: "received", events: [event(2), event(1), event(2), event(3, "b")] });
  expect(state.events.map(({ seq }) => seq)).toEqual([1, 2]);
  expect(nextActivity(state, { type: "opened", thread: "a", active: false }).events).toHaveLength(2);
  expect(nextActivity(state, { type: "opened", thread: "b", active: false }).events).toHaveLength(0);
});

it("reconnects at the last sequence, including split frames and replays", async () => {
  const encoder = new TextEncoder();
  const first = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(frame(4).slice(0, -3)));
      controller.enqueue(encoder.encode(frame(4).slice(-3)));
      controller.close();
    },
  });
  const fetcher = vi.fn<typeof fetch>()
    .mockResolvedValueOnce(new Response(first, { headers: { "Content-Type": "text/event-stream" } }))
    .mockResolvedValueOnce(new Response(frame(4) + frame(5), { headers: { "Content-Type": "text/event-stream" } }));
  const abort = new AbortController();
  const seen: number[] = [];
  await streamEvents(fetcher, "/api/threads/t/events", {
    after: 3, signal: abort.signal,
    onEvent(event) {
      seen.push(event.seq);
      if (event.seq === 5) abort.abort();
    },
  }, async () => {});
  expect(seen).toEqual([4, 5]);
  expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
    "/api/threads/t/events?after=3", "/api/threads/t/events?after=4",
  ]);
});
