/** Mounts a screen on a stand-in service for component tests. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@radix-ui/react-tooltip";
import { act, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { ApiProvider } from "@/api/provider";
import type { AgentApi } from "@/api/client";
import type { Identity, PendingInterrupt, ThreadSummary, ThreadView } from "@/api/types";
import { browserSession, usePreferences } from "@/state";

export const summary = (id: string, extra: Partial<ThreadSummary> = {}): ThreadSummary => ({
  thread_id: id, question: `Question ${id}`, status: "answered", verdict: "pass",
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", user_id: "demo-actuary", ...extra,
});
export const thread = (id: string, status: Partial<ThreadSummary> = {}, extra: Partial<ThreadView> = {}): ThreadView =>
  ({ summary: summary(id, status), ...extra });
export const card = (id: string, extra: Partial<PendingInterrupt> = {}): PendingInterrupt => ({
  interrupt_id: id, thread_id: "one", kind: "approve_compute", title: `Decision ${id}`, payload: { spec: { a: 1 } },
  allowed_decisions: ["approve", "edit", "reject"], required_role: "requester", created_at: "2026-01-01T00:00:00Z", ...extra,
});

const nothing = new Promise<never>(() => {});
/** A service on which every call the test leaves out never answers. */
export const service = (calls: Partial<AgentApi>) => new Proxy(calls, {
  get: (target, name) => Reflect.get(target, name) ?? (() => nothing),
}) as AgentApi;

/** Lets queries that depend on each other finish: each answer renders before the next is sent. */
export async function settle() {
  for (let round = 0; round < 4; round++) {
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 2)); });
  }
}

export async function mount(node: ReactNode, api: AgentApi, identity?: Identity) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  if (identity) usePreferences.setState({ identity });
  const cache = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 15_000 } } });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const show = async (next: ReactNode, status: "connected" | "reconnecting" = "connected") => {
    await act(async () => root.render(<QueryClientProvider client={cache}>
      <ApiProvider connection={{ api, workspace: "test", mode: "live", status }}>
        <TooltipProvider>{next}</TooltipProvider>
      </ApiProvider>
    </QueryClientProvider>));
    await settle();
  };
  await show(node);
  return {
    host, show, cache,
    text: () => host.textContent ?? "",
    button: (name: string | RegExp) => [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
      typeof name === "string" ? item.textContent?.trim() === name : name.test(item.textContent ?? "")),
    async click(name: string | RegExp) {
      const target = this.button(name);
      if (!target) throw new Error(`No button ${name}`);
      await act(async () => target.click());
      await settle();
    },
    async refetch(key: string) {
      await act(async () => { await cache.invalidateQueries({ predicate: (query) => query.queryKey[3] === key }); });
      await settle();
    },
    async close() {
      await act(async () => root.unmount());
      host.remove();
      cache.clear();
      browserSession.clear();
      window.location.hash = "";
      usePreferences.setState({ identity: { user: "demo-actuary", role: "requester" } });
    },
  };
}
