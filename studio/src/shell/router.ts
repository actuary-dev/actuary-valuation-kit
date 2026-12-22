import { useSyncExternalStore } from "react";
import { BarChart3, FileCheck2, FileInput, FileSpreadsheet, FolderOpen, GitCompare, Package, SlidersHorizontal, Table2, Users, Workflow } from "lucide-react";

export const SCREENS = [
  { id: "workspace", path: "/", label: "Workspaces", icon: FolderOpen, group: "Prepare", step: 1, hint: "Books, run files and recent runs" },
  { id: "import", path: "/import", label: "Import policies", icon: FileInput, group: "Prepare", step: 0, hint: "Turn a policy extract into a reconciled book" },
  { id: "setup", path: "/setup", label: "Run setup", icon: SlidersHorizontal, group: "Prepare", step: 2, hint: "Run type, dates, cases, stresses and IFRS 17" },
  { id: "product", path: "/product", label: "Product", icon: Package, group: "Prepare", step: 3, hint: "Parameters and product features" },
  { id: "assumptions", path: "/assumptions", label: "Assumptions", icon: Table2, group: "Prepare", step: 4, hint: "Tables, curves and factors" },
  { id: "policies", path: "/policies", label: "Model points", icon: Users, group: "Prepare", step: 5, hint: "Policy data and selections" },
  { id: "results", path: "/results", label: "Results", icon: BarChart3, group: "Review", step: 0, hint: "Runs, outputs and provenance" },
  { id: "compare", path: "/compare", label: "Compare", icon: GitCompare, group: "Review", step: 0, hint: "Two runs side by side" },
  { id: "audit", path: "/audit", label: "Audit workbook", icon: FileSpreadsheet, group: "Review", step: 0, hint: "Formula workbooks that reconcile with AVK" },
  { id: "packs", path: "/review-pack", label: "Review pack", icon: FileCheck2, group: "Review", step: 0, hint: "Hand a finished run to a reviewer" },
  { id: "operations", path: "/operations", label: "Operations", icon: Workflow, group: "Govern", step: 0, hint: "Governed jobs, compare, trace and approvals" },
] as const;

export const GROUPS = ["Prepare", "Review", "Govern"] as const;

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
