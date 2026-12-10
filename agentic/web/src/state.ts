import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { Identity } from "./api/types";

interface Preferences {
  theme: "light" | "dark";
  identity: Identity;
  setTheme: (theme: Preferences["theme"]) => void;
  setIdentity: (identity: Identity) => void;
}
export const usePreferences = create<Preferences>()(persist((set) => ({
  theme: "light",
  identity: { user: "demo-actuary", role: "requester" },
  setTheme: (theme) => set({ theme }),
  setIdentity: (identity) => set({ identity }),
}), { name: "avk-agent-console-preferences" }));
