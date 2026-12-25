import { act, Suspense, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Fence, late } from "./late";

// The server can stop before a page's own file was fetched. That once emptied the whole window.

let host: HTMLDivElement;
let root: Root;
const gone = () => Promise.reject(new TypeError("Failed to fetch dynamically imported module"));
const show = (children: ReactNode) =>
  act(async () => root.render(<><nav>Menu</nav><Fence what="Run setup"><Suspense fallback="Loading">{children}</Suspense></Fence></>));
const later = () => act(async () => void (await vi.advanceTimersByTimeAsync(2500)));
let running: boolean;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.useFakeTimers();
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  running = false;
  vi.stubGlobal("fetch", vi.fn(() => (running ? Promise.resolve(new Response("{}", { headers: { "content-type": "application/json" } })) : Promise.reject(new TypeError("Failed to fetch")))));
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("fetches a page again once the server answers again", async () => {
  const load = vi.fn(gone);
  const Page = late(load as () => Promise<() => ReactNode>);
  await show(<Page />);
  await later();
  expect(host.textContent).toBe("MenuLoading");
  running = true;
  load.mockImplementation(() => Promise.resolve(() => "The page") as never);
  await later();
  expect(host.textContent).toBe("MenuThe page");
  expect(load).toHaveBeenCalledTimes(2);
});

it("says so when a page's file is gone, and keeps the rest of the window", async () => {
  running = true;
  const Page = late(gone);
  await show(<Page />);
  expect(host.textContent).toContain("Menu");
  expect(host.textContent).toContain("Run setup could not be read");
  expect(host.textContent).toContain("Try again");
});
