import { useQuery, type Query } from "@tanstack/react-query";
import { createContext, useContext, type ReactNode } from "react";
import { ApiError } from "@/api/client";
import { agents, type Agents } from "@/agents/api";
import type { Identity } from "@/agents/types";
import { Spinner, Unread } from "@/components/ui";
import { useConnection } from "@/store/connection";
import "@/agents/agents.css";

/** What every agent screen needs: the service, who is asking, and whether it can be asked now. */
interface Held { api: Agents; identity: Identity; workspace?: string; canSend: boolean }
const Context = createContext<Held | null>(null);
export const Provider = Context.Provider;

export function useApi(): Held {
  const held = useContext(Context);
  if (!held) throw new Error("An agent screen needs the agent service.");
  return held;
}
/** False while the service is out of reach, when queries wait instead of loading. */
export const useOnline = () => useContext(Context)?.canSend ?? true;

/** The name of a stored answer of the service. What one person may read is not kept for another. */
export const agentKey = ({ identity, workspace }: Held, ...key: readonly unknown[]) => ["agents", ...key, `${identity.user} ${identity.role} ${workspace ?? ""}`];

export function useApiQuery<T>(key: readonly unknown[], fetch: (api: Agents) => Promise<T>,
  options: { enabled?: boolean; refetchInterval?: number | ((query: Query<T>) => number | false) } = {}) {
  const held = useApi();
  return useQuery({ queryKey: agentKey(held, ...key), queryFn: () => fetch(held.api), ...options, enabled: held.canSend && options.enabled !== false });
}

export const RUNS = 500;
export const useStudioRuns = (enabled = true) => useApiQuery(["studio-runs"], (api) => api.studioRuns(), { enabled, refetchInterval: ({ state }) => (state.data?.reading ? 3000 : false) });
/** The runs that the agents can read: the finished ones of this studio, and their own. */
export function useValuations(enabled = true) {
  const { data } = useStudioRuns(enabled);
  return useApiQuery(["runs", "explorer"], (api) => api.runs({ limit: RUNS, kind: "engine_run" }), { enabled, refetchInterval: () => (data?.reading ? 3000 : false) });
}

/** Reads who is asking, then draws the agent screen it holds. */
export function Agentic({ children }: { children: ReactNode }) {
  const info = useQuery({ queryKey: ["agents-info"], queryFn: agents.info, staleTime: Infinity });
  // The server forgets a person after half an hour without a request, so the name is read again.
  const me = useQuery({ queryKey: ["agents-identity"], queryFn: agents.identity, enabled: info.isSuccess, refetchInterval: 60_000, refetchOnWindowFocus: "always" });
  const online = useConnection((s) => s.state === "online");
  const failed = [info, me].find((query) => query.error && !query.data);
  if (failed) return failed.error instanceof ApiError && failed.error.status === 404
    ? <Unread what="This screen" error="It belongs to the agents, which are not running here. Start AVK with: avk-agents serve" retry={failed.refetch} busy={failed.isFetching} />
    : <Unread what="The agents" error={failed.error} retry={failed.refetch} busy={failed.isFetching} />;
  if (!info.data || !me.data) return <Spinner label="Starting the agents. The first start can take a minute" />;
  return <Provider value={{ api: agents, identity: me.data, workspace: info.data.workspace_id, canSend: online }}>
    <div className="agents flex flex-col gap-4">{children}</div>
  </Provider>;
}
