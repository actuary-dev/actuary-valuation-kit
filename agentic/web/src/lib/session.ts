import type { Identity } from "@/api/types";
import type { PairChoice } from "./selection";

export const idleMs = 30 * 60_000;
/** A reload loses the reply, so a draft marked as sending is released after this time. */
export const sendingMs = 60_000;
export type Draft = { text: string; choice?: PairChoice | null };
type StoragePort = Pick<Storage, "getItem" | "setItem" | "removeItem" | "key" | "length">;
const prefix = "avk-console:";
const identityKey = `${prefix}identity`;
const workspaceKey = `${prefix}workspace`;
export type DraftSlot = "draft" | "recovery";
const draftKey = (slot: DraftSlot, ...parts: string[]) =>
  `${prefix}${slot}:` + parts.map(encodeURIComponent).join(":");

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

export function createSession(storage: StoragePort, now = () => Date.now()) {
  let revision = 0;
  const watchers = new Set<() => void>();
  let active: { workspace: string; user: string; thread: string; slot: DraftSlot } | undefined;
  function keys() {
    try {
      return Array.from({ length: storage.length }, (_, index) => storage.key(index))
        .filter((key): key is string => !!key?.startsWith(prefix));
    } catch { return []; }
  }
  function remove(key: string) {
    try { storage.removeItem(key); } catch { /* Storage may be disabled. */ }
  }
  function save(key: string, value: unknown, edited = now(), revision?: unknown, sending?: number) {
    try { storage.setItem(key, JSON.stringify({ value, edited, revision, sending })); } catch { /* Keep the in-memory form. */ }
  }
  function read(key: string) {
    try {
      const raw = storage.getItem(key);
      if (raw === null) return;
      const data: unknown = JSON.parse(raw);
      if (object(data) && typeof data.edited === "number" && data.edited + idleMs > now()) {
        const until = typeof data.sending === "number" ? data.sending + sendingMs : 0;
        return { value: data.value, edited: data.edited, revision: data.revision,
          sendingUntil: until > now() ? until : 0 };
      }
    } catch { /* Treat invalid data as expired. */ }
    remove(key);
  }
  function draftRecord(workspace: string, user: string, thread: string, slot: DraftSlot = "draft") {
    const record = read(draftKey(slot, workspace, user, thread));
    if (record && isDraft(record.value)) return { ...record, value: record.value };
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
    draftRecord,
    draft: (workspace: string, user: string, thread: string, slot?: DraftSlot) =>
      draftRecord(workspace, user, thread, slot)?.value,
    saveDraft: (workspace: string, user: string, thread: string, draft: Draft, slot: DraftSlot = "draft") =>
      save(draftKey(slot, workspace, user, thread), draft, now(), ++revision),
    removeDraft(workspace: string, user: string, thread: string, slot: DraftSlot = "draft") {
      remove(draftKey(slot, workspace, user, thread));
      watchers.forEach((watcher) => watcher());
    },
    markDraft(workspace: string, user: string, thread: string, slot: DraftSlot, sending: boolean) {
      const record = draftRecord(workspace, user, thread, slot);
      if (!record) return;
      save(draftKey(slot, workspace, user, thread), record.value, record.edited, record.revision,
        sending ? now() : undefined);
      watchers.forEach((watcher) => watcher());
    },
    watchDrafts(watcher: () => void) {
      watchers.add(watcher);
      return () => { watchers.delete(watcher); };
    },
    openComposer(workspace: string, user: string, thread: string, slot: DraftSlot = "draft") {
      const composer = { workspace, user, thread, slot };
      active = composer;
      return () => { if (active === composer) active = undefined; };
    },
    moveWorkspace(from: string, to: string, user: string) {
      if (from === to || active?.workspace !== from || active.user !== user) return;
      const record = draftRecord(from, user, active.thread, active.slot);
      if (record?.value.text) {
        save(draftKey("recovery", to, user, active.thread), { text: record.value.text }, record.edited, ++revision);
      }
    },
    remainingIdentity: () => {
      const record = read(identityKey);
      return record ? Math.max(0, record.edited + idleMs - now()) : 0;
    },
    sweep() { keys().forEach(read); },
    clear() {
      active = undefined;
      keys().forEach(remove);
    },
  };
}
