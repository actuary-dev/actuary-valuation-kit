// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@radix-ui/react-tooltip";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { settle } from "./testing/harness";
import { browserSession, usePreferences } from "./state";

let host: HTMLElement;
let root: Root;
let info: () => Response;
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body),
  { status, headers: { "content-type": "application/json" } });

async function open() {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.startsWith("/api/info") ? info() : json([])));
  window.location.hash = "#/jobs";
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(<QueryClientProvider client={new QueryClient()}>
    <TooltipProvider><App /></TooltipProvider></QueryClientProvider>));
  await settle();
}
const button = (name: string) => [...document.querySelectorAll("button")].find((item) => item.textContent?.trim() === name);
const press = async (name: string) => { await act(async () => button(name)!.click()); await settle(); };
const wake = async () => { await act(async () => { window.dispatchEvent(new Event("online")); }); await settle(); };
const topbar = () => host.querySelector(".topbar")?.textContent;

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  browserSession.clear();
  vi.unstubAllGlobals();
});

it("tells a refused identity apart from an unreachable service", async () => {
  info = () => json({ message: "This user has no access to the workspace." }, 403);
  await open();
  expect(host.textContent).toContain("This user has no access to the workspace.");
  expect(host.textContent).toContain("The service refused this identity.");
  expect(host.textContent).not.toContain("Service not reachable");
  expect(host.textContent).not.toContain("avk-agents serve");
});

it("names the connection state in the top bar at all times", async () => {
  info = () => json({ workspace_id: "first" });
  await open();
  expect(topbar()).toContain("Live service");
  info = () => new Response("", { status: 503 });
  await wake();
  expect(topbar()).toContain("Reconnecting");
  info = () => json({ workspace_id: "first" });
  await wake();
  expect(topbar()).toContain("Live service");
});

it("lets the workspace notice be dismissed", async () => {
  info = () => json({ workspace_id: "first" });
  await open();
  info = () => json({ workspace_id: "second" });
  await wake();
  expect(host.textContent).toContain("The service switched workspaces");
  await press("Dismiss");
  await wake();
  expect(host.textContent).not.toContain("The service switched workspaces");
});

it("says why the identity changed after a sign-out", async () => {
  info = () => json({ workspace_id: "first" });
  await open();
  await act(async () => usePreferences.getState().setIdentity({ user: "rita", role: "reviewer" }));
  vi.useFakeTimers();
  await act(async () => usePreferences.getState().setIdentity({ user: "rita", role: "admin" }));
  await act(async () => { vi.advanceTimersByTime(31 * 60_000); });
  vi.useRealTimers();
  await settle();
  expect(usePreferences.getState().identity.role).toBe("requester");
  expect(host.textContent).toContain("Signed out after 30 minutes without activity");
  await act(async () => usePreferences.getState().setIdentity({ user: "rita", role: "reviewer" }));
  expect(host.textContent).not.toContain("Signed out after");
});

it("keeps drafts when the identity form is submitted without a change", async () => {
  info = () => json({ workspace_id: "first" });
  await open();
  await act(async () => host.querySelector<HTMLButtonElement>(".identity-button")!.click());
  expect(button("Switch identity")!.disabled).toBe(true);
});
