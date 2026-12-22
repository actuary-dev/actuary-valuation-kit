// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { browserSession, usePreferences } from "@/state";
import { sendingMs } from "./session";
import { useDraft } from "./useDraft";

const context = vi.hoisted(() => ({ workspace: "space", identity: { user: "writer" } }));
vi.mock("@/api/provider", () => ({ useApi: () => context }));

const stored = () => browserSession.draft("space", "writer", "thread");
const roots: ReturnType<typeof createRoot>[] = [];

async function openComposer() {
  const root = createRoot(document.createElement("div"));
  roots.push(root);
  let composer!: ReturnType<typeof useDraft>;
  function Composer() {
    composer = useDraft("thread");
    return null;
  }
  await act(async () => root.render(<Composer />));
  return {
    current: () => composer,
    close: () => act(async () => {
      root.unmount();
      roots.splice(roots.indexOf(root), 1);
    }),
  };
}

beforeEach(() => {
  context.workspace = "space";
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
});
afterEach(async () => {
  await act(async () => roots.splice(0).forEach((root) => root.unmount()));
  usePreferences.getState().signOut();
  vi.unstubAllGlobals();
});

it("keeps the submitted draft in storage while pending and after refusal", async () => {
  const composer = await openComposer();
  const value = { text: "Explain the movement" };
  await act(async () => composer.current().edit(value));
  const pending = composer.current().beginSubmit();
  const savedWhilePending = stored();
  await composer.close();
  pending.refused();
  expect(stored()).toEqual(value);
  expect(savedWhilePending).toEqual(value);
  expect((await openComposer()).current().draft).toEqual(value);
});

it("keeps newer text when a closed composer's submission is accepted", async () => {
  const first = await openComposer();
  await act(async () => first.current().edit({ text: "First question" }));
  const pending = first.current().beginSubmit();
  await first.close();
  const second = await openComposer();
  await act(async () => second.current().edit({ text: "Second question" }));
  expect(pending.accepted()).toBe(false);
  expect(stored()).toEqual({ text: "Second question" });
  expect(second.current().draft.text).toBe("Second question");
});

it("clears an unchanged draft on acceptance", async () => {
  const composer = await openComposer();
  await act(async () => composer.current().edit({ text: "First question" }));
  const pending = composer.current().beginSubmit();
  await act(async () => { expect(pending.accepted()).toBe(true); });
  expect(stored()).toBeUndefined();
  expect(composer.current().draft.text).toBe("");
});

it("keeps a newer draft revision with the same question text", async () => {
  const first = await openComposer();
  const value = { text: "First question" };
  await act(async () => first.current().edit(value));
  const pending = first.current().beginSubmit();
  await first.close();
  const second = await openComposer();
  await act(async () => second.current().edit({ ...value, choice: null }));
  expect(pending.accepted()).toBe(false);
  expect(stored()).toEqual({ ...value, choice: null });
});

it("opens recovered question text without assigning it to a destination draft", async () => {
  const first = await openComposer();
  await act(async () => first.current().edit({ text: "Question to recover", choice: null }));
  browserSession.moveWorkspace("space", "destination", "writer");
  await first.close();
  context.workspace = "destination";
  const second = await openComposer();
  expect(second.current().draft).toEqual({ text: "Question to recover" });
  expect(browserSession.draft("destination", "writer", "thread")).toBeUndefined();
  const pending = second.current().beginSubmit();
  await act(async () => { expect(pending.accepted()).toBe(true); });
  expect(browserSession.draft("destination", "writer", "thread", "recovery")).toBeUndefined();
});

async function reopenWhileSending() {
  const first = await openComposer();
  await act(async () => first.current().edit({ text: "First question" }));
  let pending!: ReturnType<ReturnType<typeof useDraft>["beginSubmit"]>;
  await act(async () => { pending = first.current().beginSubmit(); });
  expect(first.current().sending).toBe(true);
  await first.close();
  const second = await openComposer();
  expect(second.current().draft.text).toBe("First question");
  expect(second.current().sending).toBe(true);
  return { pending, second };
}

it("shows a reopened composer that its question is being sent, then clears it", async () => {
  const { pending, second } = await reopenWhileSending();
  await act(async () => { expect(pending.accepted()).toBe(true); });
  expect(second.current().draft.text).toBe("");
  expect(second.current().sending).toBe(false);
});

it("lets a refused question be sent again from a reopened composer", async () => {
  const { pending, second } = await reopenWhileSending();
  await act(async () => pending.refused());
  expect(second.current().draft.text).toBe("First question");
  expect(second.current().sending).toBe(false);
});

it("releases a question whose reply was lost", async () => {
  vi.useFakeTimers();
  try {
    const { second } = await reopenWhileSending();
    await act(async () => { vi.advanceTimersByTime(sendingMs + 1); });
    expect(second.current().sending).toBe(false);
    expect(second.current().draft.text).toBe("First question");
  } finally {
    vi.useRealTimers();
  }
});

it("treats an edited question as a new one", async () => {
  const { pending, second } = await reopenWhileSending();
  await act(async () => second.current().edit({ text: "Second question" }));
  expect(second.current().sending).toBe(false);
  await act(async () => { expect(pending.accepted()).toBe(false); });
  expect(second.current().draft.text).toBe("Second question");
});
