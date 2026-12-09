import { useSyncExternalStore } from "react";
import { BarChart3, FileSpreadsheet, FolderOpen, GitCompare, Package, SlidersHorizontal, Table2, Users, Workflow } from "lucide-react";

export const SCREENS = [
  { id: "workspace", path: "/", label: "Workspaces", icon: FolderOpen, hint: "Books, run files and recent runs" },
  { id: "setup", path: "/setup", label: "Run setup", icon: SlidersHorizontal, hint: "Run type, dates, cases, stresses and IFRS 17" },
  { id: "product", path: "/product", label: "Product", icon: Package, hint: "Parameters and product features" },
  { id: "assumptions", path: "/assumptions", label: "Assumptions", icon: Table2, hint: "Tables, curves and factors" },
  { id: "policies", path: "/policies", label: "Model points", icon: Users, hint: "Policy data and selections" },
  { id: "results", path: "/results", label: "Results", icon: BarChart3, hint: "Runs, outputs and provenance" },
  { id: "compare", path: "/compare", label: "Compare", icon: GitCompare, hint: "Two runs side by side" },
  { id: "audit", path: "/audit", label: "Audit workbook", icon: FileSpreadsheet, hint: "Formula workbooks that reconcile with AVK" },
  { id: "operations", path: "/operations", label: "Operations", icon: Workflow, hint: "Governed jobs, compare, trace and approvals" },
] as const;

export type ScreenId = (typeof SCREENS)[number]["id"];

const listeners = new Set<() => void>();
window.addEventListener("popstate", () => listeners.forEach((l) => l()));

function current(): ScreenId {
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  return SCREENS.find((s) => s.path === path)?.id ?? "workspace";
}

export function navigate(id: ScreenId) {
  const screen = SCREENS.find((s) => s.id === id);
  if (!screen || current() === id) return;
  window.history.pushState(null, "", screen.path);
  listeners.forEach((l) => l());
  document.querySelector("main")?.scrollTo({ top: 0 });
}

export function useScreen(): ScreenId {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    current,
  );
}
