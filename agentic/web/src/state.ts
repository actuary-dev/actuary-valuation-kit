import { create, type StateCreator } from "zustand";
import { persist } from "zustand/middleware";
import type { Identity } from "./api/types";

interface Preferences {
  theme: "light" | "dark";
  identity: Identity;
  setTheme: (theme: Preferences["theme"]) => void;
  setIdentity: (identity: Identity) => void;
}
const preferences: StateCreator<Preferences> = (set) => ({
  theme: "light",
  identity: { user: "demo-actuary", role: "requester" },
  setTheme: (theme) => set({ theme }),
  setIdentity: (identity) => set({ identity }),
});

export const usePreferences = import.meta.env.MODE === "showcase"
  ? create(preferences)
  : create(persist(preferences, { name: "avk-agent-console-preferences" }));
