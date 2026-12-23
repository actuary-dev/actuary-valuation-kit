import { useSyncExternalStore } from "react";

/** Whether a media query holds, kept current. Without a browser (tests) `fallback` stands. */
export function useMedia(query: string, fallback = true): boolean {
  return useSyncExternalStore(
    (listener) => {
      const list = window.matchMedia?.(query);
      list?.addEventListener("change", listener);
      return () => list?.removeEventListener("change", listener);
    },
    () => window.matchMedia?.(query).matches ?? fallback,
  );
}

/** Room for the page and the assistant side by side; below it the assistant covers the page. */
export const DOCKED = "(min-width: 1200px)";
