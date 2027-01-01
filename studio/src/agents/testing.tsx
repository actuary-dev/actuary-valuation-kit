/** Mounts an agent screen on a stand-in service for the tests. */
import * as Tooltip from "@radix-ui/react-tooltip";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Agents } from "@/agents/api";
import { useQuestions } from "@/agents/lib/useDraft";
import { Provider } from "@/agents/provider";
import type { Identity, PendingInterrupt, ThreadSummary, ThreadView } from "@/agents/types";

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

export const nothing = () => new Promise<never>(() => {});
/** A service on which every call the test leaves out never answers. */
export const service = (calls: Partial<Agents>) => new Proxy(calls, { get: (target, name) => Reflect.get(target, name) ?? nothing }) as Agents;

/** Lets queries that depend on each other finish: each answer is drawn before the next is sent. */
export async function settle() {
  for (let round = 0; round < 4; round++) await act(async () => { await new Promise((resolve) => setTimeout(resolve, 2)); });
}

export async function mount(node: ReactNode, api: Agents, identity: Identity = { user: "demo-actuary", role: "requester" }) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const cache = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 15_000 } } });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const show = async (next: ReactNode, canSend = true) => {
    await act(async () => root.render(<QueryClientProvider client={cache}>
      <Provider value={{ api, identity, workspace: "test", canSend }}><Tooltip.Provider>{next}</Tooltip.Provider></Provider>
    </QueryClientProvider>));
    await settle();
  };
  await show(node);
  const button = (name: string | RegExp) => [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
    typeof name === "string" ? item.textContent?.trim() === name : name.test(item.textContent ?? ""));
  return {
    host, show, cache, button,
    text: () => host.textContent ?? "",
    async click(name: string | RegExp) {
      const target = button(name);
      if (!target) throw new Error(`No button ${name}`);
      await act(async () => target.click());
      await settle();
    },
    async refetch(key: string) {
      await act(async () => { await cache.invalidateQueries({ queryKey: ["agents", key] }); });
      await settle();
    },
    async close() {
      await act(async () => root.unmount());
      host.remove();
      cache.clear();
      useQuestions.setState({ drafts: {}, sending: {} });
      window.history.replaceState(null, "", "/");
    },
  };
}
