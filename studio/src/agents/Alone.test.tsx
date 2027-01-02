// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { Alone } from "./Alone";
import { fromConsole } from "./places";
import { mount, service } from "./testing";

vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
let screen: Awaited<ReturnType<typeof mount>> | undefined;
afterEach(() => { screen?.close(); screen = undefined; });

const at = (address: string) => fromConsole(new URL(address, "http://studio"));
it("opens a saved address of the earlier Agent Console at its new place", () => {
  expect(at("/console/#/review/ans%201")).toBe("/review-answers?answer=ans+1");
  expect(at("/console/#/ask/t1")).toBe("/ask?thread=t1");
  expect(at("/console/#/records/a1")).toBe("/ask?answer=a1");
  expect(at("/#/explore")).toBe("/results?explore=");
  expect(at("/#/approvals")).toBe("/operations?decision=");
  expect(at("/console#/runs/r1")).toBe("/results");
  expect(at("/console/#/audit/t1")).toBe("/ask?thread=t1");
  expect(at("/console/#/ask/%")).toBe("/ask?thread=%25");
  expect(at("/console")).toBe("/ask?thread=");
});
it("leaves every other address as it is", () => {
  for (const address of ["/", "/results?explore=", "/#key=abc", "/console-notes"]) expect(at(address)).toBeNull();
});

it("shows only the screens of the agents where they run without the studio", async () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  window.history.replaceState(null, "", "/");
  screen = await mount(<Alone />, service({}));
  const links = [...screen.host.querySelectorAll("nav a")];
  expect(links.map((link) => link.getAttribute("href"))).toEqual(["/ask?thread=", "/results?explore=", "/operations?decision=", "/review-answers?answer=", "/tuning?experiment="]);
  expect(links[0].getAttribute("aria-current")).toBe("page");
  expect(document.title).toContain("Ask with evidence");
});
