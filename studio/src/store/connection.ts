import { create } from "zustand";

/** Whether the studio's server answers, and when it last did. Every request reports here. */
interface Connection {
  state: "online" | "offline" | "locked";
  /** When the server last answered (milliseconds), or null before the first answer. */
  verified: number | null;
  answered: () => void;
  silent: () => void;
  locked: () => void;
}

export const useConnection = create<Connection>()((set, get) => ({
  state: "online",
  verified: null,
  answered: () => {
    const now = Date.now();
    // Screens poll: keep the shown time fresh without redrawing on every answer.
    if (get().state !== "online" || now - (get().verified ?? 0) > 1000) set({ state: "online", verified: now });
  },
  silent: () => get().state === "online" && set({ state: "offline" }),
  locked: () => get().state !== "locked" && set({ state: "locked" }),
}));
