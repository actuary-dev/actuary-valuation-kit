// @vitest-environment jsdom
import { TooltipProvider } from "@radix-ui/react-tooltip";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, type ReactElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiProvider } from "@/api/provider";
import type { ThreadSummary } from "@/api/types";
import { createDemoStore } from "@/mocks/backend";
import { browserSession, usePreferences } from "@/state";
import { Explore } from "./Explore";
import { Workspace } from "./Workspace";

const workspace = "demo";
let close: (() => Promise<void>) | undefined;

beforeEach(() => { Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true }); });
afterEach(async () => {
  await close?.();
  close = undefined;
  browserSession.clear();
  usePreferences.getState().signOut();
  window.location.hash = "";
});

async function openPage(page: ReactElement) {
  const identity = usePreferences.getState().identity;
  const api = createDemoStore().client(identity);
  let answer!: { accept: () => void; refuse: () => void };
  const summary = (await api.threads())[0];
  const ask = vi.spyOn(api, "ask").mockImplementation(() => new Promise<ThreadSummary>((resolve, reject) => {
    answer = { accept: () => resolve(summary), refuse: () => reject(new Error("Try again.")) };
  }));
  const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const host = document.createElement("div");
  document.body.append(host);
  let root = createRoot(host);
  const show = () => act(async () => root.render(<QueryClientProvider client={cache}>
    <ApiProvider connection={{ api, workspace, mode: "live", status: "connected" }}>
      <TooltipProvider>{page}</TooltipProvider>
    </ApiProvider>
  </QueryClientProvider>));
  const settle = (reply: "accept" | "refuse") => act(async () => {
    answer[reply]();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  close = async () => { await act(async () => root.unmount()); host.remove(); cache.clear(); };
  await show();
  return {
    ask, settle, thread: summary.thread_id,
    text: () => host.querySelector("textarea")!.value,
    button: () => host.querySelector<HTMLButtonElement>("form button[type=submit]")!,
    submit: () => act(async () => {
      host.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    }),
    async reopen() {
      await act(async () => root.unmount());
      root = createRoot(host);
      await show();
    },
  };
}

const pages = [
  { name: "Ask", page: <Workspace id="new" />, hash: "#/ask/new" },
  { name: "Explorer", page: <Explore id="new" />, hash: "#/explore/new" },
];

async function reopenWhileSending({ page, hash }: (typeof pages)[number]) {
  const thread = "new";
  window.location.hash = hash;
  const { identity } = usePreferences.getState();
  for (const slot of ["", thread]) {
    browserSession.saveDraft(workspace, identity.user, slot, { text: "Why did the reserve move?" });
  }
  const opened = await openPage(page);
  await opened.submit();
  expect(opened.ask).toHaveBeenCalledTimes(1);
  await opened.reopen();
  return opened;
}

it.each(pages)("$name does not send a question twice when its page is reopened", async (entry) => {
  const { ask, button, settle, submit, text, thread } = await reopenWhileSending(entry);
  expect(text()).toBe("Why did the reserve move?");
  expect(button().disabled).toBe(true);
  expect(button().textContent).toBe("Submitting…");
  await submit();
  expect(ask).toHaveBeenCalledTimes(1);
  await settle("accept");
  expect(text()).toBe("");
  expect(window.location.hash).toContain(thread);
});

it.each(pages)("$name offers a refused question again after its page is reopened", async (entry) => {
  const { ask, button, settle, submit, text } = await reopenWhileSending(entry);
  await settle("refuse");
  expect(text()).toBe("Why did the reserve move?");
  expect(button().disabled).toBe(false);
  await submit();
  expect(ask).toHaveBeenCalledTimes(2);
  await settle("refuse");
});

it.each(pages)("$name stays where the reader went while a question was being sent", async (entry) => {
  const { settle } = await reopenWhileSending(entry);
  window.location.hash = "#/runs";
  await settle("accept");
  expect(window.location.hash).toBe("#/runs");
});
