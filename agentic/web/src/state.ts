import { create } from "zustand";
import type { Identity } from "./api/types";
import { createSession, idleMs } from "./lib/session";

export const browserSession = createSession({
  get length() { return window.sessionStorage.length; },
  key: (index) => window.sessionStorage.key(index),
  getItem: (key) => window.sessionStorage.getItem(key),
  setItem: (key, value) => window.sessionStorage.setItem(key, value),
  removeItem: (key) => window.sessionStorage.removeItem(key),
});

const themeKey = "avk-agent-console-preferences";
function loadTheme() {
  try {
    const old = JSON.parse(localStorage.getItem(themeKey) ?? "null")?.state;
    if (old?.identity) storeTheme(old.theme === "dark" ? "dark" : "light");
    return old?.theme === "dark" ? "dark" : "light";
  } catch { return "light"; }
}
function storeTheme(theme: "light" | "dark") {
  try { localStorage.setItem(themeKey, JSON.stringify({ state: { theme } })); } catch { /* Optional preference. */ }
}

interface Preferences {
  theme: "light" | "dark";
  identity: Identity;
  revision: number;
  signOutCount: number;
  setTheme: (theme: Preferences["theme"]) => void;
  setIdentity: (identity: Identity) => void;
  signOut: () => void;
}
const defaultIdentity: Identity = { user: "demo-actuary", role: "requester" };
browserSession.sweep();
let expiry: ReturnType<typeof setTimeout> | undefined;
function armExpiry(delay = idleMs) {
  clearTimeout(expiry);
  expiry = setTimeout(() => usePreferences.getState().signOut(), delay);
}
export function touchSession() {
  browserSession.saveIdentity(usePreferences.getState().identity);
  armExpiry();
}

export const usePreferences = create<Preferences>((set) => ({
  theme: loadTheme(),
  identity: browserSession.identity() ?? defaultIdentity,
  revision: 0,
  signOutCount: 0,
  setTheme: (theme) => { storeTheme(theme); set({ theme }); },
  setIdentity: (identity) => {
    browserSession.clear();
    set((state) => ({ identity, revision: state.revision + 1 }));
    touchSession();
  },
  signOut: () => {
    clearTimeout(expiry);
    browserSession.clear();
    set((state) => ({ identity: defaultIdentity, revision: state.revision + 1,
      signOutCount: state.signOutCount + 1 }));
  },
}));

const remaining = browserSession.remainingIdentity();
if (remaining) armExpiry(remaining);
