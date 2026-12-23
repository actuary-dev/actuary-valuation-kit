import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useConnection } from "./connection";
import { endSession, followDrafts, loadDraft, saveAll, settle, useSession } from "./drafts";
import { draftKey, emptyDraft, useStudio, type Draft } from "./studio";

const KEY = draftKey("term", "valuation.json");

/** A studio server of one browser: sessions, drafts and their revisions, or no answer. */
class Server {
  up = true;
  session = "one";
  state: "new" | "active" | "ended" = "active";
  drafts = new Map<string, { draft: Draft; revision: number }>();
  puts = 0;
  /** What the studio refuses a request with, by method; null while it accepts. */
  refuse: { method: string; status: number; detail: string } | null = null;
  locked = false;

  answer = async (path: string, init?: RequestInit): Promise<Response> => {
    if (!this.up) throw new TypeError("Failed to fetch");
    const url = new URL(path, "http://studio");
    const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (this.locked) return reply({ detail: "Open the studio from its link." }, 401);
    if (url.pathname === "/api/session" && init?.method === "DELETE") {
      this.drafts.clear();
      this.session = "next";
      return reply({ ok: true });
    }
    if (url.pathname === "/api/session") return reply({ id: this.session, state: this.state, drafts: [] });
    if (url.pathname !== "/api/draft") return reply({});
    if (this.refuse && (init?.method ?? "GET") === this.refuse.method) return reply({ detail: this.refuse.detail }, this.refuse.status);
    const key = draftKey(url.searchParams.get("workspace"), url.searchParams.get("file"));
    const held = this.drafts.get(key);
    if (init?.method !== "PUT") return reply({ draft: held?.draft ?? null, revision: held?.revision ?? 0 });
    this.puts += 1;
    const body = JSON.parse(String(init.body)) as { draft: Draft; revision: number; session: string };
    if (body.session !== this.session) return reply({ detail: "This session ended." }, 410);
    if (body.revision !== (held?.revision ?? 0)) return reply({ detail: "Edited in another tab" }, 409);
    this.drafts.set(key, { draft: body.draft, revision: body.revision + 1 });
    return reply({ draft: null, revision: body.revision + 1 });
  };
}

let server: Server;
let stop: () => void;
const reconnected = vi.fn();
const tick = (ms = 0) => vi.advanceTimersByTimeAsync(ms);
const edit = (label: string, selected: string[] = []) => useStudio.getState().updateDraft((d) => ({ ...d, label, selected }));
const stored = () => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]);

async function open() {
  stop = followDrafts(reconnected);
  await tick();
  useStudio.getState().setWorkspace("term", "valuation.json");
  await tick();
}

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  sessionStorage.clear();
  server = new Server();
  vi.stubGlobal("fetch", (path: string, init?: RequestInit) => server.answer(path, init));
  useStudio.getState().forget();
  useSession.setState({ id: null, ready: false, ended: null });
  useConnection.setState({ state: "online", verified: null });
  reconnected.mockClear();
});
afterEach(() => {
  stop?.();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("drafts", () => {
  it("are stored by the studio after a pause and never in the browser", async () => {
    await open();
    edit("first", ["SECRET-1"]);
    edit("second", ["SECRET-1", "SECRET-2"]);
    expect(useStudio.getState().saved[KEY].state).toBe("unsaved");
    await tick(600);
    expect(server.puts).toBe(1);
    expect(server.drafts.get(KEY)?.draft.selected).toEqual(["SECRET-1", "SECRET-2"]);
    expect(useStudio.getState().saved[KEY]).toEqual({ revision: 1, state: "saved" });
    expect(stored()).not.toContain("SECRET");
    expect(stored()).not.toContain("second");
  });

  it("come back after a reload of the page", async () => {
    server.drafts.set(KEY, { draft: { ...emptyDraft(), label: "kept" }, revision: 4 });
    await open();
    expect(useStudio.getState().drafts[KEY].label).toBe("kept");
    edit("changed");
    await tick(600);
    expect(server.drafts.get(KEY)).toMatchObject({ revision: 5, draft: { label: "changed" } });
  });

  it("keep edits made while the studio is silent and save them when it answers", async () => {
    await open();
    edit("before");
    await tick(600);
    const verified = useConnection.getState().verified;
    server.up = false;
    edit("while offline", ["P1"]);
    await tick(600);
    expect(useConnection.getState()).toMatchObject({ state: "offline", verified });
    expect(useStudio.getState().drafts[KEY].label).toBe("while offline");
    expect(useStudio.getState().saved[KEY].state).toBe("unsaved");
    await tick(10_000);
    server.up = true;
    await tick(2_100);
    expect(useConnection.getState().state).toBe("online");
    expect(reconnected).toHaveBeenCalledTimes(1);
    expect(server.drafts.get(KEY)?.draft).toMatchObject({ label: "while offline", selected: ["P1"] });
    expect(useStudio.getState().saved[KEY].state).toBe("saved");
  });

  it("disappear from an open page once the session has ended", async () => {
    await open();
    edit("private", ["P1"]);
    await tick(600);
    server.session = "two"; // the idle limit passed and the next visit got a new session
    server.drafts.clear();
    edit("late", ["P1"]);
    await tick(600);
    expect(useSession.getState().ended).toContain("ended");
    expect(useStudio.getState().drafts).toEqual({});
    expect(useStudio.getState().workspace).toBeNull();
    expect(server.drafts.size).toBe(0);
  });

  it("are noticed as ended without an edit", async () => {
    await open();
    edit("private");
    await tick(600);
    server.session = "two";
    await tick(60_000);
    expect(useStudio.getState().drafts).toEqual({});
    expect(useSession.getState()).toMatchObject({ id: "two", ended: expect.stringContaining("removed") });
  });

  it("wait for a choice when another tab saved first", async () => {
    await open();
    edit("mine");
    await tick(600);
    server.drafts.set(KEY, { draft: { ...emptyDraft(), label: "theirs" }, revision: 7 });
    edit("mine again");
    await tick(600);
    expect(useStudio.getState().saved[KEY].state).toBe("conflict");
    expect(server.drafts.get(KEY)?.draft.label).toBe("theirs");
    await settle(KEY, "mine");
    expect(server.drafts.get(KEY)).toMatchObject({ revision: 8, draft: { label: "mine again" } });
    server.drafts.set(KEY, { draft: { ...emptyDraft(), label: "theirs" }, revision: 9 });
    edit("late");
    await tick(600);
    await settle(KEY, "theirs");
    expect(useStudio.getState().drafts[KEY].label).toBe("theirs");
    expect(useStudio.getState().saved[KEY]).toEqual({ revision: 9, state: "saved" });
  });

  it("move once out of the browser storage of an earlier version", async () => {
    const old = { state: { theme: "dark", drafts: { [KEY]: { ...emptyDraft(), label: "old", selected: ["P9"] } } }, version: 1 };
    localStorage.setItem("avk-studio", JSON.stringify(old));
    await open();
    await tick(50);
    expect(server.drafts.get(KEY)?.draft.label).toBe("old");
    expect(localStorage.getItem("avk-studio")).toBeNull();
    expect(useStudio.getState().drafts[KEY].selected).toEqual(["P9"]);
  });

  it("are removed at once when the person ends the session", async () => {
    await open();
    edit("gone");
    await saveAll();
    await endSession();
    expect(server.drafts.size).toBe(0);
    expect(useStudio.getState().drafts).toEqual({});
    expect(useSession.getState()).toMatchObject({ id: "next", ended: null });
  });

  it("do not replace stored changes that have not arrived yet", async () => {
    server.drafts.set(KEY, { draft: { ...emptyDraft(), label: "stored" }, revision: 2 });
    server.up = false;
    useStudio.getState().setWorkspace("term", "valuation.json");
    await loadDraft(KEY);
    expect(useStudio.getState().saved[KEY].state).toBe("loading");
    server.up = true;
    await loadDraft(KEY);
    expect(useStudio.getState().drafts[KEY].label).toBe("stored");
  });

  it("keep the first edit made after a session ended, without waiting for the next check", async () => {
    await open();
    edit("old");
    await tick(600);
    server.session = "two";
    server.drafts.clear();
    edit("late");
    await tick(600);
    expect(useSession.getState()).toMatchObject({ id: "two" });
    expect(useSession.getState().ended).toBeTruthy();
    useStudio.getState().setWorkspace("term", "valuation.json");
    await tick();
    edit("after");
    await tick(600);
    expect(useStudio.getState().drafts[KEY]?.label).toBe("after");
    expect(server.drafts.get(KEY)?.draft.label).toBe("after");
  });

  it("say why the stored changes could not be read, and read them on request", async () => {
    server.drafts.set(KEY, { draft: { ...emptyDraft(), label: "kept" }, revision: 4 });
    server.refuse = { method: "GET", status: 500, detail: "The stored changes are damaged." };
    await open();
    expect(useStudio.getState().saved[KEY]).toMatchObject({ state: "unread", problem: "The stored changes are damaged." });
    edit("must not replace what was not read");
    await tick(600);
    expect(server.puts).toBe(0);
    server.refuse = null;
    await loadDraft(KEY);
    expect(useStudio.getState().drafts[KEY].label).toBe("kept");
  });

  it("say why a save was refused and save again on request", async () => {
    await open();
    server.refuse = { method: "PUT", status: 422, detail: "The edited table is too large." };
    edit("refused");
    await tick(600);
    expect(useStudio.getState().saved[KEY]).toMatchObject({ state: "refused", problem: "The edited table is too large." });
    server.refuse = null;
    await saveAll();
    expect(useStudio.getState().saved[KEY]).toEqual({ revision: 1, state: "saved" });
  });

  it("stay in conflict while the person keeps editing", async () => {
    await open();
    server.drafts.set(KEY, { draft: { ...emptyDraft(), label: "other tab" }, revision: 3 });
    edit("mine");
    await tick(600);
    expect(useStudio.getState().saved[KEY].state).toBe("conflict");
    const puts = server.puts;
    edit("mine, further");
    expect(useStudio.getState().saved[KEY].state).toBe("conflict");
    await tick(600);
    expect(server.puts).toBe(puts);
    await settle(KEY, "mine");
    expect(server.drafts.get(KEY)?.draft.label).toBe("mine, further");
  });

  it("warn before the page closes until the conflict is settled", async () => {
    await open();
    const leave = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    server.drafts.set(KEY, { draft: { ...emptyDraft(), label: "theirs" }, revision: 7 });
    edit("mine");
    await tick(600);
    expect(useStudio.getState().saved[KEY].state).toBe("conflict");
    const puts = server.puts;
    expect(leave()).toBe(true);
    await tick();
    expect(server.puts).toBe(puts);
    await settle(KEY, "theirs");
    expect(leave()).toBe(false);
  });

  it("load for a run file left while the studio was silent once it is opened again", async () => {
    await open();
    server.drafts.set(draftKey("term", "cases.json"), { draft: { ...emptyDraft(), label: "cases" }, revision: 2 });
    server.up = false;
    useStudio.getState().setRunFile("cases.json");
    await tick();
    useStudio.getState().setRunFile("valuation.json");
    server.up = true;
    await tick(2_100);
    useStudio.getState().setRunFile("cases.json");
    await tick();
    expect(useStudio.getState().saved[draftKey("term", "cases.json")].state).toBe("saved");
    expect(useStudio.getState().drafts[draftKey("term", "cases.json")].label).toBe("cases");
  });
});

describe("the connection", () => {
  it("is not called online before the studio has answered", async () => {
    useConnection.setState({ state: "connecting", verified: null });
    server.up = false;
    stop = followDrafts(reconnected);
    expect(useConnection.getState().state).toBe("connecting");
    await tick();
    expect(useConnection.getState().state).toBe("offline");
    server.up = true;
    await tick(2_100);
    expect(useConnection.getState().state).toBe("online");
  });

  it("opens a locked page again once this browser has opened the link", async () => {
    await open();
    server.locked = true;
    await saveAll();
    await loadDraft(draftKey("term", "cases.json"));
    expect(useConnection.getState().state).toBe("locked");
    server.locked = false;
    await tick(2_100);
    expect(useConnection.getState().state).toBe("online");
    expect(reconnected).toHaveBeenCalled();
  });
});
