/** Header-aware EventSource transport with a per-thread cursor (interfaces §7). */
import type { ThreadEvent } from "@/agents/types";

export interface StreamOptions {
  after: number;
  signal: AbortSignal;
  onEvent: (event: ThreadEvent) => void;
  onState?: (state: "connecting" | "connected" | "reconnecting") => void;
}

export function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    function finish() {
      clearTimeout(timer);
      signal.removeEventListener("abort", finish);
      resolve();
    }
    const timer = setTimeout(finish, ms);
    if (signal.aborted) finish();
    else signal.addEventListener("abort", finish, { once: true });
  });
}

export class StreamRejected extends Error {}

async function readFrames(response: Response, onData: (data: string) => void) {
  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let data: string[] = [];
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      let newline = buffer.search(/[\r\n]/);
      while (newline >= 0) {
        // Hold CR at a chunk boundary until its optional LF arrives.
        if (buffer[newline] === "\r" && newline === buffer.length - 1) break;
        const line = buffer.slice(0, newline);
        buffer = buffer.slice(newline + (buffer.slice(newline, newline + 2) === "\r\n" ? 2 : 1));
        if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
        if (!line && data.length) {
          onData(data.join("\n"));
          data = [];
        }
        newline = buffer.search(/[\r\n]/);
      }
    }
  } finally {
    reader.releaseLock();
  }
}

export async function streamEvents(
  fetcher: typeof fetch, url: string, options: StreamOptions, pause = wait,
) {
  const { signal, onEvent, onState } = options;
  let cursor = options.after;
  let delay = 400;
  onState?.("connecting");

  while (!signal.aborted) {
    try {
      const response = await fetcher(`${url}?after=${cursor}`, { headers: { Accept: "text/event-stream" }, signal, cache: "no-store" });
      if ([401, 403, 404, 422].includes(response.status)) {
        throw new StreamRejected(`Event stream unavailable (HTTP ${response.status}).`);
      }
      if (!response.ok || !response.headers.get("content-type")?.includes("text/event-stream") || !response.body) {
        throw new Error("Event stream disconnected.");
      }
      onState?.("connected");
      await readFrames(response, (data) => {
        if (signal.aborted) return;
        let event: ThreadEvent;
        try {
          event = JSON.parse(data) as ThreadEvent;
        } catch {
          return;
        }
        if (!Number.isSafeInteger(event?.seq) || event.seq <= cursor || typeof event.message !== "string") return;
        cursor = event.seq;
        delay = 400;
        onEvent(event);
      });
    } catch (error) {
      if (error instanceof StreamRejected && !signal.aborted) throw error;
    }
    if (signal.aborted) return;
    onState?.("reconnecting");
    await pause(delay, signal);
    delay = Math.min(delay * 2, 8000);
  }
}
