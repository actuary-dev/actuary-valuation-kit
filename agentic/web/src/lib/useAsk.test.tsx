// @vitest-environment jsdom
import { act } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { AskRequest, ThreadSummary } from "@/api/types";
import { mount, service, settle, summary } from "@/testing/harness";
import { useAsk } from "./useAsk";

const request: AskRequest = { question: "Why did reserves rise?" };
const accepted = vi.fn(() => true);
const refused = vi.fn();
const onAccepted = vi.fn();
let screen: Awaited<ReturnType<typeof mount>>;
let answer: { resolve: (value: ThreadSummary) => void; reject: (reason: Error) => void };
const ask = vi.fn((_request: AskRequest) => new Promise<ThreadSummary>((resolve, reject) => { answer = { resolve, reject }; }));

let sending = false;
function Composer() {
  const { send } = useAsk("ask", { beginSubmit: () => ({ accepted, refused }), sending }, onAccepted);
  return <button type="button" onClick={() => send(request)}>Ask</button>;
}
const finish = async (end: () => void) => { await act(async () => end()); await settle(); };

beforeEach(async () => {
  vi.clearAllMocks();
  sending = false;
  window.location.hash = "#/ask";
  screen = await mount(<Composer />, service({ ask }));
  await screen.click("Ask");
});
afterEach(() => screen.close());

it("accepts the draft and opens the thread", async () => {
  await finish(() => answer.resolve(summary("new")));
  expect(ask.mock.calls).toEqual([[request]]);
  expect(accepted).toHaveBeenCalledTimes(1);
  expect(onAccepted).toHaveBeenCalledTimes(1);
  expect(window.location.hash).toBe("#/ask/new");
});

it("accepts the draft but stays put when the reader left while it was sending", async () => {
  window.location.hash = "#/runs";
  await screen.show(null);
  await finish(() => answer.resolve(summary("new")));
  expect(accepted).toHaveBeenCalledTimes(1);
  expect(refused).not.toHaveBeenCalled();
  expect(onAccepted).not.toHaveBeenCalled();
  expect(window.location.hash).toBe("#/runs");
});

it("returns a refused draft once when the reader left while it was sending", async () => {
  await screen.show(null);
  await finish(() => answer.reject(new Error("Refused")));
  expect(refused).toHaveBeenCalledTimes(1);
  expect(accepted).not.toHaveBeenCalled();
  expect(window.location.hash).toBe("#/ask");
});

it("stays put when the address changed or the draft is no longer current", async () => {
  window.location.hash = "#/ask/other";
  await finish(() => answer.resolve(summary("new")));
  expect(window.location.hash).toBe("#/ask/other");
  accepted.mockReturnValueOnce(false);
  await screen.click("Ask");
  await finish(() => answer.resolve(summary("newer")));
  expect(accepted).toHaveBeenCalledTimes(2);
  expect(onAccepted).not.toHaveBeenCalled();
  expect(window.location.hash).toBe("#/ask/other");
});

it("does not send a draft that another page is sending", async () => {
  await finish(() => answer.reject(new Error("Refused")));
  sending = true;
  await screen.show(<Composer />);
  await screen.click("Ask");
  expect(ask).toHaveBeenCalledTimes(1);
});
