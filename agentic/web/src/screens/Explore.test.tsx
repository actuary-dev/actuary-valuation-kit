// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@radix-ui/react-tooltip";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { ApiProvider } from "@/api/provider";
import type { EngineRun } from "@/api/types";
import { isValuation } from "@/lib/explorer";
import { dateTime } from "@/lib/format";
import { createDemoStore } from "@/mocks/backend";
import { browserSession, usePreferences } from "@/state";
import { Explore } from "./Explore";

it("isolates a chosen pair by thread and sends the pair shown in the composer", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const identity = usePreferences.getState().identity;
  const api = createDemoStore().client(identity);
  const cache = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  const threads = await api.threads();
  const original = await api.thread(threads[0].thread_id);
  const bound = original.selection!;
  const workspace = bound.selection.workspace_id!;
  const [opening, closing] = (await api.runs()).filter(isValuation)
    .filter((run) => run.products[0] === "TERM")
    .sort((a, b) => a.valuation_date.localeCompare(b.valuation_date));
  const chosen = { product: "TERM", opening: opening.run_id, closing: closing.run_id };
  const originalId = original.summary.thread_id;
  const otherId = threads[2].thread_id;
  browserSession.saveDraft(workspace, identity.user, originalId, { choice: chosen, text: "Explain this movement" });
  const prefix = ["live", identity.user, identity.role];
  const seed = (key: unknown[], data: unknown) => cache.setQueryData([...prefix, ...key, { workspace }], data);
  seed(["threads"], threads);
  seed(["answers"], await api.answers());
  seed(["thread", originalId], original);
  seed(["thread", otherId], await api.thread(otherId));
  seed(["runs", "explorer"], await api.runs());
  const ask = vi.spyOn(api, "ask").mockRejectedValue(new Error("Choose another pair."));
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const show = (id: string) => act(async () => root.render(<QueryClientProvider client={cache}>
    <ApiProvider connection={{ api, workspace, mode: "live", status: "connected" }}>
      <TooltipProvider><Explore id={id} /></TooltipProvider>
    </ApiProvider>
  </QueryClientProvider>));
  const composer = () => host.querySelector<HTMLFormElement>(".explorer-composer")!;
  const expectValuation = (run: EngineRun) => {
    expect(composer().querySelector(`[title="${run.run_id}"]`)?.textContent)
      .toContain(dateTime(run.valuation_date));
  };
  try {
    await show(originalId);
    expectValuation(opening);
    expectValuation(closing);
    await show(otherId);
    expect(composer().querySelector("textarea")?.value).toBe("");
    expect(composer().querySelector(`[title="${opening.run_id}"]`)).toBeNull();
    await show(originalId);
    expectValuation(opening);
    await act(async () => {
      composer().dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    });
    expect(ask).toHaveBeenCalledWith({
      question: "Explain this movement", tags: [], thread_id: originalId,
      selection: { kind: "run_pair", product: "TERM", workspace_id: workspace,
        opening_run_id: opening.run_id, closing_run_id: closing.run_id },
    });
    expect(composer().querySelector("textarea")?.value).toBe("Explain this movement");
  } finally {
    await act(async () => root.unmount());
    host.remove();
    cache.clear();
    browserSession.clear();
    usePreferences.getState().signOut();
  }
});
