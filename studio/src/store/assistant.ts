import { create } from "zustand";
import {
  ask, decide, newThread, readThread,
  type AnswerCard, type AskContext, type AssistantEvent, type Kept, type Proposal, type ProposedChange, type RunProgress, type ThreadMessage, type ToolStep,
} from "@/api/assistant";
import { currentScreen, isScreen, navigate, type ScreenId } from "@/shell/router";
import { useStudio } from "./studio";

export type Decision = "open" | "sending" | "approved" | "declined" | "replaced" | "settled";

/** One thing in a conversation, in the order it arrived. */
export type Item =
  | { is: "asked"; text: string }
  | { is: "text"; text: string }
  | { is: "tools"; steps: ToolStep[] }
  | { is: "card"; card: AnswerCard }
  | { is: "proposal"; proposal: Proposal; decision: Decision }
  | { is: "run"; run: RunProgress }
  | { is: "build"; build: { build_id: string; stage: string; status: string; detail?: string | null } }
  | { is: "kept"; by: Kept }
  | { is: "opened"; screen: ScreenId; run: string | null; other: string | null }
  | { is: "error"; message: string; action: string | null };

export interface Talk {
  items: Item[];
  suggestions: string[];
}

const MADE = { approve: "approved", edit: "replaced", decline: "declined" } as const;

const setAt = (items: Item[], index: number, item: Item) => items.map((old, i) => (i === index ? item : old));

/** Adds one event to a conversation. Pure, so that a stored thread replays to the same page. */
export function heard({ items, suggestions }: Talk, { event, data }: AssistantEvent): Talk {
  const last = items.at(-1);
  const add = (item: Item): Talk => ({ items: [...items, item], suggestions });
  switch (event) {
    case "text":
      if (last?.is === "text") return { items: setAt(items, items.length - 1, { is: "text", text: last.text + data.delta }), suggestions };
      return data.delta.trim() ? add({ is: "text", text: data.delta.trimStart() }) : { items, suggestions };
    case "tool": {
      const at = items.findIndex((i) => i.is === "tools" && i.steps.some((s) => s.id === data.id));
      if (at >= 0) {
        const group = items[at] as Extract<Item, { is: "tools" }>;
        return { items: setAt(items, at, { is: "tools", steps: group.steps.map((s) => (s.id === data.id ? { ...s, ...data } : s)) }), suggestions };
      }
      if (last?.is === "tools") return { items: setAt(items, items.length - 1, { is: "tools", steps: [...last.steps, data] }), suggestions };
      return add({ is: "tools", steps: [data] });
    }
    case "card":
      return add({ is: "card", card: data });
    case "proposal": {
      // A changed proposal takes the place of the one it was made from.
      const settled = items.map((i): Item => (i.is === "proposal" && i.decision === "open" ? { ...i, decision: "replaced" } : i));
      return { items: [...settled, { is: "proposal", proposal: data, decision: data.decision ? MADE[data.decision] : "open" }], suggestions };
    }
    case "run": {
      const at = items.findIndex((i) => i.is === "run" && i.run.run_id === data.run_id);
      return at >= 0 ? { items: setAt(items, at, { is: "run", run: data }), suggestions } : add({ is: "run", run: data });
    }
    case "build": {
      const at = items.findIndex((i) => i.is === "build" && i.build.build_id === data.build_id);
      return at >= 0 ? { items: setAt(items, at, { is: "build", build: data }), suggestions } : add({ is: "build", build: data });
    }
    case "kept":
      return add({ is: "kept", by: data });
    case "open":
      return isScreen(data.screen) ? add({ is: "opened", screen: data.screen, run: data.run_id ?? null, other: data.other_run_id ?? null }) : { items, suggestions };
    case "suggestions":
      return { items, suggestions: data.items };
    case "error":
      return add({ is: "error", message: data.message, action: data.action ?? null });
    default:
      return { items, suggestions };
  }
}

/** What is said next starts a paragraph of its own. */
function paragraph(items: Item[]): Item[] {
  const last = items.at(-1);
  return last?.is === "text" ? setAt(items, items.length - 1, { is: "text", text: `${last.text}\n\n` }) : items;
}

/** A stored conversation as it stood. A proposal that something followed was decided then. */
export function replay(messages: ThreadMessage[]): Talk {
  let talk: Talk = { items: [], suggestions: [] };
  for (const message of messages) {
    if ("role" in message && message.role === "user") talk = { items: [...talk.items, { is: "asked", text: message.text }], suggestions: [] };
    else if ("role" in message) talk = message.events.reduce(heard, { ...talk, items: paragraph(talk.items) });
    else talk = heard(talk, message);
  }
  const items = talk.items.map((i, n): Item => (i.is === "proposal" && i.decision === "open" && talk.items.slice(n + 1).some((later) => later.is !== "text") ? { ...i, decision: "settled" } : i));
  return { ...talk, items };
}

/** Go to a screen, with the runs it should show. */
export function show(screen: ScreenId, run: string | null, other: string | null) {
  const studio = useStudio.getState();
  if (screen === "compare" && run && other) studio.setCompare([run, other]);
  else if (screen === "audit" && run) studio.setAuditRun(run);
  else if (run) studio.setOpenRun(run);
  navigate(screen);
}

/** What the person is looking at, sent with every question. */
export function contextNow(): AskContext {
  const { workspace, openRun, compare } = useStudio.getState();
  const screen = currentScreen();
  const pair = screen === "compare";
  return { screen, workspace_id: workspace, run_id: pair ? compare[0] : openRun, other_run_id: pair ? compare[1] : null, product: null };
}

interface AssistantState extends Talk {
  open: boolean;
  /** Twice the width, for reading charts and tables. */
  wide: boolean;
  thread: string | null;
  /** idle -> asking -> idle, by the end of the answer, a stop, or no answer. */
  state: "idle" | "asking";
  /** Counts the requests to put the cursor in the box. */
  focus: number;
  show: (wide?: boolean) => void;
  hide: () => void;
  setWide: (wide: boolean) => void;
  ask: (text: string) => Promise<void>;
  decide: (id: string, decision: "approve" | "edit" | "decline", changes?: ProposedChange[]) => Promise<void>;
  stop: () => void;
  fresh: () => void;
  resume: (thread: string) => Promise<void>;
}

let underway: AbortController | null = null;

export const useAssistant = create<AssistantState>()((set, get) => {
  /** Runs one stream into the conversation, and says in it when the stream breaks. */
  const listen = async (work: (on: (event: AssistantEvent) => void, signal: AbortSignal) => Promise<void>) => {
    const mine = new AbortController();
    underway = mine;
    set({ state: "asking", suggestions: [] });
    const on = (event: AssistantEvent) => {
      if (underway !== mine) return; // another conversation is on screen by now
      set((s) => heard(s, event));
      if (event.event === "open" && isScreen(event.data.screen)) show(event.data.screen, event.data.run_id ?? null, event.data.other_run_id ?? null);
    };
    try {
      await work(on, mine.signal);
    } catch (error) {
      if (!(error instanceof DOMException && error.name === "AbortError"))
        on({ event: "error", data: { message: error instanceof Error ? error.message : String(error), action: "retry" } });
    }
    if (underway !== mine) return;
    underway = null;
    // A step that never reported its end is not left spinning.
    set((s) => ({ state: "idle", items: s.items.map((i): Item => (i.is === "tools" ? { ...i, steps: i.steps.map((t) => (t.status === "running" ? { ...t, status: "failed", summary: "Stopped" } : t)) } : i)) }));
  };
  const stop = () => {
    underway?.abort();
  };
  const clear = () => {
    underway?.abort();
    underway = null;
    set({ thread: null, items: [], suggestions: [], state: "idle" });
  };
  return {
    open: false,
    wide: false,
    thread: null,
    items: [],
    suggestions: [],
    state: "idle",
    focus: 0,
    show: (wide) => set((s) => ({ open: true, wide: wide ?? s.wide, focus: s.focus + 1 })),
    hide: () => set({ open: false }),
    setWide: (wide) => set({ wide }),
    ask: async (text) => {
      const said = text.trim();
      if (!said || get().state === "asking") return;
      set((s) => ({ items: [...s.items, { is: "asked", text: said }] }));
      const context = contextNow();
      await listen(async (on, signal) => {
        let thread = get().thread;
        if (!thread) {
          thread = (await newThread()).thread_id;
          if (signal.aborted) return;
          set({ thread });
        }
        await ask(thread, said, context, on, signal);
      });
    },
    decide: async (id, decision, changes) => {
      if (get().state === "asking") return;
      const mark = (to: Decision) => set((s) => ({ items: s.items.map((i): Item => (i.is === "proposal" && i.proposal.id === id ? { ...i, decision: to } : i)) }));
      mark("sending");
      set((s) => ({ focus: s.focus + 1 })); // the pressed button goes away
      let refused = false;
      let answered = false;
      await listen(async (on, signal) => {
        try {
          await decide(id, decision, changes, (event) => {
            if (!answered) {
              mark(MADE[decision]);
              set((s) => ({ items: paragraph(s.items) }));
            }
            answered = true;
            on(event);
          }, signal);
        } catch (error) {
          refused = !answered;
          throw error;
        }
      });
      if (refused) mark("open");
      else if (!answered) mark(MADE[decision]);
    },
    stop,
    fresh: () => {
      clear();
      set((s) => ({ focus: s.focus + 1 }));
    },
    resume: async (thread) => {
      clear();
      set({ thread });
      try {
        const { messages } = await readThread(thread);
        if (get().thread === thread) set(replay(messages));
      } catch (error) {
        if (get().thread === thread) set({ thread: null, items: [{ is: "error", message: `This conversation could not be read. ${error instanceof Error ? error.message : ""}`.trim(), action: null }] });
      }
    },
  };
});
