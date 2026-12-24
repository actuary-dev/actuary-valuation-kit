import { expect, it } from "vitest";
import { createSession, idleMs } from "./session";

function setup() {
  let now = 0;
  const records = new Map<string, string>();
  const session = createSession({
    get length() { return records.size; },
    key: (index) => [...records.keys()][index] ?? null,
    getItem: (key) => records.get(key) ?? null,
    setItem: (key, value) => records.set(key, value),
    removeItem: (key) => { records.delete(key); },
  }, () => now);
  return { records, session, advance: () => { now += idleMs; } };
}

it("isolates drafts by thread, identity and workspace", () => {
  const { session } = setup();
  const draft = { text: "Explain this", choice: { product: "UL", opening: "a", closing: "b" } };
  session.saveDraft("one", "actuary", "first", draft);
  expect(session.draft("one", "actuary", "first")).toEqual(draft);
  expect(session.draft("one", "actuary", "next")).toBeUndefined();
  expect(session.draft("one", "reviewer", "first")).toBeUndefined();
  expect(session.draft("two", "actuary", "first")).toBeUndefined();
  const close = session.openComposer("one", "actuary", "first");
  session.moveWorkspace("one", "two", "actuary");
  close();
  expect(session.draft("one", "actuary", "first")).toEqual(draft);
  expect(session.draft("two", "actuary", "first")).toBeUndefined();
  expect(session.draft("two", "actuary", "first", "recovery")).toEqual({ text: draft.text });
});

it("recovers only the active question without overwriting destination drafts", () => {
  const { session } = setup();
  const active = { text: "Active question", choice: null };
  session.saveDraft("one", "actuary", "first", active);
  session.saveDraft("one", "actuary", "other", { text: "Other question" });
  session.saveDraft("two", "actuary", "first", { text: "Destination question" });
  const close = session.openComposer("one", "actuary", "first");
  session.moveWorkspace("one", "two", "actuary");
  close();
  expect(session.draft("two", "actuary", "first", "recovery")).toEqual({ text: active.text });
  expect(session.draft("two", "actuary", "other", "recovery")).toBeUndefined();
  expect(session.draft("two", "reviewer", "first", "recovery")).toBeUndefined();
  expect(session.draft("two", "actuary", "first")).toEqual({ text: "Destination question" });
  expect(session.draft("two", "actuary", "other")).toBeUndefined();
  expect(session.draft("one", "actuary", "first")).toEqual(active);
  expect(session.draft("one", "actuary", "other")).toEqual({ text: "Other question" });
});

it("leaves all drafts in place when no composer is open", () => {
  const { session } = setup();
  session.saveDraft("one", "actuary", "first", { text: "Source draft" });
  session.saveDraft("two", "actuary", "first", { text: "Destination draft" });
  session.moveWorkspace("one", "two", "actuary");
  expect(session.draft("two", "actuary", "first")).toEqual({ text: "Destination draft" });
  expect(session.draft("one", "actuary", "first")).toEqual({ text: "Source draft" });
});

it("expires idle data and clears all console session data on sign-out", () => {
  const { session, records, advance } = setup();
  const identity = { user: "actuary", role: "reviewer" } as const;
  session.saveIdentity(identity);
  session.saveDraft("one", "actuary", "first", { text: "Unsent", choice: null });
  advance();
  expect(session.identity()).toBeUndefined();
  expect(session.draft("one", "actuary", "first")).toBeUndefined();
  session.saveIdentity(identity);
  session.saveDraft("one", "actuary", "first", { text: "Unsent" });
  session.clear();
  expect(session.identity()).toBeUndefined();
  expect(session.draft("one", "actuary", "first")).toBeUndefined();
  expect(records.size).toBe(0);
});

it("recovers from unreadable stored data and unavailable browser storage", () => {
  const { session, records } = setup();
  session.saveIdentity({ user: "actuary", role: "reviewer" });
  for (const key of records.keys()) records.set(key, "{");
  expect(session.identity()).toBeUndefined();
  expect(createSession({ length: 0, key: () => null, getItem() { throw Error(); }, setItem() {}, removeItem() {} }).identity())
    .toBeUndefined();
});
