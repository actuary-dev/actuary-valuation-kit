import { describe, expect, it, vi } from "vitest";
import { createHttpClient, probeService, retryDelay } from "./client";
import { streamEvents } from "./events";

const identity = { user: "demo-actuary", role: "reviewer" } as const;
const info = { version: "0.0.1", engine_version: "0.1.0", model_provider: "offline" };
const frame = (seq: number) => `id: ${seq}\r\ndata: ${JSON.stringify({
  seq, thread_id: "t", kind: "status", message: "Running",
})}\r\n\r\n`;

describe("service transport", () => {
  it("gets the tuning inventory without sending a request body", async () => {
    const inventory = { groups: [] };
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(Response.json(inventory));
    expect(await createHttpClient(identity, fetcher).tuning()).toEqual(inventory);
    expect(fetcher).toHaveBeenCalledWith("/api/tuning", expect.objectContaining({ method: "GET", body: undefined }));
  });

  it("sends identity and encodes run filters", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(Response.json([]));
    await createHttpClient(identity, fetcher).runs({ template_id: "ul@1", limit: 20 });
    expect(fetcher.mock.calls[0]?.[0]).toBe("/api/runs?template_id=ul%401&limit=20");
    expect(new Headers(fetcher.mock.calls[0]?.[1]?.headers).get("X-AVK-Role")).toBe("reviewer");
    expect(new Headers(fetcher.mock.calls[0]?.[1]?.headers).get("X-AVK-User")).toBe("demo-actuary");
  });

  it("waits for a slow service", async () => {
    vi.useFakeTimers();
    try {
      const live = createHttpClient(identity, (_url, options) => new Promise((resolve, reject) => {
        const timer = setTimeout(() => resolve(Response.json(info)), 4000);
        options?.signal?.addEventListener("abort", () => {
          clearTimeout(timer);
          reject(options.signal?.reason);
        }, { once: true });
      }));
      const result = probeService(live);
      await vi.advanceTimersByTimeAsync(4000);
      await expect(result).resolves.toEqual(info);
    } finally { vi.useRealTimers(); }
  });

  it("backs off and caps the delay", () => {
    expect([1, 2, 3, 4, 5, 6, 9].map(retryDelay)).toEqual([1000, 2000, 4000, 8000, 16000, 30000, 30000]);
  });

  it("keeps service authorisation errors visible", async () => {
    const denied = createHttpClient(identity, vi.fn<typeof fetch>().mockResolvedValue(
      Response.json({ detail: "Forbidden" }, { status: 403 }),
    ));
    await expect(probeService(denied)).rejects.toThrow("Forbidden");
  });

  it.each([undefined, 500, 503])("stays live when the service is unreachable (%s)", async (status) => {
    const live = createHttpClient(identity, vi.fn<typeof fetch>().mockImplementation(async () => {
      if (status === undefined) throw new TypeError();
      return new Response(null, { status });
    }));
    await expect(probeService(live)).rejects.toThrow("could not be reached");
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
    await streamEvents(fetcher, "/api/threads/t/events", new Headers(), {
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
});
