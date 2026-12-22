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
  session.moveWorkspace("one", "two", "actuary");
  expect(session.draft("one", "actuary", "first")).toBeUndefined();
  expect(session.draft("two", "actuary", "first")).toEqual({ text: draft.text });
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
