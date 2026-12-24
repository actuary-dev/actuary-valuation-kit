import { create } from "zustand";
import { ApiError, OFFLINE, qs, request } from "@/api/client";
import type { DraftAnswer, SessionInfo } from "@/api/types";
import { useConnection } from "./connection";
import { draftKey, emptyDraft, known, LEGACY, splitKey, useStudio, type Draft } from "./studio";

/** Keeps the drafts of this page and the studio's copies in step.
 *
 * The studio stores drafts because they hold policy identifiers and edited tables. This page
 * holds them in memory: an edit is saved after a short pause, an edit made while the studio is
 * not answering is saved when it answers again, and nothing is left when the session ends. */

const PAUSE = 500;
const USE_EVERY = 60_000;

interface Session {
  id: string | null;
  ready: boolean;
  /** Why the last session ended, until dismissed. */
  ended: string | null;
  dismiss: () => void;
}

export const useSession = create<Session>()((set) => ({
  id: null,
  ready: false,
  ended: null,
  dismiss: () => set({ ended: null }),
}));

const ENDED = "Your session ended after a time without use. Its unsaved changes were removed.";
const where = (key: string) => {
  const [workspace, file] = splitKey(key);
  return `/api/draft${qs({ workspace, file })}`;
};
const offline = (error: unknown) => error instanceof ApiError && error.status === OFFLINE;

function end(reason: string) {
  useStudio.getState().forget();
  useSession.setState({ ended: reason, id: null });
}

/** End the session here and open the next one at once: until then every save is refused. */
async function restart(reason: string): Promise<void> {
  end(reason);
  await openSession().catch(() => undefined); // without an answer, the reconnect opens it
}

let opening: Promise<void> | null = null;

/** Open or check the session. A session that has been replaced takes its drafts with it. */
export function openSession(): Promise<void> {
  opening ??= open().finally(() => (opening = null));
  return opening;
}

async function open(): Promise<void> {
  const info = await request<SessionInfo>("/api/session");
  const { id, ended } = useSession.getState();
  // After `end` the reason is already on screen, and nothing of the old session is left here.
  const told = id === null && ended !== null;
  if (!told && (info.state === "ended" || (id !== null && id !== info.id))) end(ENDED);
  useSession.setState({ id: info.id });
  if (!useSession.getState().ready) {
    await adoptLegacy();
    useSession.setState({ ready: true });
  }
}

/** Earlier versions kept drafts in the browser: hand them to the studio once, then erase them. */
async function adoptLegacy(): Promise<void> {
  const text = localStorage.getItem(LEGACY);
  if (!text) return;
  let drafts: Record<string, Draft> = {};
  try {
    drafts = JSON.parse(text)?.state?.drafts ?? {};
  } catch {
    // Unreadable: there is nothing to keep.
  }
  for (const [key, old] of Object.entries(drafts)) {
    const draft = { ...emptyDraft(), ...old };
    if (JSON.stringify(draft) === JSON.stringify(emptyDraft()) || !splitKey(key)[1]) continue;
    try {
      await write(key, draft, 0);
    } catch (error) {
      if (offline(error)) throw error;
      // The studio already holds a newer draft of this run file, or cannot read this one.
    }
  }
  localStorage.removeItem(LEGACY);
}

const write = (key: string, draft: Draft, revision: number) =>
  request<DraftAnswer<Draft>>(where(key), {
    method: "PUT",
    body: JSON.stringify({ draft, revision, session: useSession.getState().id }),
  });

const reading = new Map<string, Promise<void>>();

/** Read the stored draft of a run file, unless this page already has it. */
export function loadDraft(key: string): Promise<void> {
  if (known(useStudio.getState().saved[key])) return Promise.resolve();
  const now = reading.get(key) ?? read(key).finally(() => reading.delete(key));
  reading.set(key, now);
  return now;
}

async function read(key: string): Promise<void> {
  const { mark } = useStudio.getState();
  mark(key, { revision: null, state: "loading" });
  try {
    const answer = await request<DraftAnswer<Draft>>(where(key));
    if (useStudio.getState().saved[key]?.state !== "loading") return;
    mark(key, { revision: answer.revision, state: "saved" }, answer.draft ?? emptyDraft());
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 410) await restart(error.message);
    // Without an answer it stays loading: it is read again on reconnect or when next opened.
    else if (!offline(error)) mark(key, { revision: null, state: "unread", problem: error.message });
  }
}

const busy = new Set<string>();

/** Save one draft, and again while it keeps changing. */
export async function saveDraft(key: string): Promise<void> {
  if (busy.has(key)) return;
  busy.add(key);
  try {
    for (;;) {
      const { saved, drafts, mark } = useStudio.getState();
      const now = saved[key];
      if (now?.state !== "unsaved" && now?.state !== "refused") return;
      const draft = drafts[key];
      mark(key, { revision: now.revision, state: "saving" });
      const revision = now.revision ?? (await request<DraftAnswer<Draft>>(where(key))).revision;
      const answer = await write(key, draft, revision);
      const after = useStudio.getState();
      if (!after.saved[key]) return; // the session ended meanwhile
      const changed = after.drafts[key] !== draft;
      mark(key, { revision: answer.revision, state: changed ? "unsaved" : "saved" });
      if (!changed) return;
    }
  } catch (error) {
    const { saved, mark } = useStudio.getState();
    const held = saved[key];
    if (!held) return;
    const { revision } = held;
    if (error instanceof ApiError && error.status === 410) await restart(error.message);
    else if (error instanceof ApiError && error.status === 409) mark(key, { revision, state: "conflict" });
    // Refused for what it holds: repeating it changes nothing, so the person is told.
    else if (error instanceof ApiError && !offline(error)) mark(key, { revision, state: "refused", problem: error.message });
    else mark(key, { revision, state: "unsaved" }); // kept on this page; saved when it answers
    if (!(error instanceof ApiError)) throw error;
  } finally {
    busy.delete(key);
  }
}

/** Settle a draft that was also edited in another tab. */
export async function settle(key: string, keep: "mine" | "theirs"): Promise<void> {
  const answer = await request<DraftAnswer<Draft>>(where(key));
  const { mark } = useStudio.getState();
  if (keep === "theirs") return mark(key, { revision: answer.revision, state: "saved" }, answer.draft ?? emptyDraft());
  mark(key, { revision: answer.revision, state: "unsaved" });
  return saveDraft(key);
}

export async function endSession(): Promise<void> {
  await request("/api/session", { method: "DELETE" });
  useStudio.getState().forget();
  useSession.setState({ id: null });
  await openSession();
}

/** Edits the studio does not have: those still to save, and those waiting for a choice. */
const atRisk = () => unsaved().length > 0 || Object.values(useStudio.getState().saved).some((s) => s.state === "conflict");
const unsaved = () => Object.entries(useStudio.getState().saved).filter(([, s]) => s.state === "unsaved" || s.state === "saving" || s.state === "refused");

/** Save everything that is waiting; resolves once the open draft is stored. */
export const saveAll = () => Promise.all(unsaved().map(([key]) => saveDraft(key))).then(() => undefined);

/** Start following the store, the connection and the person's activity. Returns a stop. */
export function followDrafts(onReconnect: () => void): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let used = Date.now();
  const stops = [
    useStudio.subscribe((state, before) => {
      const opened = state.workspace !== before.workspace || state.runFile !== before.runFile;
      const key = draftKey(state.workspace, state.runFile);
      const wanted = !state.saved[key] || (opened && !known(state.saved[key]));
      if (useSession.getState().ready && state.workspace && state.runFile && wanted) void loadDraft(key);
      if (state.drafts !== before.drafts) {
        clearTimeout(timer);
        timer = setTimeout(() => void saveAll(), PAUSE);
      }
    }),
    useSession.subscribe((session, before) => {
      const { workspace, runFile } = useStudio.getState();
      if (session.ready && !before.ready && workspace && runFile) void loadDraft(draftKey(workspace, runFile));
    }),
    useConnection.subscribe((now, before) => {
      if (now.state !== "online" || before.state === "online" || before.state === "connecting") return;
      void openSession().then(() => {
        const { workspace, runFile } = useStudio.getState();
        if (workspace && runFile) void loadDraft(draftKey(workspace, runFile));
        void saveAll();
        onReconnect();
      }, () => undefined);
    }),
  ];
  // While the studio is silent or closed to this browser, ask every two seconds; otherwise
  // check the session each minute.
  const probe = setInterval(() => {
    const { state } = useConnection.getState();
    if (state === "offline" || state === "locked") void request("/api/health").catch(() => undefined);
  }, 2000);
  const check = setInterval(() => {
    if (useConnection.getState().state === "online") void openSession().catch(() => undefined);
  }, USE_EVERY);
  // Only a person's activity extends the session: a page left open does not.
  const activity = () => {
    if (Date.now() - used < USE_EVERY || useConnection.getState().state !== "online") return;
    used = Date.now();
    void request("/api/session/use", { method: "POST" }).catch((error) => {
      if (error instanceof ApiError && error.status === 410) void restart(error.message);
    });
  };
  const leaving = (event: BeforeUnloadEvent) => {
    if (!atRisk()) return;
    void saveAll();
    event.preventDefault();
  };
  window.addEventListener("pointerdown", activity);
  window.addEventListener("keydown", activity);
  window.addEventListener("beforeunload", leaving);
  void openSession().catch(() => undefined);
  return () => {
    stops.forEach((stop) => stop());
    clearTimeout(timer);
    clearInterval(probe);
    clearInterval(check);
    window.removeEventListener("pointerdown", activity);
    window.removeEventListener("keydown", activity);
    window.removeEventListener("beforeunload", leaving);
  };
}

/** Exchange the key in the opened link for a cookie, and take it out of the address. */
export async function unlock(): Promise<void> {
  const key = new URLSearchParams(window.location.hash.slice(1)).get("key");
  if (!key) return;
  window.history.replaceState(null, "", window.location.pathname + window.location.search);
  await request("/api/access", { method: "POST", body: JSON.stringify({ key }) }).catch(() => undefined);
}
