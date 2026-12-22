import { create } from "zustand";

/** Whether the studio's server answers, and when it last did. Every request reports here.
 *
 *   connecting -> online | offline | locked     the first answer decides
 *   online    <-> offline                       an answer, or none
 *   any        -> locked                        a refusal for want of the opened link
 *   locked     -> online                        this browser has opened the link since */
interface Connection {
  state: "connecting" | "online" | "offline" | "locked";
  /** When the server last answered (milliseconds), or null before the first answer. */
  verified: number | null;
  answered: () => void;
  silent: () => void;
  locked: () => void;
}

export const useConnection = create<Connection>()((set, get) => ({
  state: "connecting",
  verified: null,
  answered: () => {
    const now = Date.now();
    // Screens poll: keep the shown time fresh without redrawing on every answer.
    if (get().state !== "online" || now - (get().verified ?? 0) > 1000) set({ state: "online", verified: now });
  },
  // A locked page stays locked while the studio is silent: the link is still what it needs.
  silent: () => (get().state === "online" || get().state === "connecting") && set({ state: "offline" }),
  locked: () => get().state !== "locked" && set({ state: "locked" }),
}));
