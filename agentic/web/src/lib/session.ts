import type { Identity } from "@/api/types";
import type { PairChoice } from "./selection";

export const idleMs = 30 * 60_000;
export type Draft = { text: string; choice?: PairChoice | null };
type StoragePort = Pick<Storage, "getItem" | "setItem" | "removeItem" | "key" | "length">;
const prefix = "avk-console:";
const identityKey = `${prefix}identity`;
const workspaceKey = `${prefix}workspace`;
const drafts = `${prefix}draft:`;
const draftKey = (...parts: string[]) => drafts + parts.map(encodeURIComponent).join(":");

function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object";
}
function isIdentity(value: unknown): value is Identity {
  return object(value) && typeof value.user === "string" && typeof value.role === "string" &&
    ["viewer", "requester", "reviewer", "admin"].includes(value.role);
}
function isDraft(value: unknown): value is Draft {
  if (!object(value) || typeof value.text !== "string") return false;
  const { choice } = value;
  return choice == null || (object(choice) &&
    ["product", "opening", "closing"].every((key) => typeof choice[key] === "string") &&
    ["measure", "basis"].every((key) => choice[key] === undefined || typeof choice[key] === "string"));
}

export function createSession(storage: StoragePort, now = Date.now) {
  function keys() {
    try {
      return Array.from({ length: storage.length }, (_, index) => storage.key(index))
        .filter((key): key is string => !!key?.startsWith(prefix));
    } catch { return []; }
  }
  function remove(key: string) {
    try { storage.removeItem(key); } catch { /* Storage may be disabled. */ }
  }
  function save(key: string, value: unknown, edited = now()) {
    try { storage.setItem(key, JSON.stringify({ value, edited })); } catch { /* Keep the in-memory form. */ }
  }
  function read(key: string) {
    try {
      const raw = storage.getItem(key);
      if (raw === null) return;
      const data: unknown = JSON.parse(raw);
      if (object(data) && typeof data.edited === "number" && data.edited + idleMs > now()) {
        return { value: data.value, edited: data.edited };
      }
    } catch { /* Treat invalid data as expired. */ }
    remove(key);
  }
  return {
    identity: () => {
      const value = read(identityKey)?.value;
      return isIdentity(value) ? value : undefined;
    },
    saveIdentity: (identity: Identity) => save(identityKey, identity),
    workspace: () => {
      const value = read(workspaceKey)?.value;
      return typeof value === "string" ? value : undefined;
    },
    saveWorkspace: (workspace: string) => save(workspaceKey, workspace),
    draft(workspace: string, user: string, thread: string) {
      const value = read(draftKey(workspace, user, thread))?.value;
      return isDraft(value) ? value : undefined;
    },
    saveDraft: (workspace: string, user: string, thread: string, draft: Draft) =>
      save(draftKey(workspace, user, thread), draft),
    removeDraft: (workspace: string, user: string, thread: string) => remove(draftKey(workspace, user, thread)),
    moveWorkspace(from: string, to: string, user: string) {
      const start = draftKey(from, user) + ":";
      for (const key of keys().filter((entry) => entry.startsWith(start))) {
        const record = read(key);
        if (record && isDraft(record.value) && record.value.text) {
          save(draftKey(to, user) + ":" + key.slice(start.length), { text: record.value.text }, record.edited);
        }
        remove(key);
      }
    },
    remainingIdentity: () => {
      const record = read(identityKey);
      return record ? Math.max(0, record.edited + idleMs - now()) : 0;
    },
    remainingDraft: (workspace: string, user: string, thread: string) => {
      const record = read(draftKey(workspace, user, thread));
      return record ? Math.max(0, record.edited + idleMs - now()) : 0;
    },
    sweep() { keys().forEach(read); },
    clear() { keys().forEach(remove); },
  };
}
